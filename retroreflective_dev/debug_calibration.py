#!/usr/bin/env python3
import cv2
import cv2.aruco as aruco
import numpy as np
import glob
import os

# Configuration
MARKER_SIZE_MM = 50.8
TARGET_DICT = aruco.DICT_APRILTAG_36h11
IMAGE_DIR = "../config/calibration_images"

def main():
    print("Loading images...")
    images = sorted(glob.glob(os.path.join(IMAGE_DIR, "*.png")))
    if not images:
        print("No images found!")
        return

    # Setup ArUco
    aruco_dict = aruco.getPredefinedDictionary(TARGET_DICT)
    aruco_params = aruco.DetectorParameters()
    detector = aruco.ArucoDetector(aruco_dict, aruco_params)

    # 3D Model
    objp = np.array([
        [-MARKER_SIZE_MM/2,  MARKER_SIZE_MM/2, 0],
        [ MARKER_SIZE_MM/2,  MARKER_SIZE_MM/2, 0],
        [ MARKER_SIZE_MM/2, -MARKER_SIZE_MM/2, 0],
        [-MARKER_SIZE_MM/2, -MARKER_SIZE_MM/2, 0]
    ], dtype=np.float64)

    captured_objpoints = []
    captured_imgpoints = []
    img_shape = None

    print(f"Processing {len(images)} images...")
    for fname in images:
        frame = cv2.imread(fname)
        if frame is None: continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if img_shape is None:
            img_shape = gray.shape

        corners, ids, rejected = detector.detectMarkers(gray)
        
        if ids is not None:
            for i, marker_id in enumerate(ids):
                if marker_id[0] == 0:
                    # Found it
                    captured_imgpoints.append(corners[i])
                    captured_objpoints.append(np.expand_dims(objp, 0))
                    break
    
    print(f"Valid frames: {len(captured_objpoints)}")

    # Prepare for fisheye
    # Try different shapes if 1 crashes
    
    # Attempt 3: (N, 3) - Straight 2D array per view
    final_obj = [x.reshape(4, 3).astype(np.float64) for x in captured_objpoints]
    final_img = [x.reshape(4, 2).astype(np.float64) for x in captured_imgpoints]
    
    K = np.zeros((3, 3))
    D = np.zeros((4, 1))
    
    flags = cv2.fisheye.CALIB_RECOMPUTE_EXTRINSIC
    
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 1e-6)

    final_obj = [x.reshape(1, 4, 3).astype(np.float64) for x in captured_objpoints]
    final_img = [x.reshape(1, 4, 2).astype(np.float64) for x in captured_imgpoints]

    K = np.zeros((3, 3))
    D = np.zeros((4, 1))
    rvecs = []
    tvecs = []

    print(f"Obj shape: {final_obj[0].shape}, dtype: {final_obj[0].dtype}")

    print("Running STANDARD calibration check...")
    try:
        # Standard calibration shapes: (N, 4, 3) image: (N, 4, 2)
        # Using list of arrays, each (4,3)
        final_obj_std = [x.reshape(4, 3).astype(np.float32) for x in captured_objpoints]
        final_img_std = [x.reshape(4, 2).astype(np.float32) for x in captured_imgpoints]
        
        rms, mtx, dist, rvecs, tvecs = cv2.calibrateCamera(
            final_obj_std,
            final_img_std,
            img_shape[::-1],
            None,
            None
        )
        print(f"Standard Calibration SUCCESS! RMS: {rms}")
    except cv2.error as e:
        print(f"Standard Error: {e}")

if __name__ == "__main__":
    main()
