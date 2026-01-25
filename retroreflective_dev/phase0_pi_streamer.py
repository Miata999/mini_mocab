#!/usr/bin/env python3
"""
Phase 0: Pi Video Streamer (TCP-based, reliable)

Streams camera frames to laptop over TCP with length-prefixed framing.
Accepts exposure/gain commands from laptop.

Usage: python3 phase0_pi_streamer.py
"""

import socket
import struct
import time
import threading
import cv2
import numpy as np
from picamera2 import Picamera2

# Network config
LAPTOP_IP = "192.168.10.72"
VIDEO_PORT = 5000
CONTROL_PORT = 5001

# Camera defaults (lower for bright IR markers)
EXPOSURE_US = 500      # 0.5ms - start low to avoid washout
GAIN = 2.0             # Low gain
RESOLUTION = (640, 480)
JPEG_QUALITY = 70

class CameraStreamer:
    def __init__(self):
        self.running = False
        self.exposure = EXPOSURE_US
        self.gain = GAIN
        self.picam = None

    def init_camera(self):
        """Initialize the camera with current settings"""
        print(f"Initializing camera: {RESOLUTION}, exp={self.exposure}us, gain={self.gain}")

        self.picam = Picamera2()
        config = self.picam.create_video_configuration(
            main={"size": RESOLUTION, "format": "YUV420"},
            controls={
                "ExposureTime": self.exposure,
                "AnalogueGain": self.gain,
                "AeEnable": False
            },
            buffer_count=2
        )
        self.picam.configure(config)
        self.picam.start()
        time.sleep(0.3)  # Let camera stabilize
        print("Camera ready")

    def update_camera_settings(self, exposure=None, gain=None):
        """Update camera exposure/gain on the fly"""
        if exposure is not None:
            self.exposure = exposure
        if gain is not None:
            self.gain = gain

        try:
            self.picam.set_controls({
                "ExposureTime": self.exposure,
                "AnalogueGain": self.gain
            })
            print(f"Updated: exp={self.exposure}us, gain={self.gain}")
        except Exception as e:
            print(f"Error updating camera: {e}")

    def capture_frame(self):
        """Capture and compress a frame"""
        yuv = self.picam.capture_array()
        gray = yuv[:RESOLUTION[1], :RESOLUTION[0]]  # Y channel
        _, jpeg = cv2.imencode('.jpg', gray, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        return jpeg.tobytes()

    def control_listener(self):
        """Listen for exposure/gain commands from laptop"""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", CONTROL_PORT))
        sock.listen(1)
        print(f"Control listener on port {CONTROL_PORT}")

        while self.running:
            try:
                sock.settimeout(1.0)
                conn, addr = sock.accept()
                print(f"Control connection from {addr}")

                while self.running:
                    data = conn.recv(1024)
                    if not data:
                        break

                    cmd = data.decode().strip()
                    if cmd.startswith("EXP:"):
                        exp = int(cmd[4:])
                        self.update_camera_settings(exposure=exp)
                        conn.send(b"OK\n")
                    elif cmd.startswith("GAIN:"):
                        gain = float(cmd[5:])
                        self.update_camera_settings(gain=gain)
                        conn.send(b"OK\n")
                    elif cmd == "PING":
                        conn.send(b"PONG\n")

            except socket.timeout:
                continue
            except Exception as e:
                print(f"Control error: {e}")

        sock.close()

    def run(self):
        """Main streaming loop"""
        self.running = True
        self.init_camera()

        # Start control listener thread
        ctrl_thread = threading.Thread(target=self.control_listener, daemon=True)
        ctrl_thread.start()

        # Wait for video connection
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", VIDEO_PORT))
        sock.listen(1)
        print(f"Waiting for connection on port {VIDEO_PORT}...")

        try:
            while self.running:
                sock.settimeout(1.0)
                try:
                    conn, addr = sock.accept()
                except socket.timeout:
                    continue

                print(f"Video connection from {addr}")
                frame_count = 0
                start_time = time.time()

                try:
                    while self.running:
                        # Capture frame
                        jpeg_data = self.capture_frame()

                        # Send length-prefixed frame
                        header = struct.pack('!I', len(jpeg_data))
                        conn.sendall(header + jpeg_data)

                        frame_count += 1
                        if frame_count % 30 == 0:
                            fps = frame_count / (time.time() - start_time)
                            print(f"Frame {frame_count}, FPS: {fps:.1f}, exp={self.exposure}, gain={self.gain}")

                        time.sleep(0.033)  # ~30 FPS

                except (BrokenPipeError, ConnectionResetError):
                    print("Client disconnected")

        except KeyboardInterrupt:
            print("\nStopping...")
        finally:
            self.running = False
            if self.picam:
                self.picam.stop()
            sock.close()
            print("Streamer stopped")

if __name__ == "__main__":
    print("=" * 50)
    print("Phase 0: IR Camera Streamer")
    print("=" * 50)
    streamer = CameraStreamer()
    streamer.run()
