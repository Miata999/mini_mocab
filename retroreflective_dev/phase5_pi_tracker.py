#!/usr/bin/env python3
"""
Phase 5: Pi-side UDP Pose Transmitter

Performs 6-DOF tracking on Raspberry Pi and transmits pose data via UDP.
No video streaming - only pose data (x, y, z, roll, pitch, yaw).

Usage: python3 phase5_pi_tracker.py [target_ip] [target_port]
"""

import socket
import cv2
import numpy as np
import time
from picamera2 import Picamera2
from itertools import permutations
import sys
import os

# Force unbuffered output
sys.stdout = os.fdopen(sys.stdout.fileno(), 'w', buffering=1)

# ============== CONFIGURATION ==============

# Default network target (laptop)
DEFAULT_TARGET_IP = "192.168.10.72"  # Laptop IP
DEFAULT_TARGET_PORT = 5005

# Camera calibration (from recalibrated result)
CAMERA_MATRIX = np.array([
    [693.0, 0, 320],
    [0, 693.0, 240],
    [0, 0, 1]
], dtype=np.float64)

DIST_COEFFS = np.array([-0.35061666, -0.44273534, 0.00262325, 0.00457816, 0.9311811], dtype=np.float64)

# 3D Marker Model (mm) - M0 at TOP-LEFT, Y increases downward
# Panel: 50mm wide x 75mm tall, markers 15mm diameter
MODEL_3D = np.array([
    [0.0,   0.0,  0.0],   # M0 - top-left (origin)
    [50.0,  0.0,  0.0],   # M1 - top-right
    [25.0, 50.0,  0.0],   # M2 - center
    [0.0,  75.0,  0.0],   # M3 - bottom-left
], dtype=np.float64)

# Camera settings from Phase 0 (IR optimized)
EXPOSURE_US = 100      # 0.1ms (from Phase 0 - low to avoid washout)
ANALOG_GAIN = 1.0      # Low gain

# Blob detection settings (from phase2)
THRESHOLD = 167
MIN_BLOB_AREA = 20
MAX_BLOB_AREA = 10000

# ============== REUSED FUNCTIONS FROM PHASE2 ==============

def detect_blobs(frame, threshold, min_area, max_area):
    """Detect bright blobs and return sub-pixel centroids.

    Handles elliptical markers that occur when panel is tilted.
    Uses moments-based centroids which work well for ellipses.
    """
    _, binary = cv2.threshold(frame, threshold, 255, cv2.THRESH_BINARY)

    # Light morphological opening to clean noise without shrinking markers
    kernel = np.ones((3,3), np.uint8)
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)

    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    blobs = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if min_area < area < max_area:
            # Filter by solidity (filled area / convex hull area)
            # Circles and ellipses have high solidity (~0.78 for circle, similar for ellipse)
            hull = cv2.convexHull(cnt)
            hull_area = cv2.contourArea(hull)
            if hull_area > 0:
                solidity = area / hull_area
                if solidity > 0.7:  # Accept circles and ellipses
                    M = cv2.moments(cnt)
                    if M['m00'] > 0:
                        # Sub-pixel centroid from moments (accurate for ellipses too)
                        cx = M['m10'] / M['m00']
                        cy = M['m01'] / M['m00']
                        blobs.append((cx, cy, area))

    return blobs, binary

def compute_distance_matrix(points):
    """Compute pairwise distance matrix"""
    n = len(points)
    dists = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            dists[i, j] = np.linalg.norm(np.array(points[i][:2]) - np.array(points[j][:2]))
    return dists

# Precompute model distance matrix (normalized)
MODEL_DISTS = compute_distance_matrix(MODEL_3D[:, :2])
MODEL_DISTS_NORM = MODEL_DISTS / np.max(MODEL_DISTS)

def solve_correspondence(blobs_2d):
    """
    Match detected blobs to known 3D model positions using geometric distance matching.
    Returns blobs reordered to match MODEL_3D indices, or None if matching fails.
    """
    if len(blobs_2d) != 4:
        return None, float('inf')

    blobs_array = np.array([(b[0], b[1]) for b in blobs_2d])

    # Compute pairwise distances of detected blobs
    blob_dists = compute_distance_matrix(blobs_array)
    blob_dists_norm = blob_dists / np.max(blob_dists)

    # Try all 24 permutations (4!)
    best_error = float('inf')
    best_perm = None

    for perm in permutations(range(4)):
        reordered_dists = blob_dists_norm[np.ix_(perm, perm)]
        error = np.sum((reordered_dists - MODEL_DISTS_NORM) ** 2)

        if error < best_error:
            best_error = error
            best_perm = perm

    if best_error > 0.1:  # Threshold for accepting match
        return None, best_error

    # Reorder blobs to match model
    sorted_blobs = blobs_array[list(best_perm), :]
    return sorted_blobs, best_error

