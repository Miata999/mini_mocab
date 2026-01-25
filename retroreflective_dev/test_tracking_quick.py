#!/usr/bin/env python3
"""Quick tracking test - runs for N frames and logs pose data"""
import socket
import struct
import cv2
import numpy as np
from itertools import permutations
import time

PI_IP = "192.168.10.85"
VIDEO_PORT = 5000
NUM_FRAMES = 60  # ~2 seconds at 30fps

# Camera calibration
CAMERA_MATRIX = np.array([
    [693.0, 0, 320],
    [0, 693.0, 240],
    [0, 0, 1]
], dtype=np.float64)

DIST_COEFFS = np.array([-0.35061666, -0.44273534, 0.00262325, 0.00457816, 0.9311811], dtype=np.float64)

# 3D Model
MODEL_3D = np.array([
    [0.0,   0.0,  0.0],
    [50.0,  0.0,  0.0],
    [25.0, 50.0,  0.0],
    [0.0,  75.0,  0.0],
], dtype=np.float64)

def compute_distance_matrix(points):
    n = len(points)
    dists = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            dists[i, j] = np.linalg.norm(np.array(points[i][:2]) - np.array(points[j][:2]))
    return dists

MODEL_DISTS = compute_distance_matrix(MODEL_3D[:, :2])
MODEL_DISTS_NORM = MODEL_DISTS / np.max(MODEL_DISTS)

def detect_blobs(frame, threshold=167, min_area=20, max_area=10000):
    _, binary = cv2.threshold(frame, threshold, 255, cv2.THRESH_BINARY)
    kernel = np.ones((3,3), np.uint8)
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    blobs = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if min_area < area < max_area:
            hull = cv2.convexHull(cnt)
            hull_area = cv2.contourArea(hull)
            if hull_area > 0:
                solidity = area / hull_area
                if solidity > 0.7:
                    M = cv2.moments(cnt)
                    if M['m00'] > 0:
                        cx = M['m10'] / M['m00']
                        cy = M['m01'] / M['m00']
                        blobs.append((cx, cy, area))
    return blobs, binary

def solve_correspondence(blobs_2d):
    if len(blobs_2d) != 4:
        return None, float('inf')
    blobs_array = np.array([(b[0], b[1]) for b in blobs_2d])
    blob_dists = compute_distance_matrix(blobs_array)
    blob_dists_norm = blob_dists / np.max(blob_dists)
    best_error = float('inf')
    best_perm = None
    for perm in permutations(range(4)):
        reordered_dists = blob_dists_norm[np.ix_(perm, perm)]
        error = np.sum((reordered_dists - MODEL_DISTS_NORM) ** 2)
        if error < best_error:
            best_error = error
            best_perm = perm
    if best_error > 0.1:
        return None, best_error
    sorted_blobs = blobs_array[list(best_perm), :]
    return sorted_blobs, best_error

def estimate_pose(points_2d):
    if points_2d is None:
        return None, None, False
    points_2d = points_2d.reshape(-1, 1, 2).astype(np.float64)
    points_2d_undist = cv2.undistortPoints(points_2d, CAMERA_MATRIX, DIST_COEFFS, P=CAMERA_MATRIX)
    success, rvec, tvec = cv2.solvePnP(
        MODEL_3D, points_2d_undist, CAMERA_MATRIX,
        distCoeffs=None, flags=cv2.SOLVEPNP_ITERATIVE
    )
    if not success:
        return None, None, False
    R, _ = cv2.Rodrigues(rvec)
    sy = np.sqrt(R[0, 0]**2 + R[1, 0]**2)
    if sy > 1e-6:
        roll = np.arctan2(R[2, 1], R[2, 2])
        pitch = np.arctan2(-R[2, 0], sy)
        yaw = np.arctan2(R[1, 0], R[0, 0])
    else:
        roll = np.arctan2(-R[1, 2], R[1, 1])
        pitch = np.arctan2(-R[2, 0], sy)
        yaw = 0
    euler = np.degrees([roll, pitch, yaw])
    return tvec.flatten(), euler, True

# Connect
print(f"Connecting to {PI_IP}:{VIDEO_PORT}...")
sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.settimeout(5.0)
sock.connect((PI_IP, VIDEO_PORT))
sock.settimeout(2.0)
print("Connected!")

# Track
print(f"\nTracking {NUM_FRAMES} frames...\n")
poses = []
start_time = time.time()
tracking_lost = 0

for i in range(NUM_FRAMES):
    # Receive frame
    header = b''
    while len(header) < 4:
        header += sock.recv(4 - len(header))
    length = struct.unpack('!I', header)[0]
    data = b''
    while len(data) < length:
        data += sock.recv(min(65536, length - len(data)))

    arr = np.frombuffer(data, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)

    # Process
    blobs, binary = detect_blobs(frame)
    sorted_blobs, match_error = solve_correspondence(blobs)
    tvec, euler, success = estimate_pose(sorted_blobs)

    if success:
        poses.append({
            'frame': i,
            'x': tvec[0], 'y': tvec[1], 'z': tvec[2],
            'roll': euler[0], 'pitch': euler[1], 'yaw': euler[2],
            'blobs': len(blobs)
        })
        if i % 10 == 0:
            print(f"Frame {i:3d}: Z={tvec[2]:6.1f}mm  Roll={euler[0]:5.1f}°  Blobs={len(blobs)}")
    else:
        tracking_lost += 1
        if i % 10 == 0:
            print(f"Frame {i:3d}: TRACKING LOST (blobs={len(blobs)})")

    # Save first frame
    if i == 0:
        cv2.imwrite('tracking_test_frame.png', frame)
        cv2.imwrite('tracking_test_binary.png', binary)

elapsed = time.time() - start_time
sock.close()

# Stats
print(f"\n{'='*50}")
print(f"TRACKING TEST RESULTS")
print(f"{'='*50}")
print(f"Frames processed: {NUM_FRAMES}")
print(f"Tracking lost: {tracking_lost} ({100*tracking_lost/NUM_FRAMES:.1f}%)")
print(f"Effective FPS: {NUM_FRAMES/elapsed:.1f}")

if poses:
    x_vals = [p['x'] for p in poses]
    y_vals = [p['y'] for p in poses]
    z_vals = [p['z'] for p in poses]
    roll_vals = [p['roll'] for p in poses]
    pitch_vals = [p['pitch'] for p in poses]
    yaw_vals = [p['yaw'] for p in poses]

    print(f"\nPosition (mm):")
    print(f"  X: mean={np.mean(x_vals):6.1f}  std={np.std(x_vals):5.2f}")
    print(f"  Y: mean={np.mean(y_vals):6.1f}  std={np.std(y_vals):5.2f}")
    print(f"  Z: mean={np.mean(z_vals):6.1f}  std={np.std(z_vals):5.2f}")

    print(f"\nRotation (degrees):")
    print(f"  Roll:  mean={np.mean(roll_vals):6.1f}  std={np.std(roll_vals):5.2f}")
    print(f"  Pitch: mean={np.mean(pitch_vals):6.1f}  std={np.std(pitch_vals):5.2f}")
    print(f"  Yaw:   mean={np.mean(yaw_vals):6.1f}  std={np.std(yaw_vals):5.2f}")
