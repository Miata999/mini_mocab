#!/usr/bin/env python3
"""
Single frame capture to verify IR ring visibility.
Run this FIRST to confirm camera sees the IR LEDs.

Usage: python3 01_capture_single_frame.py
Output: ir_test_TIMESTAMP.png saved to current directory
"""

from picamera2 import Picamera2
import numpy as np
import cv2
import time
from datetime import datetime

def capture_ir_test():
    print("Initializing camera...")
    picam2 = Picamera2()

    # Print available sensor modes for reference
    print("\nAvailable sensor modes:")
    for i, mode in enumerate(picam2.sensor_modes):
        print(f"  [{i}] {mode}")

    # Configure for IR capture - start with conservative settings
    config = picam2.create_still_configuration(
        main={"size": (1280, 800), "format": "YUV420"},
        controls={
            "AeEnable": False,        # Disable auto-exposure
            "ExposureTime": 100,      # 0.1ms exposure (IR ring is VERY bright)
            "AnalogueGain": 1.0,      # minimum gain
        }
    )

    picam2.configure(config)
    print("\nCamera configured:")
    print(f"  Resolution: 1280x800")
    print(f"  Exposure: 0.1ms")
    print(f"  Gain: 1.0x")

    print("\nStarting camera (waiting 2s for sensor to settle)...")
    picam2.start()
    time.sleep(2)

    # Capture frame
    print("Capturing frame...")
    frame = picam2.capture_array()

    # Extract Y channel (grayscale) from YUV420
    # YUV420 format: Y plane is first (full resolution)
    height = 800
    gray = frame[:height, :]

    # Generate filename with timestamp
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"ir_test_{timestamp}.png"

    # Save image
    cv2.imwrite(filename, gray)
    print(f"\nSaved: {filename}")

    # Basic image stats
    print(f"\nImage statistics:")
    print(f"  Shape: {gray.shape}")
    print(f"  Min pixel value: {gray.min()}")
    print(f"  Max pixel value: {gray.max()}")
    print(f"  Mean pixel value: {gray.mean():.1f}")

    # Check for potential bright spots (IR LEDs)
    threshold = 200
    bright_pixels = np.sum(gray > threshold)
    total_pixels = gray.size
    print(f"\n  Bright pixels (>{threshold}): {bright_pixels} ({100*bright_pixels/total_pixels:.2f}%)")

    if bright_pixels > 100:
        print("\n  [OK] Detected bright spots - IR ring likely visible!")
        # Find brightest region
        max_loc = np.unravel_index(np.argmax(gray), gray.shape)
        print(f"  Brightest pixel at: ({max_loc[1]}, {max_loc[0]}) = {gray.max()}")
    else:
        print("\n  [WARNING] Few bright pixels detected.")
        print("  Try: increasing exposure time or gain, or check IR ring is on")

    picam2.stop()
    print("\nCamera stopped. Transfer image to laptop to view:")
    print(f"  scp evan@192.168.10.85:~/vision_test/{filename} .")

    return filename

if __name__ == "__main__":
    capture_ir_test()
