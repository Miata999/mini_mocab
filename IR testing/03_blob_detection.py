#!/usr/bin/env python3
"""
Blob detection comparison: threshold vs SimpleBlobDetector.
Detects bright IR LED spots and reports positions.

Usage: python3 03_blob_detection.py [--frames N] [--method threshold|blob|both]
"""

from picamera2 import Picamera2
import numpy as np
import cv2
import time
import argparse

class ThresholdDetector:
    """Simple threshold-based blob detection - fast and effective for bright spots."""

    def __init__(self, threshold=200, min_area=10, max_area=5000):
        self.threshold = threshold
        self.min_area = min_area
        self.max_area = max_area

    def detect(self, gray):
        """Returns list of (x, y, area) tuples for detected blobs."""
        # Binary threshold
        _, binary = cv2.threshold(gray, self.threshold, 255, cv2.THRESH_BINARY)

        # Find contours
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        blobs = []
        for contour in contours:
            area = cv2.contourArea(contour)
            if self.min_area < area < self.max_area:
                # Calculate centroid
                M = cv2.moments(contour)
                if M["m00"] > 0:
                    cx = M["m10"] / M["m00"]
                    cy = M["m01"] / M["m00"]
                    blobs.append((cx, cy, area))

        return blobs


class OpenCVBlobDetector:
    """OpenCV SimpleBlobDetector - more configurable, slightly slower."""

    def __init__(self):
        params = cv2.SimpleBlobDetector_Params()

        # Detect bright blobs (IR LEDs appear bright)
        params.filterByColor = True
        params.blobColor = 255  # White/bright blobs

        # Area filter
        params.filterByArea = True
        params.minArea = 10
        params.maxArea = 5000

        # Circularity (IR LEDs are roughly circular)
        params.filterByCircularity = True
        params.minCircularity = 0.3

        # Convexity
        params.filterByConvexity = True
        params.minConvexity = 0.5

        # Inertia (roundness)
        params.filterByInertia = True
        params.minInertiaRatio = 0.3

        self.detector = cv2.SimpleBlobDetector_create(params)

    def detect(self, gray):
        """Returns list of (x, y, size) tuples for detected blobs."""
        # SimpleBlobDetector expects dark blobs on light background
        # Invert image since we have bright spots on dark background
        inverted = cv2.bitwise_not(gray)

        keypoints = self.detector.detect(inverted)

        blobs = []
        for kp in keypoints:
            blobs.append((kp.pt[0], kp.pt[1], kp.size))

        return blobs


def run_detection_test(num_frames=100, method='both', resolution=(640, 480),
                       exposure=100, gain=1.0):
    """Run blob detection test and report performance."""

    print("Initializing camera...")
    picam2 = Picamera2()

    config = picam2.create_video_configuration(
        main={"size": resolution, "format": "YUV420"},
        controls={
            "AeEnable": False,
            "ExposureTime": exposure,
            "AnalogueGain": gain,
            "FrameRate": 120  # Request high FPS
        }
    )
    picam2.configure(config)

    print(f"Resolution: {resolution}")
    print(f"Exposure: {exposure/1000:.1f}ms, Gain: {gain:.1f}x")
    print(f"Detection method: {method}")
    print(f"Frames to capture: {num_frames}")

    # Initialize detectors
    threshold_det = ThresholdDetector(threshold=200)
    opencv_det = OpenCVBlobDetector()

    picam2.start()
    time.sleep(1)  # Let camera settle

    # Performance tracking
    threshold_times = []
    opencv_times = []
    capture_times = []

    print("\n" + "=" * 70)
    print(f"{'Frame':>6} {'Capture':>10} {'Threshold':>12} {'OpenCV':>12} {'Blobs':>8}")
    print("-" * 70)

    height = resolution[1]

    for i in range(num_frames):
        # Capture
        t0 = time.perf_counter()
        frame = picam2.capture_array()
        t1 = time.perf_counter()
        capture_times.append(t1 - t0)

        gray = frame[:height, :]  # Y channel

        threshold_blobs = []
        opencv_blobs = []

        # Threshold detection
        if method in ('threshold', 'both'):
            t2 = time.perf_counter()
            threshold_blobs = threshold_det.detect(gray)
            t3 = time.perf_counter()
            threshold_times.append(t3 - t2)

        # OpenCV blob detection
        if method in ('blob', 'both'):
            t4 = time.perf_counter()
            opencv_blobs = opencv_det.detect(gray)
            t5 = time.perf_counter()
            opencv_times.append(t5 - t4)

        # Report every 10 frames
        if i % 10 == 0 or i == num_frames - 1:
            cap_ms = capture_times[-1] * 1000
            thresh_ms = threshold_times[-1] * 1000 if threshold_times else 0
            ocv_ms = opencv_times[-1] * 1000 if opencv_times else 0
            n_blobs = len(threshold_blobs) if threshold_blobs else len(opencv_blobs)

            print(f"{i:>6} {cap_ms:>8.2f}ms {thresh_ms:>10.2f}ms {ocv_ms:>10.2f}ms {n_blobs:>8}")

            # Print blob positions for last frame
            if i == num_frames - 1:
                print("\n" + "-" * 70)
                if threshold_blobs:
                    print("Threshold detected blobs:")
                    for j, (x, y, area) in enumerate(threshold_blobs):
                        print(f"  [{j}] x={x:.1f}, y={y:.1f}, area={area:.0f}")

                if opencv_blobs:
                    print("OpenCV SimpleBlobDetector blobs:")
                    for j, (x, y, size) in enumerate(opencv_blobs):
                        print(f"  [{j}] x={x:.1f}, y={y:.1f}, size={size:.1f}")

    picam2.stop()

    # Summary statistics
    print("\n" + "=" * 70)
    print("Performance Summary")
    print("-" * 70)

    avg_capture = np.mean(capture_times) * 1000
    print(f"Capture time:    {avg_capture:.2f}ms avg")

    if threshold_times:
        avg_thresh = np.mean(threshold_times) * 1000
        max_fps_thresh = 1000 / (avg_capture + avg_thresh)
        print(f"Threshold:       {avg_thresh:.2f}ms avg  (max ~{max_fps_thresh:.0f} fps)")

    if opencv_times:
        avg_ocv = np.mean(opencv_times) * 1000
        max_fps_ocv = 1000 / (avg_capture + avg_ocv)
        print(f"OpenCV Blob:     {avg_ocv:.2f}ms avg  (max ~{max_fps_ocv:.0f} fps)")

    print("-" * 70)


def main():
    parser = argparse.ArgumentParser(description='IR blob detection test')
    parser.add_argument('--frames', type=int, default=100, help='Number of frames to capture')
    parser.add_argument('--method', choices=['threshold', 'blob', 'both'], default='both',
                        help='Detection method to use')
    parser.add_argument('--width', type=int, default=640, help='Frame width')
    parser.add_argument('--height', type=int, default=480, help='Frame height')
    parser.add_argument('--exposure', type=int, default=100, help='Exposure time in microseconds')
    parser.add_argument('--gain', type=float, default=1.0, help='Analog gain')

    args = parser.parse_args()

    run_detection_test(
        num_frames=args.frames,
        method=args.method,
        resolution=(args.width, args.height),
        exposure=args.exposure,
        gain=args.gain
    )


if __name__ == "__main__":
    main()
