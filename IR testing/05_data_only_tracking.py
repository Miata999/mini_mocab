#!/usr/bin/env python3
"""
Data-only mode: high-speed blob tracking without video.
Prints blob positions to terminal at maximum frame rate.

Usage: python3 05_data_only_tracking.py [options]

Output format (CSV-like):
  frame,timestamp_ms,num_blobs,x0,y0,x1,y1,...

This mode can achieve much higher frame rates than video streaming
since there's no encoding overhead.
"""

from picamera2 import Picamera2
import numpy as np
import cv2
import time
import argparse
import sys


class FastThresholdDetector:
    """Optimized threshold detector for speed."""

    def __init__(self, threshold=200, min_area=10, max_area=5000):
        self.threshold = threshold
        self.min_area = min_area
        self.max_area = max_area

    def detect(self, gray):
        """Returns list of (x, y) centroids."""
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
                    blobs.append((cx, cy))

        return blobs


def run_data_tracking(resolution=(640, 480), exposure=100, gain=1.0,
                      threshold=200, max_frames=0, target_fps=120,
                      output_format='readable'):
    """
    Run high-speed blob tracking, output positions to terminal.

    Args:
        resolution: (width, height) tuple
        exposure: exposure time in microseconds (shorter = faster)
        gain: analog gain
        threshold: brightness threshold for blob detection
        max_frames: 0 for unlimited, else stop after N frames
        target_fps: requested frame rate
        output_format: 'readable' for human-friendly, 'csv' for machine parsing
    """

    if output_format == 'readable':
        print("=" * 70)
        print("Data-Only IR Tracking Mode")
        print("=" * 70)
        print(f"Resolution: {resolution[0]}x{resolution[1]}")
        print(f"Target FPS: {target_fps}")
        print(f"Exposure: {exposure/1000:.1f}ms, Gain: {gain:.1f}x")
        print(f"Threshold: {threshold}")
        print(f"Max frames: {'unlimited' if max_frames == 0 else max_frames}")
        print("Press Ctrl+C to stop")
        print("=" * 70)
        print()

    picam2 = Picamera2()

    # Configure for speed - lower resolution and short exposure
    config = picam2.create_video_configuration(
        main={"size": resolution, "format": "YUV420"},
        controls={
            "AeEnable": False,
            "ExposureTime": exposure,
            "AnalogueGain": gain,
            "FrameRate": target_fps
        },
        buffer_count=4  # Minimize latency
    )
    picam2.configure(config)

    detector = FastThresholdDetector(threshold=threshold)

    picam2.start()
    time.sleep(0.5)  # Brief settle time

    start_time = time.perf_counter()
    frame_count = 0
    height = resolution[1]

    # For FPS calculation
    fps_interval = 100
    interval_start = start_time

    if output_format == 'csv':
        print("frame,timestamp_ms,num_blobs,blob_data")

    try:
        while True:
            # Capture frame
            frame = picam2.capture_array()
            timestamp = time.perf_counter() - start_time

            # Extract grayscale (Y channel)
            gray = frame[:height, :]

            # Detect blobs
            blobs = detector.detect(gray)

            # Output
            if output_format == 'csv':
                blob_str = ",".join([f"{x:.1f},{y:.1f}" for x, y in blobs])
                print(f"{frame_count},{timestamp*1000:.1f},{len(blobs)},{blob_str}")
            else:
                # Readable format
                if blobs:
                    blob_str = " | ".join([f"({x:.1f},{y:.1f})" for x, y in blobs])
                    print(f"[{frame_count:6d}] t={timestamp*1000:8.1f}ms  blobs={len(blobs):2d}  {blob_str}")
                elif frame_count % 30 == 0:  # Print every 30 frames even if no blobs
                    print(f"[{frame_count:6d}] t={timestamp*1000:8.1f}ms  blobs=0  (no detections)")

            frame_count += 1

            # Calculate and print FPS periodically
            if frame_count % fps_interval == 0:
                now = time.perf_counter()
                interval_fps = fps_interval / (now - interval_start)
                interval_start = now

                if output_format == 'readable':
                    print(f"--- FPS: {interval_fps:.1f} ---")

            # Check frame limit
            if max_frames > 0 and frame_count >= max_frames:
                break

    except KeyboardInterrupt:
        if output_format == 'readable':
            print("\nStopped by user")

    finally:
        picam2.stop()

        total_time = time.perf_counter() - start_time
        avg_fps = frame_count / total_time

        if output_format == 'readable':
            print()
            print("=" * 70)
            print(f"Summary: {frame_count} frames in {total_time:.2f}s")
            print(f"Average FPS: {avg_fps:.1f}")
            print("=" * 70)


def main():
    parser = argparse.ArgumentParser(description='High-speed IR blob tracking (data only)')
    parser.add_argument('--width', type=int, default=640, help='Frame width')
    parser.add_argument('--height', type=int, default=480, help='Frame height')
    parser.add_argument('--exposure', type=int, default=100, help='Exposure (microseconds)')
    parser.add_argument('--gain', type=float, default=1.0, help='Analog gain')
    parser.add_argument('--threshold', type=int, default=200, help='Brightness threshold')
    parser.add_argument('--fps', type=int, default=120, help='Target frame rate')
    parser.add_argument('--frames', type=int, default=0, help='Max frames (0=unlimited)')
    parser.add_argument('--csv', action='store_true', help='Output in CSV format')

    args = parser.parse_args()

    run_data_tracking(
        resolution=(args.width, args.height),
        exposure=args.exposure,
        gain=args.gain,
        threshold=args.threshold,
        target_fps=args.fps,
        max_frames=args.frames,
        output_format='csv' if args.csv else 'readable'
    )


if __name__ == "__main__":
    main()