def estimate_pose(points_2d, camera_matrix, dist_coeffs):
    """
    Estimate 6-DOF pose using solvePnP.
    Returns (tvec, euler_angles, success)
    """
    if points_2d is None:
        return None, None, False

    points_2d = points_2d.reshape(-1, 1, 2).astype(np.float64)

    # Undistort points first
    points_2d_undist = cv2.undistortPoints(points_2d, camera_matrix, dist_coeffs, P=camera_matrix)

    success, rvec, tvec = cv2.solvePnP(
        MODEL_3D,
        points_2d_undist,
        camera_matrix,
        distCoeffs=None,  # Already undistorted
        flags=cv2.SOLVEPNP_ITERATIVE
    )

    if not success:
        return None, None, False

    # Convert rotation vector to Euler angles
    R, _ = cv2.Rodrigues(rvec)

    # Extract Euler angles (XYZ convention)
    sy = np.sqrt(R[0, 0]**2 + R[1, 0]**2)
    singular = sy < 1e-6

    if not singular:
        roll = np.arctan2(R[2, 1], R[2, 2])
        pitch = np.arctan2(-R[2, 0], sy)
        yaw = np.arctan2(R[1, 0], R[0, 0])
    else:
        roll = np.arctan2(-R[1, 2], R[1, 1])
        pitch = np.arctan2(-R[2, 0], sy)
        yaw = 0

    euler = np.degrees([roll, pitch, yaw])

    return tvec.flatten(), euler, True

# ============== UDP TRANSMITTER ==============

class UDPTransmitter:
    """Sends pose data via UDP"""

    def __init__(self, target_ip, target_port):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.target = (target_ip, target_port)
        self.frame_id = 0
        print(f"UDP Transmitter initialized: {target_ip}:{target_port}")

    def send_pose(self, tvec, euler):
        """
        Send pose data as CSV string via UDP.
        Format: frame_id,timestamp_ms,valid,x,y,z,roll,pitch,yaw
        valid: 1 = tracking successful, 0 = tracking lost
        """
        timestamp_ms = int(time.time() * 1000)

        if tvec is not None and euler is not None:
            valid = 1
            message = f"{self.frame_id},{timestamp_ms},{valid},{tvec[0]:.3f},{tvec[1]:.3f},{tvec[2]:.3f},{euler[0]:.3f},{euler[1]:.3f},{euler[2]:.3f}"
        else:
            valid = 0
            # Send invalid pose data with zeros
            message = f"{self.frame_id},{timestamp_ms},{valid},0.000,0.000,0.000,0.000,0.000,0.000"

        try:
            self.sock.sendto(message.encode('utf-8'), self.target)
            if self.frame_id % 30 == 0:  # Print every 30 frames
                if tvec is not None:
                    print(f"Frame {self.frame_id}: Z={tvec[2]:6.1f}mm  Yaw={euler[2]:5.1f}°")
                else:
                    print(f"Frame {self.frame_id}: TRACKING LOST")
        except Exception as e:
            print(f"UDP send error: {e}")

        self.frame_id += 1

    def close(self):
        self.sock.close()

# ============== MAIN TRACKER ==============

def main():
    print("=" * 60)
    print("Phase 5: Pi UDP Pose Transmitter")
    print("=" * 60)

    # Parse command line arguments
    target_ip = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_TARGET_IP
    target_port = int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_TARGET_PORT

    print(f"Target: {target_ip}:{target_port}")

    # Initialize UDP transmitter
    transmitter = UDPTransmitter(target_ip, target_port)

    # Initialize camera
    print("\nInitializing camera...")
    print(f"  Exposure: {EXPOSURE_US}us")
    print(f"  Gain: {ANALOG_GAIN}")
    print(f"  Threshold: {THRESHOLD}")

    picam = Picamera2()
    config = picam.create_video_configuration(
        main={"size": (640, 480), "format": "YUV420"},
        controls={
            "ExposureTime": EXPOSURE_US,
            "AnalogueGain": ANALOG_GAIN,
            "AeEnable": False
        },
        buffer_count=2
    )
    picam.configure(config)
    picam.start()
    time.sleep(0.5)
    print("Camera ready!")

    # Tracking loop
    frame_id = 0
    fps_start = time.time()
    fps_count = 0

    try:
        print("\nStarting tracking... (Ctrl+C to stop)")
        while True:
            # Capture frame
            yuv = picam.capture_array()
            gray = yuv[:480, :]  # Y channel

            # Process frame
            blobs, binary = detect_blobs(gray, THRESHOLD, MIN_BLOB_AREA, MAX_BLOB_AREA)
            sorted_blobs, match_error = solve_correspondence(blobs)
            tvec, euler, success = estimate_pose(sorted_blobs, CAMERA_MATRIX, DIST_COEFFS)

            # Send pose data via UDP
            transmitter.send_pose(tvec, euler)

            # FPS calculation
            fps_count += 1
            if fps_count % 30 == 0:
                elapsed = time.time() - fps_start
                fps = 30 / elapsed
                print(f"FPS: {fps:.1f}  Blobs: {len(blobs)}  Match error: {match_error:.4f}")
                fps_start = time.time()
                fps_count = 0

    except KeyboardInterrupt:
        print("\nStopping...")
    except Exception as e:
        print(f"Error: {e}")
    finally:
        transmitter.close()
        picam.stop()
        print("Tracker stopped")

if __name__ == "__main__":
    main()