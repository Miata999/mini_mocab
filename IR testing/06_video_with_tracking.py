#!/usr/bin/env python3
"""
Video stream with blob detection overlay.
Draws detected IR blobs on video and streams to laptop.

This is slower than raw video streaming because we process each frame,
but allows you to see the tracking in real-time.

Usage on Pi:   python3 06_video_with_tracking.py --host <laptop-ip>
Usage on laptop: ./receive_stream.sh
"""

from picamera2 import Picamera2
import numpy as np
import cv2
import socket
import time
import argparse
import struct
import sys


class ThresholdDetector:
    """Fast threshold-based blob detection."""

    def __init__(self, threshold=200, min_area=10, max_area=5000):
        self.threshold = threshold
        self.min_area = min_area
        self.max_area = max_area

    def detect(self, gray):
        """Returns list of (x, y, area) tuples."""
        _, binary = cv2.threshold(gray, self.threshold, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        blobs = []
        for contour in contours:
            area = cv2.contourArea(contour)
            if self.min_area < area < self.max_area:
                M = cv2.moments(contour)
                if M["m00"] > 0:
                    cx = M["m10"] / M["m00"]
                    cy = M["m01"] / M["m00"]
                    blobs.append((cx, cy, area))

        return blobs


def stream_with_tracking(host, port=5000, resolution=(640, 480), fps=30,
                         exposure=50, gain=1.0, threshold=200):
    """Stream video with blob detection overlay."""

    print("=" * 60)
    print("IR Video Stream with Blob Tracking Overlay")
    print("=" * 60)
    print(f"Streaming to: {host}:{port}")
    print(f"Resolution: {resolution[0]}x{resolution[1]}")
    print(f"Target FPS: {fps}")
    print(f"Exposure: {exposure/1000:.2f}ms, Gain: {gain:.1f}x")
    print(f"Detection threshold: {threshold}")
    print()
    print("On laptop, run: ./receive_stream.sh")
    print("Or: ffplay -fflags nobuffer udp://0.0.0.0:5000")
    print()
    print("Press Ctrl+C to stop")
    print("=" * 60)
    sys.stdout.flush()

    # Initialize camera
    picam2 = Picamera2()
    config = picam2.create_video_configuration(
        main={"size": resolution, "format": "RGB888"},
        controls={
            "AeEnable": False,
            "ExposureTime": exposure,
            "AnalogueGain": gain,
            "FrameRate": fps
        },
        buffer_count=4
    )
    picam2.configure(config)

    # Initialize detector
    detector = ThresholdDetector(threshold=threshold)

    # Initialize UDP socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    addr = (host, port)

    # MJPEG-style streaming (simpler than H.264 for overlay)
    # Each frame is JPEG encoded and sent as UDP packet

    picam2.start()
    time.sleep(0.5)

    frame_count = 0
    start_time = time.perf_counter()
    fps_time = start_time
    fps_count = 0

    print("\nStreaming started...")
    sys.stdout.flush()

    try:
        while True:
            # Capture frame (RGB)
            frame = picam2.capture_array()

            # Convert to grayscale for detection
            gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)

            # Detect blobs
            blobs = detector.detect(gray)

            # Draw overlay on frame
            # Convert RGB to BGR for OpenCV drawing (then back won't matter for grayscale display)
            display = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)

            # Draw detected blobs
            for i, (x, y, area) in enumerate(blobs):
                # Draw circle at blob center
                cv2.circle(display, (int(x), int(y)), 15, (0, 255, 0), 2)
                # Draw crosshair
                cv2.line(display, (int(x)-10, int(y)), (int(x)+10, int(y)), (0, 255, 0), 1)
                cv2.line(display, (int(x), int(y)-10), (int(x), int(y)+10), (0, 255, 0), 1)
                # Label with index
                cv2.putText(display, str(i), (int(x)+12, int(y)-5),
                           cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)

            # Draw status bar
            elapsed = time.perf_counter() - start_time
            status = f"Blobs: {len(blobs)} | Frame: {frame_count} | Time: {elapsed:.1f}s"
            cv2.putText(display, status, (10, 25),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

            # Draw blob positions
            if blobs:
                pos_text = " | ".join([f"({x:.0f},{y:.0f})" for x, y, _ in blobs[:5]])
                cv2.putText(display, pos_text, (10, resolution[1] - 10),
                           cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)

            # Encode as JPEG with lower quality for smaller packets
            encode_params = [cv2.IMWRITE_JPEG_QUALITY, 50]
            _, jpeg = cv2.imencode('.jpg', display, encode_params)
            jpeg_bytes = jpeg.tobytes()

            # Send via UDP - single packet only (drop if too large)
            if len(jpeg_bytes) < 65000:
                sock.sendto(jpeg_bytes, addr)

            frame_count += 1
            fps_count += 1

            # Calculate and print FPS periodically
            now = time.perf_counter()
            if now - fps_time >= 2.0:
                actual_fps = fps_count / (now - fps_time)
                print(f"FPS: {actual_fps:.1f} | Blobs: {len(blobs)} | Frame: {frame_count}")
                sys.stdout.flush()
                fps_time = now
                fps_count = 0

    except KeyboardInterrupt:
        print("\nStopping...")

    finally:
        picam2.stop()
        sock.close()

        total_time = time.perf_counter() - start_time
        avg_fps = frame_count / total_time
        print(f"\nSent {frame_count} frames in {total_time:.1f}s (avg {avg_fps:.1f} fps)")


def main():
    parser = argparse.ArgumentParser(description='Video stream with blob tracking overlay')
    parser.add_argument('--host', required=True, help='Laptop IP address')
    parser.add_argument('--port', type=int, default=5000, help='UDP port')
    parser.add_argument('--width', type=int, default=640, help='Frame width')
    parser.add_argument('--height', type=int, default=480, help='Frame height')
    parser.add_argument('--fps', type=int, default=30, help='Target frame rate')
    parser.add_argument('--exposure', type=int, default=50, help='Exposure (microseconds)')
    parser.add_argument('--gain', type=float, default=1.0, help='Analog gain')
    parser.add_argument('--threshold', type=int, default=200, help='Detection threshold')

    args = parser.parse_args()

    stream_with_tracking(
        host=args.host,
        port=args.port,
        resolution=(args.width, args.height),
        fps=args.fps,
        exposure=args.exposure,
        gain=args.gain,
        threshold=args.threshold
    )


if __name__ == "__main__":
    main()
