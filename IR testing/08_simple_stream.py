#!/usr/bin/env python3
"""
Simple MJPEG streamer for Pi - sends raw frames to laptop.
Detection is done on the laptop side for real-time parameter tuning.

Usage: python3 08_simple_stream.py --host <laptop-ip> [--exposure 50] [--gain 1.0]
"""

from picamera2 import Picamera2
import cv2
import socket
import time
import argparse
import sys


def stream_frames(host, port=5000, resolution=(640, 480), exposure=50, gain=1.0):
    """Stream JPEG frames to laptop."""

    print(f"Starting stream to {host}:{port}")
    print(f"Resolution: {resolution}")
    print(f"Exposure: {exposure}μs, Gain: {gain}x")
    sys.stdout.flush()

    # Initialize camera
    picam2 = Picamera2()
    config = picam2.create_video_configuration(
        main={"size": resolution, "format": "RGB888"},
        controls={
            "AeEnable": False,
            "ExposureTime": exposure,
            "AnalogueGain": gain,
            "FrameRate": 60
        },
        buffer_count=4
    )
    picam2.configure(config)

    # UDP socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    addr = (host, port)

    picam2.start()
    time.sleep(0.5)

    # Skip first 30 frames to avoid libcamera startup text overlay
    print("Skipping initial frames...")
    sys.stdout.flush()
    for _ in range(30):
        picam2.capture_array()

    print("Streaming...")
    sys.stdout.flush()

    frame_count = 0
    start_time = time.perf_counter()
    fps_time = start_time
    fps_count = 0

    try:
        while True:
            # Capture
            frame = picam2.capture_array()

            # Convert RGB to BGR for OpenCV
            frame_bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)

            # Encode as JPEG
            _, jpeg = cv2.imencode('.jpg', frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, 60])
            jpeg_bytes = jpeg.tobytes()

            # Send if small enough for single UDP packet
            if len(jpeg_bytes) < 65000:
                sock.sendto(jpeg_bytes, addr)

            frame_count += 1
            fps_count += 1

            # Print FPS every 2 seconds
            now = time.perf_counter()
            if now - fps_time >= 2.0:
                fps = fps_count / (now - fps_time)
                print(f"FPS: {fps:.1f} | Frames: {frame_count}")
                sys.stdout.flush()
                fps_time = now
                fps_count = 0

    except KeyboardInterrupt:
        print("\nStopping...")

    finally:
        picam2.stop()
        sock.close()
        total = time.perf_counter() - start_time
        print(f"Sent {frame_count} frames in {total:.1f}s")


def main():
    parser = argparse.ArgumentParser(description='Simple MJPEG streamer')
    parser.add_argument('--host', required=True, help='Laptop IP')
    parser.add_argument('--port', type=int, default=5000, help='UDP port')
    parser.add_argument('--exposure', type=int, default=50, help='Exposure (μs)')
    parser.add_argument('--gain', type=float, default=1.0, help='Gain')
    parser.add_argument('--width', type=int, default=640, help='Width')
    parser.add_argument('--height', type=int, default=480, help='Height')

    args = parser.parse_args()

    stream_frames(
        host=args.host,
        port=args.port,
        resolution=(args.width, args.height),
        exposure=args.exposure,
        gain=args.gain
    )


if __name__ == "__main__":
    main()
