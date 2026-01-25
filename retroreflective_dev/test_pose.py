#!/usr/bin/env python3
"""Test full 6-DOF pose pipeline with single frame"""
import socket
import struct
import cv2
import numpy as np
from itertools import permutations

PI_IP = "192.168.10.85"
VIDEO_PORT = 5000

# Camera calibration
CAMERA_MATRIX = np.array([
    [693.0, 0, 320],
    [0, 693.0, 240],
    [0, 0, 1]
], dtype=np.float64)

DIST_COEFFS = np.array([-0.35061666, -0.44273534, 0.00262325, 0.00457816, 0.9311811], dtype=np.float64)

# 3D Model (mm) - M0 at TOP-LEFT
MODEL_3D = np.array([
    [0.0,   0.0,  0.0],   # M0 - top-left
    [50.0,  0.0,  0.0],   # M1 - top-right
    [25.0, 50.0,  0.0],   # M2 - center
    [0.0,  75.0,  0.0],   # M3 - bottom-left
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

    # Light morphological opening to clean noise
    kernel = np.ones((3,3), np.uint8)
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)

    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    blobs = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if min_area < area < max_area:
            # Filter by solidity (accepts ellipses)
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
    return blobs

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

# Connect and receive one frame
print(f"Connecting to {PI_IP}:{VIDEO_PORT}...")
sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.settimeout(5.0)
sock.connect((PI_IP, VIDEO_PORT))
print("Connected!")

header = b''
while len(header) < 4:
    header += sock.recv(4 - len(header))
length = struct.unpack('!I', header)[0]

data = b''
while len(data) < length:
    data += sock.recv(min(65536, length - len(data)))
sock.close()

arr = np.frombuffer(data, dtype=np.uint8)
frame = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)

# Full pipeline
print(f"\nFrame shape: {frame.shape}")
print(f"Frame min/max: {frame.min()} / {frame.max()}")

blobs = detect_blobs(frame)
print(f"\nBlobs detected: {len(blobs)}")
for i, (cx, cy, area) in enumerate(blobs):
    print(f"  Blob {i}: ({cx:.1f}, {cy:.1f}), area={area:.0f}")

sorted_blobs, match_error = solve_correspondence(blobs)
print(f"\nCorrespondence match error: {match_error:.4f}")

if sorted_blobs is not None:
    print("Matched blob positions (M0-M3):")
    for i, (cx, cy) in enumerate(sorted_blobs):
        print(f"  M{i}: ({cx:.1f}, {cy:.1f})")

    tvec, euler, success = estimate_pose(sorted_blobs)

    if success:
        print(f"\n=== 6-DOF POSE ===")
        print(f"Position (mm):")
        print(f"  X: {tvec[0]:7.1f}")
        print(f"  Y: {tvec[1]:7.1f}")
        print(f"  Z: {tvec[2]:7.1f}")
        print(f"\nRotation (degrees):")
        print(f"  Roll:  {euler[0]:6.1f}")
        print(f"  Pitch: {euler[1]:6.1f}")
        print(f"  Yaw:   {euler[2]:6.1f}")

        # Sanity check: Z should be ~203mm (8 inches)
        print(f"\nSanity check: Z={tvec[2]:.1f}mm (expected ~203mm for 8 inch distance)")
    else:
        print("solvePnP failed!")
else:
    print("Correspondence matching failed!")
