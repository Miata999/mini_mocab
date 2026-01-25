#!/usr/bin/env python3
"""
Receive MJPEG video stream with tracking overlay from Pi.
Displays video in OpenCV window.

Usage: python3 receive_tracking.py [--port 5000]
"""

import cv2
import numpy as np
import socket
import argparse
import time


def receive_stream(port=5000):
    """Receive and display MJPEG stream."""

    print(f"Listening for video stream on port {port}...")
    print("Press 'q' in video window to quit")
    print()

    # Create UDP socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(('0.0.0.0', port))
    sock.settimeout(5.0)  # 5 second timeout

    # Create window
    cv2.namedWindow('IR Tracking', cv2.WINDOW_NORMAL)
    cv2.resizeWindow('IR Tracking', 960, 720)

    frame_count = 0
    start_time = time.perf_counter()
    fps_time = start_time
    fps_count = 0
    last_frame = None

    print("Waiting for first frame...")

    try:
        while True:
            try:
                # Receive packet
                data, addr = sock.recvfrom(65535)

                if len(data) < 100:
                    continue  # Too small to be a valid JPEG

                # Try to decode as JPEG
                jpg_array = np.frombuffer(data, dtype=np.uint8)
                frame = cv2.imdecode(jpg_array, cv2.IMREAD_COLOR)

                if frame is not None:
                    last_frame = frame
                    frame_count += 1
                    fps_count += 1

                    # Show frame
                    cv2.imshow('IR Tracking', frame)

                    # Calculate FPS periodically
                    now = time.perf_counter()
                    if now - fps_time >= 2.0:
                        actual_fps = fps_count / (now - fps_time)
                        print(f"Receiving: {actual_fps:.1f} fps | Frames: {frame_count}")
                        fps_time = now
                        fps_count = 0

            except socket.timeout:
                print("Timeout - no data received. Waiting...")
                if last_frame is not None:
                    cv2.imshow('IR Tracking', last_frame)

            # Check for quit
            key = cv2.waitKey(1) & 0xFF
            if key == ord('q'):
                break

    except KeyboardInterrupt:
        print("\nStopping...")

    finally:
        sock.close()
        cv2.destroyAllWindows()

        total_time = time.perf_counter() - start_time
        if frame_count > 0:
            avg_fps = frame_count / total_time
            print(f"\nReceived {frame_count} frames in {total_time:.1f}s (avg {avg_fps:.1f} fps)")


def main():
    parser = argparse.ArgumentParser(description='Receive tracking video stream')
    parser.add_argument('--port', type=int, default=5000, help='UDP port to listen on')
    args = parser.parse_args()

    receive_stream(port=args.port)


if __name__ == "__main__":
    main()
