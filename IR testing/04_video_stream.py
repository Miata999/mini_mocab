#!/usr/bin/env python3
"""
Video streaming from Pi to laptop via UDP.
Sends H.264 encoded video for visual feedback.

Usage on Pi:   python3 04_video_stream.py --host <laptop-ip>
Usage on laptop: See receiver command printed at startup

Controls (on Pi terminal):
  q - quit
  +/- - adjust exposure
  [/] - adjust gain
  t - cycle threshold overlay
"""

from picamera2 import Picamera2
from picamera2.encoders import H264Encoder
from picamera2.outputs import FileOutput
import socket
import time
import argparse
import threading
import sys
import select

class UDPOutput(FileOutput):
    """Custom output that sends H.264 to UDP socket."""

    def __init__(self, host, port):
        super().__init__()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addr = (host, port)
        self.frame_count = 0

    def outputframe(self, frame, keyframe=True, timestamp=None):
        try:
            # Split large frames into smaller UDP packets
            max_packet = 65000  # Leave room for headers
            for i in range(0, len(frame), max_packet):
                self.sock.sendto(frame[i:i+max_packet], self.addr)
            self.frame_count += 1
        except Exception as e:
            print(f"UDP send error: {e}")

    def close(self):
        self.sock.close()


def stream_video(host, port=5000, resolution=(640, 480), fps=30,
                 exposure=100, gain=1.0):
    """Stream video to laptop via UDP."""

    print("=" * 60)
    print("IR Camera Video Stream")
    print("=" * 60)
    print(f"Streaming to: {host}:{port}")
    print(f"Resolution: {resolution[0]}x{resolution[1]} @ {fps}fps")
    print(f"Exposure: {exposure/1000:.1f}ms, Gain: {gain:.1f}x")
    print()
    print("To receive on laptop, run:")
    print(f"  gst-launch-1.0 udpsrc port={port} ! h264parse ! avdec_h264 ! videoconvert ! autovideosink")
    print()
    print("Or with FFplay:")
    print(f"  ffplay -fflags nobuffer -flags low_delay -probesize 32 -analyzeduration 0 udp://0.0.0.0:{port}")
    print()
    print("Controls: q=quit, +/-=exposure, [/]=gain")
    print("=" * 60)

    picam2 = Picamera2()

    config = picam2.create_video_configuration(
        main={"size": resolution, "format": "YUV420"},
        controls={
            "AeEnable": False,
            "ExposureTime": exposure,
            "AnalogueGain": gain,
            "FrameRate": fps
        }
    )
    picam2.configure(config)

    # Set up encoder and UDP output
    encoder = H264Encoder(bitrate=2000000)  # 2 Mbps
    output = UDPOutput(host, port)

    picam2.start()
    picam2.start_encoder(encoder, output)

    print("\nStreaming... Press 'q' then Enter to quit.")

    current_exposure = exposure
    current_gain = gain

    try:
        while True:
            # Check for keyboard input (non-blocking)
            if select.select([sys.stdin], [], [], 0.1)[0]:
                key = sys.stdin.read(1)

                if key == 'q':
                    break
                elif key == '+':
                    current_exposure = min(current_exposure + 5000, 200000)
                    picam2.set_controls({"ExposureTime": current_exposure})
                    print(f"Exposure: {current_exposure/1000:.1f}ms")
                elif key == '-':
                    current_exposure = max(current_exposure - 5000, 1000)
                    picam2.set_controls({"ExposureTime": current_exposure})
                    print(f"Exposure: {current_exposure/1000:.1f}ms")
                elif key == ']':
                    current_gain = min(current_gain + 1.0, 16.0)
                    picam2.set_controls({"AnalogueGain": current_gain})
                    print(f"Gain: {current_gain:.1f}x")
                elif key == '[':
                    current_gain = max(current_gain - 1.0, 1.0)
                    picam2.set_controls({"AnalogueGain": current_gain})
                    print(f"Gain: {current_gain:.1f}x")

            # Print stats periodically
            if output.frame_count % 100 == 0 and output.frame_count > 0:
                print(f"Frames sent: {output.frame_count}")

    except KeyboardInterrupt:
        print("\nInterrupted")

    finally:
        picam2.stop_encoder()
        picam2.stop()
        output.close()
        print(f"\nStream ended. Total frames: {output.frame_count}")


def main():
    parser = argparse.ArgumentParser(description='Stream IR video to laptop')
    parser.add_argument('--host', required=True, help='Laptop IP address')
    parser.add_argument('--port', type=int, default=5000, help='UDP port')
    parser.add_argument('--width', type=int, default=640, help='Frame width')
    parser.add_argument('--height', type=int, default=480, help='Frame height')
    parser.add_argument('--fps', type=int, default=30, help='Frame rate')
    parser.add_argument('--exposure', type=int, default=100, help='Exposure (microseconds)')
    parser.add_argument('--gain', type=float, default=1.0, help='Analog gain')

    args = parser.parse_args()

    stream_video(
        host=args.host,
        port=args.port,
        resolution=(args.width, args.height),
        fps=args.fps,
        exposure=args.exposure,
        gain=args.gain
    )


if __name__ == "__main__":
    main()
