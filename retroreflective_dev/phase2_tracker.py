#!/usr/bin/env python3
"""
Phase 2/3/4: 6-DOF Tracking System

Combines:
- Phase 2: Blob detection with sub-pixel centroids
- Phase 3: Correspondence matching (geometric distance)
- Phase 4: solvePnP for 6-DOF pose

Streams video with overlay from Pi to laptop, displays live 6-DOF graphs.

Usage:
  1. Run pi_tracker_streamer.py on Pi
  2. Run this script on laptop
"""

import os
import sys

# Suppress Qt threading warnings (harmless but noisy)
os.environ['QT_LOGGING_RULES'] = '*.debug=false;qt.qpa.*=false'

# Force unbuffered output
sys.stdout = os.fdopen(sys.stdout.fileno(), 'w', buffering=1)

import socket
import struct
import cv2
import numpy as np
import time
import json
import threading
from collections import deque
import matplotlib
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation

# ============== CONFIGURATION ==============

# Network
PI_IP = "192.168.10.85"
VIDEO_PORT = 5000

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

# Blob detection settings
# - MIN reduced since we're close to camera and ellipses can be thin
# - MAX increased significantly to handle close-up and elliptical markers
THRESHOLD = 167
MIN_BLOB_AREA = 20
MAX_BLOB_AREA = 10000

# ============== BLOB DETECTION ==============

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

# ============== CORRESPONDENCE SOLVER ==============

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
    from itertools import permutations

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

# ============== POSE ESTIMATION ==============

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

# ============== VISUALIZATION ==============

