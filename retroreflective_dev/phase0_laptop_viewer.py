#!/usr/bin/env python3
"""
Phase 0: Laptop Video Viewer with Parameter Controls

Receives video stream from Pi, displays with blob detection overlay.
Sliders for real-time parameter adjustment.

Usage: python3 phase0_laptop_viewer.py

Controls:
    Sliders - Adjust threshold, exposure, gain, blob filters
    S - Save current frame and config
    Q - Quit
"""

import socket
import struct
import cv2
import numpy as np
import time
import json
import threading
from datetime import datetime

# Network config
PI_IP = "192.168.10.85"
VIDEO_PORT = 5000
CONTROL_PORT = 5001

# Detection defaults
DEFAULT_THRESHOLD = 180
DEFAULT_MIN_AREA = 20
DEFAULT_MAX_AREA = 800
DEFAULT_EXPOSURE = 5      # x100 microseconds (slider value)
DEFAULT_GAIN = 20         # x0.1 (slider value)


class Phase0Viewer:
    def __init__(self):
        self.video_sock = None
        self.ctrl_sock = None
        self.running = False
        self.current_frame = None
        self.frame_lock = threading.Lock()

        # Parameters (will be linked to sliders)
        self.threshold = DEFAULT_THRESHOLD
        self.min_area = DEFAULT_MIN_AREA
        self.max_area = DEFAULT_MAX_AREA
        self.exposure = DEFAULT_EXPOSURE    # Slider: 1-100 (x100us = 100us-10000us)
        self.gain = DEFAULT_GAIN            # Slider: 1-100 (x0.1 = 0.1-10.0)

        # Tracking
        self.last_exposure_sent = 0
        self.last_gain_sent = 0

    def connect(self):
        """Connect to Pi video and control ports with retry"""
        max_retries = 10

        for attempt in range(max_retries):
            print(f"Connecting to {PI_IP}... (attempt {attempt + 1}/{max_retries})")

            try:
                # Video connection
                self.video_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.video_sock.settimeout(5.0)
                self.video_sock.connect((PI_IP, VIDEO_PORT))
                self.video_sock.settimeout(2.0)
                print("Video connected!")

                # Control connection
                try:
                    self.ctrl_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    self.ctrl_sock.settimeout(2.0)
                    self.ctrl_sock.connect((PI_IP, CONTROL_PORT))
                    print("Control connected!")
                except Exception as e:
                    print(f"Control connection failed (exposure/gain changes disabled): {e}")
                    self.ctrl_sock = None

                return  # Success!

            except (ConnectionRefusedError, socket.timeout) as e:
                print(f"  Waiting for Pi streamer to start...")
                if self.video_sock:
                    self.video_sock.close()
                time.sleep(2)

        raise ConnectionError(f"Could not connect to Pi after {max_retries} attempts")

    def send_exposure(self, val):
        """Send exposure update to Pi"""
        self.exposure = val
        exposure_us = val * 100  # Convert slider to microseconds
        if self.ctrl_sock and exposure_us != self.last_exposure_sent:
            try:
                self.ctrl_sock.send(f"EXP:{exposure_us}\n".encode())
                self.ctrl_sock.recv(64)  # Wait for OK
                self.last_exposure_sent = exposure_us
            except:
                pass

    def send_gain(self, val):
        """Send gain update to Pi"""
        self.gain = val
        gain_val = val / 10.0  # Convert slider to actual gain
        if self.ctrl_sock and gain_val != self.last_gain_sent:
            try:
                self.ctrl_sock.send(f"GAIN:{gain_val}\n".encode())
                self.ctrl_sock.recv(64)  # Wait for OK
                self.last_gain_sent = gain_val
            except:
                pass

    def on_threshold(self, val):
        self.threshold = val

    def on_min_area(self, val):
        self.min_area = max(1, val)

    def on_max_area(self, val):
        self.max_area = val

    def on_exposure(self, val):
        self.send_exposure(max(1, val))

    def on_gain(self, val):
        self.send_gain(max(1, val))

    def recv_frame(self):
        """Receive one frame from Pi"""
        # Read 4-byte length header
        header = b''
        while len(header) < 4:
            chunk = self.video_sock.recv(4 - len(header))
            if not chunk:
                return None
            header += chunk

        length = struct.unpack('!I', header)[0]

        # Read frame data
        data = b''
        while len(data) < length:
            chunk = self.video_sock.recv(min(65536, length - len(data)))
            if not chunk:
                return None
            data += chunk

        # Decode JPEG
        arr = np.frombuffer(data, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
        return frame

    def detect_blobs(self, frame):
        """Detect bright blobs (retroreflective markers)"""
        _, binary = cv2.threshold(frame, self.threshold, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        blobs = []
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if self.min_area < area < self.max_area:
                M = cv2.moments(cnt)
                if M['m00'] > 0:
                    cx = int(M['m10'] / M['m00'])
                    cy = int(M['m01'] / M['m00'])

                    # Get max intensity in blob region
                    mask = np.zeros(frame.shape, np.uint8)
                    cv2.drawContours(mask, [cnt], -1, 255, -1)
                    max_val = cv2.minMaxLoc(frame, mask=mask)[1]

                    blobs.append({
                        'center': (cx, cy),
                        'area': area,
                        'intensity': max_val,
                        'contour': cnt
                    })

        return blobs, binary

    def draw_overlay(self, frame, blobs):
        """Draw diagnostic overlay on frame"""
        display = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        h, w = frame.shape

        # Draw blobs with color coding
        for i, blob in enumerate(blobs):
            cx, cy = blob['center']
            intensity = blob['intensity']

            # Green if intensity >= 200, orange if lower
            color = (0, 255, 0) if intensity >= 200 else (0, 165, 255)

            # Draw circle and label
            radius = int(np.sqrt(blob['area'] / np.pi))
            cv2.circle(display, (cx, cy), radius, color, 2)
            cv2.circle(display, (cx, cy), 3, color, -1)

            label = f"#{i}: {int(intensity)}"
            cv2.putText(display, label, (cx + 10, cy - 5),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

        # Calculate background average
        bg_mask = frame < self.threshold
        bg_avg = frame[bg_mask].mean() if bg_mask.any() else 0

        # Status checks
        blob_ok = len(blobs) == 4
        intensity_ok = all(b['intensity'] >= 200 for b in blobs) if blobs else False
        bg_ok = bg_avg < 50

        # Draw stats panel (top-left)
        panel_h = 110
        cv2.rectangle(display, (5, 5), (250, panel_h), (0, 0, 0), -1)

        stats = [
            (f"Blobs: {len(blobs)}/4", blob_ok),
            (f"Intensity: {max([b['intensity'] for b in blobs], default=0):.0f}/200", intensity_ok),
            (f"Background: {bg_avg:.1f}/50", bg_ok),
            (f"Threshold: {self.threshold}", True),
        ]

        y = 25
        for text, ok in stats:
            color = (0, 255, 0) if ok else (0, 0, 255)
            cv2.putText(display, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)
            y += 22

        # Pass/Fail banner (top-right)
        all_pass = blob_ok and intensity_ok and bg_ok
        status = "PASS" if all_pass else "ADJUST"
        status_color = (0, 255, 0) if all_pass else (0, 0, 255)

        cv2.rectangle(display, (w - 100, 5), (w - 5, 35), (0, 0, 0), -1)
        cv2.putText(display, status, (w - 90, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, status_color, 2)

        # Camera settings (bottom-left)
        exp_text = f"Exp: {self.exposure * 100}us  Gain: {self.gain / 10:.1f}"
        cv2.rectangle(display, (5, h - 30), (220, h - 5), (0, 0, 0), -1)
        cv2.putText(display, exp_text, (10, h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 0), 1)

        return display

    def save_snapshot(self, frame, blobs):
        """Save frame and configuration"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # Save frame
        frame_path = f"phase0_snapshot_{timestamp}.png"
        cv2.imwrite(frame_path, frame)

        # Calculate stats
        bg_mask = frame < self.threshold
        bg_avg = frame[bg_mask].mean() if bg_mask.any() else 0

        # Save config
        config = {
            'timestamp': timestamp,
            'threshold': self.threshold,
            'min_blob_area': self.min_area,
            'max_blob_area': self.max_area,
            'exposure_us': self.exposure * 100,
            'gain': self.gain / 10.0,
            'blobs_detected': len(blobs),
            'blob_intensities': [b['intensity'] for b in blobs],
            'background_avg': float(bg_avg),
            'pass_criteria': {
                'blobs_4': len(blobs) == 4,
                'intensity_200': all(b['intensity'] >= 200 for b in blobs) if blobs else False,
                'background_50': bg_avg < 50
            }
        }

        config_path = f"phase0_config_{timestamp}.json"
        with open(config_path, 'w') as f:
            json.dump(config, f, indent=2)

        print(f"\nSaved: {frame_path}")
        print(f"Saved: {config_path}")
        print(f"  Blobs: {len(blobs)}, Background: {bg_avg:.1f}")

        return config

    def run(self):
        """Main viewer loop"""
        print("\n" + "=" * 50)
        print("Phase 0: Hardware Verification Viewer")
        print("=" * 50)
        print("\nGoal: Verify 4 retroreflective markers are visible")
        print("Pass criteria: 4 blobs, intensity>200, background<50")
        print("\nControls:")
        print("  Sliders - Adjust parameters")
        print("  S - Save snapshot + config")
        print("  Q - Quit")
        print("=" * 50 + "\n")

        self.connect()
        self.running = True

        # Create windows
        cv2.namedWindow('Phase 0: Camera View', cv2.WINDOW_NORMAL)
        cv2.namedWindow('Binary (Thresholded)', cv2.WINDOW_NORMAL)
        cv2.namedWindow('Controls', cv2.WINDOW_NORMAL)

        # Create sliders with descriptive names
        cv2.createTrackbar('Threshold (brightness)', 'Controls', self.threshold, 255, self.on_threshold)
        cv2.createTrackbar('Min Blob Area (px)', 'Controls', self.min_area, 200, self.on_min_area)
        cv2.createTrackbar('Max Blob Area (px)', 'Controls', self.max_area, 2000, self.on_max_area)
        cv2.createTrackbar('Exposure (x100us)', 'Controls', self.exposure, 100, self.on_exposure)
        cv2.createTrackbar('Gain (x0.1)', 'Controls', self.gain, 100, self.on_gain)

        # Create controls info panel
        ctrl_panel = np.zeros((300, 400, 3), dtype=np.uint8)

        frame_count = 0
        last_config = None

        try:
            while self.running:
                # Receive frame
                frame = self.recv_frame()
                if frame is None:
                    print("Connection lost, reconnecting...")
                    time.sleep(1)
                    try:
                        self.connect()
                    except:
                        pass
                    continue

                frame_count += 1

                # Detect blobs
                blobs, binary = self.detect_blobs(frame)

                # Draw overlay
                display = self.draw_overlay(frame, blobs)

                # Update control panel
                ctrl_panel.fill(0)
                lines = [
                    "PHASE 0 CONTROLS",
                    "",
                    f"Threshold: {self.threshold}",
                    f"Min Area: {self.min_area} px",
                    f"Max Area: {self.max_area} px",
                    f"Exposure: {self.exposure * 100} us ({self.exposure * 0.1:.1f} ms)",
                    f"Gain: {self.gain / 10:.1f}",
                    "",
                    "------- STATUS -------",
                    f"Blobs detected: {len(blobs)}",
                    f"Intensities: {[int(b['intensity']) for b in blobs]}",
                    "",
                    "------- KEYS -------",
                    "S = Save snapshot",
                    "Q = Quit",
                ]

                y = 25
                for line in lines:
                    color = (255, 255, 255) if not line.startswith("---") else (100, 100, 100)
                    cv2.putText(ctrl_panel, line, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)
                    y += 22

                # Show windows
                cv2.imshow('Phase 0: Camera View', display)
                cv2.imshow('Binary (Thresholded)', binary)
                cv2.imshow('Controls', ctrl_panel)

                # Handle keyboard
                key = cv2.waitKey(1) & 0xFF
                if key == ord('q') or key == ord('Q'):
                    break
                elif key == ord('s') or key == ord('S'):
                    last_config = self.save_snapshot(frame, blobs)

        except KeyboardInterrupt:
            pass
        except Exception as e:
            print(f"Error: {e}")
        finally:
            self.running = False
            if self.video_sock:
                self.video_sock.close()
            if self.ctrl_sock:
                self.ctrl_sock.close()
            cv2.destroyAllWindows()
            print("\nViewer closed")

            if last_config:
                print("\nLast saved config:")
                print(json.dumps(last_config, indent=2))


if __name__ == "__main__":
    viewer = Phase0Viewer()
    viewer.run()
