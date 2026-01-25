#!/usr/bin/env python3
"""Try to detect what type of marker is in the calibration images"""

import cv2
import numpy as np

image_path = "/home/evan/Documents/mini_mocab/config/calibration_images/frame_001.png"
img = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)

print(f"Image shape: {img.shape}")

# Try all ArUco dictionaries
aruco_dicts = [
    ("DICT_4X4_50", cv2.aruco.DICT_4X4_50),
    ("DICT_4X4_100", cv2.aruco.DICT_4X4_100),
    ("DICT_4X4_250", cv2.aruco.DICT_4X4_250),
    ("DICT_4X4_1000", cv2.aruco.DICT_4X4_1000),
    ("DICT_5X5_50", cv2.aruco.DICT_5X5_50),
    ("DICT_5X5_100", cv2.aruco.DICT_5X5_100),
    ("DICT_5X5_250", cv2.aruco.DICT_5X5_250),
    ("DICT_6X6_50", cv2.aruco.DICT_6X6_50),
    ("DICT_6X6_100", cv2.aruco.DICT_6X6_100),
    ("DICT_6X6_250", cv2.aruco.DICT_6X6_250),
    ("DICT_7X7_50", cv2.aruco.DICT_7X7_50),
    ("DICT_ARUCO_ORIGINAL", cv2.aruco.DICT_ARUCO_ORIGINAL),
    ("DICT_APRILTAG_16h5", cv2.aruco.DICT_APRILTAG_16h5),
    ("DICT_APRILTAG_25h9", cv2.aruco.DICT_APRILTAG_25h9),
    ("DICT_APRILTAG_36h10", cv2.aruco.DICT_APRILTAG_36h10),
    ("DICT_APRILTAG_36h11", cv2.aruco.DICT_APRILTAG_36h11),
]

print("\nTrying all ArUco/AprilTag dictionaries...")

for name, dict_id in aruco_dicts:
    dictionary = cv2.aruco.getPredefinedDictionary(dict_id)
    params = cv2.aruco.DetectorParameters()
    detector = cv2.aruco.ArucoDetector(dictionary, params)

    corners, ids, rejected = detector.detectMarkers(img)

    if ids is not None and len(ids) > 0:
        print(f"✓ {name}: Found {len(ids)} marker(s) with ID(s) {ids.flatten()}")
        print(f"  Corners: {corners[0].reshape(-1, 2)}")
    else:
        print(f"  {name}: No detection")
