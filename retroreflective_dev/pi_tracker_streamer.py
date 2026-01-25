#!/usr/bin/env python3
"""
Pi-side video streamer for 6-DOF tracking

Captures IR camera frames and streams to laptop over TCP.
Uses Phase 0 verified exposure/gain settings.

Usage: python3 pi_tracker_streamer.py
"""

import socket
import struct
import time
import cv2
import numpy as np
from picamera2 import Picamera2

# Configuration
LISTEN_PORT = 5000
RESOLUTION = (640, 480)
JPEG_QUALITY = 80
TARGET_FPS = 30

# Camera settings from Phase 0 (IR optimized)
EXPOSURE_US = 100      # 0.1ms (from Phase 0 - low to avoid washout)
ANALOG_GAIN = 1.0      # Low gain

def main():
    print("=" * 50)
    print("6-DOF Tracker - Pi Video Streamer")
    print("=" * 50)

    # Initialize camera
    print(f"\nInitializing camera...")
    print(f"  Resolution: {RESOLUTION}")
    print(f"  Exposure: {EXPOSURE_US}us")
    print(f"  Gain: {ANALOG_GAIN}")

    picam = Picamera2()
    config = picam.create_video_configuration(
        main={"size": RESOLUTION, "format": "YUV420"},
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

    # Setup server socket
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("0.0.0.0", LISTEN_PORT))
    server.listen(1)
    print(f"\nWaiting for connection on port {LISTEN_PORT}...")

    frame_interval = 1.0 / TARGET_FPS

    try:
        while True:
            # Accept connection
            conn, addr = server.accept()
            print(f"Client connected: {addr}")

            frame_count = 0
            start_time = time.time()

            try:
                while True:
                    loop_start = time.time()

                    # Capture frame
                    yuv = picam.capture_array()
                    gray = yuv[:RESOLUTION[1], :RESOLUTION[0]]  # Y channel

                    # Compress to JPEG
                    _, jpeg = cv2.imencode('.jpg', gray, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
                    data = jpeg.tobytes()

                    # Send with length prefix
                    header = struct.pack('!I', len(data))
                    try:
                        conn.sendall(header + data)
                    except (BrokenPipeError, ConnectionResetError):
                        print("Client disconnected")
                        break

                    frame_count += 1

                    # Print stats every second
                    if frame_count % TARGET_FPS == 0:
                        elapsed = time.time() - start_time
                        fps = frame_count / elapsed
                        print(f"Frame {frame_count}, FPS: {fps:.1f}, Size: {len(data)} bytes")

                    # Rate limiting
                    elapsed = time.time() - loop_start
                    if elapsed < frame_interval:
                        time.sleep(frame_interval - elapsed)

            except Exception as e:
                print(f"Streaming error: {e}")
            finally:
                conn.close()

            print("Waiting for new connection...")

    except KeyboardInterrupt:
        print("\n\nStopping...")
    finally:
        picam.stop()
        server.close()
        print("Streamer stopped")

if __name__ == "__main__":
    main()