class PoseVisualizer:
    """Real-time 6-DOF pose visualization with matplotlib

    Uses blitting for efficient updates to avoid memory leaks.
    """

    def __init__(self, history_length=100):
        self.history_length = history_length

        # Data buffers
        self.times = deque(maxlen=history_length)
        self.x_data = deque(maxlen=history_length)
        self.y_data = deque(maxlen=history_length)
        self.z_data = deque(maxlen=history_length)
        self.roll_data = deque(maxlen=history_length)
        self.pitch_data = deque(maxlen=history_length)
        self.yaw_data = deque(maxlen=history_length)

        self.start_time = time.time()
        self.lock = threading.Lock()
        self._closed = False

        # Setup figure with non-interactive backend initially
        self.fig, self.axes = plt.subplots(2, 3, figsize=(14, 8))
        self.fig.suptitle('6-DOF Pose Tracking', fontsize=14)

        # Create line objects
        self.lines = {}
        self.backgrounds = {}
        titles = [('X (mm)', 'x'), ('Y (mm)', 'y'), ('Z (mm)', 'z'),
                  ('Roll (°)', 'roll'), ('Pitch (°)', 'pitch'), ('Yaw (°)', 'yaw')]

        for idx, (title, key) in enumerate(titles):
            ax = self.axes[idx // 3, idx % 3]
            line, = ax.plot([], [], 'b-', linewidth=1, animated=True)
            ax.set_title(title)
            ax.set_xlabel('Time (s)')
            ax.grid(True, alpha=0.3)
            ax.set_xlim(0, 10)

            if 'mm' in title:
                ax.set_ylim(-50, 300)
            else:
                ax.set_ylim(-180, 180)

            self.lines[key] = (ax, line)

        plt.tight_layout()

        # Show figure and capture backgrounds for blitting
        self.fig.canvas.draw()
        plt.show(block=False)

        # Store backgrounds for each axis
        for key, (ax, line) in self.lines.items():
            self.backgrounds[key] = self.fig.canvas.copy_from_bbox(ax.bbox)

        self._redraw_count = 0

    def update(self, tvec, euler):
        """Update pose data"""
        if self._closed:
            return

        with self.lock:
            t = time.time() - self.start_time
            self.times.append(t)

            if tvec is not None:
                self.x_data.append(tvec[0])
                self.y_data.append(tvec[1])
                self.z_data.append(tvec[2])
            else:
                self.x_data.append(np.nan)
                self.y_data.append(np.nan)
                self.z_data.append(np.nan)

            if euler is not None:
                self.roll_data.append(euler[0])
                self.pitch_data.append(euler[1])
                self.yaw_data.append(euler[2])
            else:
                self.roll_data.append(np.nan)
                self.pitch_data.append(np.nan)
                self.yaw_data.append(np.nan)

    def redraw(self):
        """Redraw plots using blitting for efficiency"""
        if self._closed:
            return

        try:
            with self.lock:
                if len(self.times) < 2:
                    return

                times = list(self.times)
                data_map = {
                    'x': self.x_data, 'y': self.y_data, 'z': self.z_data,
                    'roll': self.roll_data, 'pitch': self.pitch_data, 'yaw': self.yaw_data
                }

                self._redraw_count += 1
                need_full_redraw = (self._redraw_count % 30 == 0)  # Full redraw every 30 frames

                for key, (ax, line) in self.lines.items():
                    data = list(data_map[key])
                    line.set_data(times, data)

                    # Auto-scale axes periodically
                    if need_full_redraw:
                        ax.set_xlim(max(0, times[-1] - 10), times[-1] + 0.5)
                        valid_data = [d for d in data if not np.isnan(d)]
                        if valid_data:
                            ymin, ymax = min(valid_data), max(valid_data)
                            margin = (ymax - ymin) * 0.1 + 5
                            ax.set_ylim(ymin - margin, ymax + margin)

            # Use blitting for fast updates, full redraw periodically
            if need_full_redraw:
                self.fig.canvas.draw_idle()
                # Recapture backgrounds after full redraw
                self.fig.canvas.flush_events()
                for key, (ax, line) in self.lines.items():
                    self.backgrounds[key] = self.fig.canvas.copy_from_bbox(ax.bbox)
            else:
                # Blit update (fast)
                for key, (ax, line) in self.lines.items():
                    self.fig.canvas.restore_region(self.backgrounds[key])
                    ax.draw_artist(line)
                    self.fig.canvas.blit(ax.bbox)

            self.fig.canvas.flush_events()

        except Exception as e:
            # Handle cases where figure was closed
            if "closed" in str(e).lower() or self._closed:
                return
            print(f"Visualization error: {e}")

    def close(self):
        """Clean up resources"""
        self._closed = True
        try:
            plt.close(self.fig)
        except:
            pass

# ============== MAIN TRACKER ==============

class Tracker:
    def __init__(self):
        self.video_sock = None
        self.running = False
        self.visualizer = None

        # Stats
        self.frame_count = 0
        self.fps = 0
        self.last_fps_time = time.time()

    def connect(self):
        """Connect to Pi video stream"""
        print(f"Connecting to Pi at {PI_IP}:{VIDEO_PORT}...")

        for attempt in range(10):
            try:
                self.video_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.video_sock.settimeout(5.0)
                self.video_sock.connect((PI_IP, VIDEO_PORT))
                self.video_sock.settimeout(2.0)
                print("Connected!")
                return True
            except (ConnectionRefusedError, socket.timeout):
                print(f"  Attempt {attempt + 1}/10 - waiting for Pi...")
                time.sleep(2)

        return False

    def recv_frame(self):
        """Receive one frame from Pi"""
        try:
            # Read 4-byte length header
            header = b''
            while len(header) < 4:
                chunk = self.video_sock.recv(4 - len(header))
                if not chunk:
                    return None
                header += chunk

            length = struct.unpack('!I', header)[0]

            # Read frame data
            data = b''
            while len(data) < length:
                chunk = self.video_sock.recv(min(65536, length - len(data)))
                if not chunk:
                    return None
                data += chunk

            # Decode JPEG
            arr = np.frombuffer(data, dtype=np.uint8)
            frame = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
            return frame

        except Exception as e:
            return None

    def process_frame(self, frame):
        """Full tracking pipeline"""
        # Blob detection
        blobs, binary = detect_blobs(frame, THRESHOLD, MIN_BLOB_AREA, MAX_BLOB_AREA)

        # Correspondence matching
        sorted_blobs, match_error = solve_correspondence(blobs)

        # Pose estimation
        tvec, euler, success = estimate_pose(sorted_blobs, CAMERA_MATRIX, DIST_COEFFS)

        return blobs, sorted_blobs, binary, tvec, euler, success, match_error

    def draw_overlay(self, frame, blobs, sorted_blobs, tvec, euler, success):
        """Draw tracking visualization on frame"""
        display = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)

        # Draw all detected blobs
        for i, (cx, cy, area) in enumerate(blobs):
            cv2.circle(display, (int(cx), int(cy)), 5, (100, 100, 100), 1)

        # Draw matched blobs with marker IDs
        if sorted_blobs is not None:
            colors = [(0, 255, 0), (255, 0, 0), (0, 255, 255), (255, 0, 255)]  # M0-M3
            for i, (cx, cy) in enumerate(sorted_blobs):
                cv2.circle(display, (int(cx), int(cy)), 8, colors[i], 2)
                cv2.putText(display, f"M{i}", (int(cx) + 10, int(cy) - 10),
                           cv2.FONT_HERSHEY_SIMPLEX, 0.5, colors[i], 2)

        # Draw pose info
        h = frame.shape[0]
        if success and tvec is not None and euler is not None:
            info = [
                f"X: {tvec[0]:7.1f} mm",
                f"Y: {tvec[1]:7.1f} mm",
                f"Z: {tvec[2]:7.1f} mm",
                f"Roll:  {euler[0]:6.1f} deg",
                f"Pitch: {euler[1]:6.1f} deg",
                f"Yaw:   {euler[2]:6.1f} deg",
                f"FPS: {self.fps:.1f}",
            ]
            cv2.rectangle(display, (5, h - 170), (180, h - 5), (0, 0, 0), -1)
            for i, text in enumerate(info):
                cv2.putText(display, text, (10, h - 150 + i * 22),
                           cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
        else:
            cv2.putText(display, "TRACKING LOST", (10, h - 30),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
            cv2.putText(display, f"Blobs: {len(blobs)}", (10, h - 60),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)

        return display

    def run(self):
        """Main tracking loop"""
        print("\n" + "=" * 60)
        print("6-DOF Tracker - Phase 2/3/4")
        print("=" * 60)
        print("\nControls:")
        print("  Q - Quit")
        print("  S - Save snapshot")
        print("  +/- - Adjust threshold")
        print("=" * 60 + "\n")

        if not self.connect():
            print("Failed to connect to Pi")
            return

        self.running = True
        self.visualizer = PoseVisualizer()

        cv2.namedWindow('6-DOF Tracker', cv2.WINDOW_NORMAL)
        cv2.namedWindow('Binary', cv2.WINDOW_NORMAL)

        global THRESHOLD
        plot_update_interval = 0.1  # Update plots every 100ms
        last_plot_update = time.time()

        try:
            while self.running:
                frame = self.recv_frame()
                if frame is None:
                    print("Lost connection, reconnecting...")
                    if not self.connect():
                        break
                    continue

                # Process frame
                blobs, sorted_blobs, binary, tvec, euler, success, match_error = self.process_frame(frame)

                # Update visualizer
                self.visualizer.update(tvec, euler)

                # Draw overlay
                display = self.draw_overlay(frame, blobs, sorted_blobs, tvec, euler, success)

                # Show windows
                cv2.imshow('6-DOF Tracker', display)
                cv2.imshow('Binary', binary)

                # Update plots periodically
                if time.time() - last_plot_update > plot_update_interval:
                    self.visualizer.redraw()
                    last_plot_update = time.time()

                # Update FPS
                self.frame_count += 1
                if self.frame_count % 30 == 0:
                    now = time.time()
                    self.fps = 30 / (now - self.last_fps_time)
                    self.last_fps_time = now

                # Handle keyboard
                key = cv2.waitKey(1) & 0xFF
                if key == ord('q'):
                    break
                elif key == ord('+') or key == ord('='):
                    THRESHOLD = min(255, THRESHOLD + 5)
                    print(f"Threshold: {THRESHOLD}")
                elif key == ord('-'):
                    THRESHOLD = max(0, THRESHOLD - 5)
                    print(f"Threshold: {THRESHOLD}")
                elif key == ord('s'):
                    cv2.imwrite(f"tracker_snapshot_{int(time.time())}.png", frame)
                    print("Snapshot saved")

        except KeyboardInterrupt:
            pass
        except Exception as e:
            print(f"\nTracker error: {e}")
        finally:
            self.running = False
            if self.video_sock:
                try:
                    self.video_sock.close()
                except:
                    pass
            if self.visualizer:
                self.visualizer.close()
            cv2.destroyAllWindows()
            plt.close('all')
            print("\nTracker stopped")

if __name__ == "__main__":
    tracker = Tracker()
    tracker.run()
