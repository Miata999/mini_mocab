#!/usr/bin/env python3
"""
Phase 1: Pi Calibration Streamer
Purpose: Stream clean video for calibration using Visible Light.
Settings: Auto-Exposure ENABLED (unlike Phase 0).
"""

import socket
import struct
import time
import threading
import cv2
import numpy as np
from picamera2 import Picamera2

# Network config
VIDEO_PORT = 5000
CONTROL_PORT = 5001
RESOLUTION = (640, 480)
JPEG_QUALITY = 80  # Higher quality for calibration

class CalibrationStreamer:
    def __init__(self):
        self.running = False
        self.picam = None
        self.exposure_mode = "auto" # or "manual"

    def init_camera(self):
        print(f"Initializing camera for CALIBRATION (Visible Light)...")
        print(f"Resolution: {RESOLUTION}, Exposure: AUTO")

        self.picam = Picamera2()
        
        # Configure for Visible Light (Auto Exposure)
        config = self.picam.create_video_configuration(
            main={"size": RESOLUTION, "format": "YUV420"},
            controls={
                "AeEnable": True,         # Auto Exposure ON
                "FrameRate": 30
            },
            buffer_count=2
        )
        self.picam.configure(config)
        self.picam.start()
        time.sleep(1.0) # Allow AE to settle
        print("Camera ready")

    def capture_frame(self):
        """Capture and compress a frame"""
        yuv = self.picam.capture_array()
        gray = yuv[:RESOLUTION[1], :RESOLUTION[0]]
        _, jpeg = cv2.imencode('.jpg', gray, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        return jpeg.tobytes()

    def control_listener(self):
        """Listen for remote commands (optional for Phase 1)"""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", CONTROL_PORT))
        sock.listen(1)
        
        while self.running:
            try:
                sock.settimeout(1.0)
                conn, addr = sock.accept()
                with conn:
                    while self.running:
                        data = conn.recv(1024)
                        if not data: break
                        cmd = data.decode().strip()
                        # Add basic control if needed later
                        if cmd == "PING":
                            conn.send(b"PONG\n")
            except socket.timeout:
                continue
            except Exception as e:
                print(f"Control error: {e}")
        sock.close()

    def run(self):
        self.running = True
        self.init_camera()

        # Start control thread
        ctrl_thread = threading.Thread(target=self.control_listener, daemon=True)
        ctrl_thread.start()

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", VIDEO_PORT))
        sock.listen(1)
        print(f"Waiting for Calibration Client on port {VIDEO_PORT}...")

        try:
            while self.running:
                sock.settimeout(1.0)
                try:
                    conn, addr = sock.accept()
                except socket.timeout:
                    continue

                print(f"Connected: {addr}")
                frame_count = 0
                
                try:
                    while self.running:
                        jpeg_data = self.capture_frame()
                        
                        # Framing: [Length (4 bytes)] + [Data]
                        header = struct.pack('!I', len(jpeg_data))
                        conn.sendall(header + jpeg_data)
                        
                        frame_count += 1
                        if frame_count % 30 == 0:
                            print(f"Streaming... Frame {frame_count}")
                        
                        time.sleep(0.033) # Cap at ~30fps
                        
                except (BrokenPipeError, ConnectionResetError):
                    print("Client disconnected")

        except KeyboardInterrupt:
            print("\nStopping...")
        finally:
            self.running = False
            if self.picam: self.picam.stop()
            sock.close()

if __name__ == "__main__":
    streamer = CalibrationStreamer()
    streamer.run()
