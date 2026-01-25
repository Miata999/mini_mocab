#!/usr/bin/env python3
"""
Exposure tuning script - captures images at various exposure/gain settings.
Helps find optimal parameters for IR tracking.

Usage: python3 02_exposure_tuner.py
Output: Multiple images saved with exposure/gain in filename
"""

from picamera2 import Picamera2
import numpy as np
import cv2
import time

def test_exposure_settings():
    print("Initializing camera...")
    picam2 = Picamera2()

    # Use video config for faster setting changes
    config = picam2.create_video_configuration(
        main={"size": (640, 480), "format": "YUV420"},
        controls={
            "AeEnable": False,
        }
    )
    picam2.configure(config)
    picam2.start()
    time.sleep(1)

    # Test matrix: exposure times (microseconds) x gains
    # IR ring is VERY bright - use much shorter exposures
    exposure_times = [50, 100, 200, 500, 1000]  # 0.05ms to 1ms
    gains = [1.0, 2.0, 4.0]

    print("\nExposure tuning sweep")
    print("=" * 60)
    print(f"{'Exposure':>10} {'Gain':>6} {'Min':>5} {'Max':>5} {'Mean':>7} {'Bright':>8}")
    print("-" * 60)

    results = []

    for exp in exposure_times:
        for gain in gains:
            # Set new parameters
            picam2.set_controls({
                "ExposureTime": exp,
                "AnalogueGain": gain
            })

            # Wait for settings to apply
            time.sleep(0.3)

            # Capture frame
            frame = picam2.capture_array()
            gray = frame[:480, :]  # Y channel

            # Calculate stats
            min_val = gray.min()
            max_val = gray.max()
            mean_val = gray.mean()
            bright_count = np.sum(gray > 200)

            # Save image
            filename = f"exp_{exp}_gain_{gain:.1f}.png"
            cv2.imwrite(filename, gray)

            # Determine quality
            # Good: max value near 255 but mean not too high (IR spots stand out)
            saturated = np.sum(gray == 255) > 1000
            quality = "SATURATED" if saturated else ("GOOD" if max_val > 200 and mean_val < 100 else "")

            print(f"{exp/1000:>8.1f}ms {gain:>5.1f}x {min_val:>5} {max_val:>5} {mean_val:>7.1f} {bright_count:>8} {quality}")

            results.append({
                'exposure': exp,
                'gain': gain,
                'min': min_val,
                'max': max_val,
                'mean': mean_val,
                'bright': bright_count,
                'filename': filename
            })

    picam2.stop()

    # Find best settings (high max, low mean = good contrast)
    print("\n" + "=" * 60)
    print("Analysis complete.")
    print(f"Saved {len(results)} test images.")

    # Filter for good candidates
    good_results = [r for r in results if r['max'] > 200 and r['mean'] < 100]
    if good_results:
        # Sort by contrast (max - mean)
        best = max(good_results, key=lambda r: r['max'] - r['mean'])
        print(f"\nRecommended settings:")
        print(f"  Exposure: {best['exposure']/1000:.1f}ms")
        print(f"  Gain: {best['gain']:.1f}x")
        print(f"  Best image: {best['filename']}")
    else:
        print("\nNo ideal settings found. Review images manually.")
        print("If all images are dark: increase exposure/gain or check IR ring")
        print("If all images are bright: decrease exposure/gain or room is too bright")

    print("\nTransfer images to laptop:")
    print("  scp evan@192.168.10.85:~/vision_test/exp_*.png .")

if __name__ == "__main__":
    test_exposure_settings()
