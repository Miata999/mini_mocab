#!/usr/bin/env python3
"""
Phase 1: Laptop Calibration Tool
Purpose: Calibrate Pi Camera Fisheye Lens
Target: AruCo Tag ID:0, Dictionary 36h11 (Standard AprilTag)
"""

import socket
import struct
import cv2
import cv2.aruco as aruco
import numpy as np
import time
import os
import threading

# Configuration
PI_IP = "192.168.10.85"
VIDEO_PORT = 5000
MARKER_SIZE_MM = 50.8  # 2 inches
TARGET_DICT = aruco.DICT_APRILTAG_36h11
OUTPUT_DIR = "../config"
OUTPUT_FILE = "camera_intrinsics_fisheye.npz"

class CalibrationTool:
    def __init__(self):
        self.running = False
        self.sock = None
        
        # Calibration State
        self.captured_objpoints = [] # 3D points
        self.captured_imgpoints = [] # 2D points
        self.frame_count = 0
        self.calibrated = False
        
        # Setup ArUco
        self.aruco_dict = aruco.getPredefinedDictionary(TARGET_DICT)
        self.aruco_params = aruco.DetectorParameters()
        self.detector = aruco.ArucoDetector(self.aruco_dict, self.aruco_params)
        
        # 3D Model of the Tag (Z=0)
        # Corners: TopLeft, TopRight, BottomRight, BottomLeft
        self.objp = np.array([
            [-MARKER_SIZE_MM/2,  MARKER_SIZE_MM/2, 0],
            [ MARKER_SIZE_MM/2,  MARKER_SIZE_MM/2, 0],
            [ MARKER_SIZE_MM/2, -MARKER_SIZE_MM/2, 0],
            [-MARKER_SIZE_MM/2, -MARKER_SIZE_MM/2, 0]
        ], dtype=np.float32)
        
        # Create output dir
        if not os.path.exists(OUTPUT_DIR):
            os.makedirs(OUTPUT_DIR)

    def connect(self):
        print(f"Connecting to {PI_IP}...")
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.settimeout(5.0)
            self.sock.connect((PI_IP, VIDEO_PORT))
            self.sock.settimeout(None) # Blocking for stream
            print("Connected!")
            return True
        except Exception as e:
            print(f"Connection failed: {e}")
            return False

    def recv_frame(self):
        try:
            # Header
            header = b''
            while len(header) < 4:
                chunk = self.sock.recv(4 - len(header))
                if not chunk: return None
                header += chunk
            length = struct.unpack('!I', header)[0]
            
            # Data
            data = b''
            while len(data) < length:
                chunk = self.sock.recv(min(65536, length - len(data)))
                if not chunk: return None
                data += chunk
                
            arr = np.frombuffer(data, dtype=np.uint8)
            return cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
        except Exception:
            return None

    def capture_point(self, corners, frame_vis, raw_frame):
        """Add current detection to calibration set"""
        # corners is list of arrays, we need the first marker (ID 0)
        # Structure: corners[0] is (1, 4, 2)
        
        self.captured_imgpoints.append(corners[0]) # (1, 4, 2)
        self.captured_objpoints.append(np.expand_dims(self.objp, 0)) # (1, 4, 3)
        
        # Save frame for debugging/replay
        save_dir = os.path.join(OUTPUT_DIR, "calibration_images")
        if not os.path.exists(save_dir):
            os.makedirs(save_dir)
        
        filename = os.path.join(save_dir, f"frame_{len(self.captured_objpoints):03d}.png")
        cv2.imwrite(filename, raw_frame)
        print(f"Saved {filename}")

        # Visual feedback
        cv2.circle(frame_vis, (30, 30), 20, (0, 255, 0), -1)

    def run_calibration(self, img_shape):
        print("\n" + "="*40)
        print(f"Starting Calibration with {len(self.captured_objpoints)} frames...")
        
        if len(self.captured_objpoints) < 10:
            print("ERROR: need at least 10 frames (30+ recommended)")
            return

        # Prepare data for fisheye
        # cv2.fisheye.calibrate expects vectors of vectors
        # objpoints: vector of (N, 1, 3)
        # imgpoints: vector of (N, 1, 2)
        
        objpoints_merged = np.asarray(self.captured_objpoints, dtype=np.float32).reshape(-1, 1, 3)
        imgpoints_merged = np.asarray(self.captured_imgpoints, dtype=np.float32).reshape(-1, 1, 2)
        
        # However, calibrate expects a list of arrays where each array is points for ONE image
        # My capture_point logic appends (1,4,2), so I have a list of (1,4,2) arrays.
        # Let's verify shape.
        
        N_OK = len(self.captured_imgpoints)
        K = np.zeros((3, 3))
        D = np.zeros((4, 1))
        rvecs = [np.zeros((1, 1, 3), dtype=np.float64) for i in range(N_OK)]
        tvecs = [np.zeros((1, 1, 3), dtype=np.float64) for i in range(N_OK)]
        
        flags = (cv2.fisheye.CALIB_RECOMPUTE_EXTRINSIC +
                 cv2.fisheye.CALIB_CHECK_COND +
                 cv2.fisheye.CALIB_FIX_SKEW)
        
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 1e-6)

        try:
            # Standard Calibration Fallback (Fisheye failed)
            final_obj = [x.reshape(4, 3).astype(np.float32) for x in self.captured_objpoints]
            final_img = [x.reshape(4, 2).astype(np.float32) for x in self.captured_imgpoints]

            rms, K, D, rvecs, tvecs = cv2.calibrateCamera(
                final_obj,
                final_img,
                img_shape[::-1], # (W, H)
                None,
                None
            )
            
            print(f"SUCCESS! RMS Error: {rms:.4f}")
            print(f"K:\n{K}")
            print(f"D:\n{D}")
            
            # Save
            path = os.path.join(OUTPUT_DIR, "camera_intrinsics_standard.npz")
            np.savez(path, K=K, D=D, resolution=img_shape, rms=rms)
            print(f"Saved to {path}")
            self.calibrated = True
            
        except cv2.error as e:
            print(f"Calibration Failed: {e}")

    def run(self):
        if not self.connect(): return
        self.running = True
        
        cv2.namedWindow("Calibration", cv2.WINDOW_NORMAL)
        
        print("\nControls:")
        print("  SPACE : Capture Frame")
        print("  C     : Run Calibration")
        print("  R     : Reset captured points")
        print("  Q     : Quit")
        
        while self.running:
            frame = self.recv_frame()
            if frame is None:
                print("Stream lost")
                break
                
            display = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
            
            # Detect
            corners, ids, rejected = self.detector.detectMarkers(frame)
            
            target_found = False
            if ids is not None:
                aruco.drawDetectedMarkers(display, corners, ids)
                
                # Check for ID 0
                for i, marker_id in enumerate(ids):
                    if marker_id[0] == 0:
                        target_found = True
                        break
            
            # UI Overlay
            count_text = f"Samples: {len(self.captured_objpoints)}"
            color = (0, 255, 0) if len(self.captured_objpoints) >= 20 else (0, 165, 255)
            cv2.putText(display, count_text, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, color, 2)
            
            if self.calibrated:
                cv2.putText(display, "CALIBRATED!", (10, 70), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 255), 2)
            
            cv2.imshow("Calibration", display)
            
            key = cv2.waitKey(1) & 0xFF
            if key == ord('q'):
                break
            elif key == ord(' '):
                if target_found:
                    # Filter: Only add if we don't have too many frames already, or implement temporal debounce
                    # For now, just add. User controls timing.
                    self.capture_point([corners[i]], display, frame) # Pass specific corner detected
                    print(f"Captured! Total: {len(self.captured_objpoints)}")
                else:
                    print("No target ID:0 found!")
            elif key == ord('c'):
                self.run_calibration(frame.shape)
            elif key == ord('r'):
                self.captured_objpoints = []
                self.captured_imgpoints = []
                self.calibrated = False
                print("Reset.")

        cv2.destroyAllWindows()
        self.sock.close()

if __name__ == "__main__":
    tool = CalibrationTool()
    tool.run()
