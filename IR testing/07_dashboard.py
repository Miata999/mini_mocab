#!/usr/bin/env python3
"""
IR Tracking Dashboard - GUI with live video and parameter controls.

Usage: python3 07_dashboard.py
"""

import tkinter as tk
from tkinter import ttk
import cv2
import numpy as np
import socket
import threading
import time
import json
import subprocess
import signal
import sys
from PIL import Image, ImageTk

# Configuration
PI_HOST = "evan@192.168.10.85"
PI_DIR = "~/vision_test/ir_testing"
LAPTOP_IP = "192.168.10.72"
UDP_PORT = 5000
SETTINGS_FILE = "/home/evan/Documents/mini_mocab/IR testing/ir_settings.json"


class ThresholdDetector:
    def __init__(self, threshold=150, min_area=10, max_area=5000):
        self.threshold = threshold
        self.min_area = min_area
        self.max_area = max_area

    def detect(self, gray):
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


class IRDashboard:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("IR Tracking Dashboard")
        self.root.geometry("1000x600")
        self.root.minsize(900, 550)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.running = True
        self.frame = None
        self.frame_count = 0
        self.fps = 0
        self.blobs = []
        self.pi_process = None

        # Default settings
        self.settings = {
            'exposure': 10,
            'gain': 1.4,
            'threshold': 245,
            'min_area': 1,
            'max_area': 500,
        }
        self.load_settings()

        self.detector = ThresholdDetector(
            self.settings['threshold'],
            self.settings['min_area'],
            self.settings['max_area']
        )

        self.build_ui()

        self.receiver_thread = threading.Thread(target=self.receive_frames, daemon=True)
        self.receiver_thread.start()

        self.start_pi_stream()
        self.update_display()

    def build_ui(self):
        # Main horizontal layout
        main = ttk.Frame(self.root, padding=5)
        main.pack(fill=tk.BOTH, expand=True)

        # LEFT: Video
        left = ttk.Frame(main)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(left, width=640, height=480, bg='black')
        self.canvas.pack(padx=5, pady=5)

        self.status_var = tk.StringVar(value="Starting...")
        ttk.Label(left, textvariable=self.status_var, font=('Courier', 10)).pack()

        # RIGHT: Controls in a fixed panel
        right = ttk.Frame(main, width=280)
        right.pack(side=tk.RIGHT, fill=tk.Y, padx=5)
        right.pack_propagate(False)

        # === CAMERA SETTINGS ===
        cam = ttk.LabelFrame(right, text="Camera", padding=5)
        cam.pack(fill=tk.X, pady=2)

        # Exposure
        f1 = ttk.Frame(cam)
        f1.pack(fill=tk.X)
        ttk.Label(f1, text="Exposure:", width=10).pack(side=tk.LEFT)
        self.exposure_var = tk.IntVar(value=self.settings['exposure'])
        ttk.Scale(f1, from_=5, to=500, variable=self.exposure_var, orient=tk.HORIZONTAL).pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.exp_lbl = ttk.Label(f1, text=str(self.settings['exposure']), width=5)
        self.exp_lbl.pack(side=tk.RIGHT)
        self.exposure_var.trace_add('write', lambda *a: self.update_label(self.exp_lbl, self.exposure_var, 'exposure'))

        # Gain
        f2 = ttk.Frame(cam)
        f2.pack(fill=tk.X)
        ttk.Label(f2, text="Gain:", width=10).pack(side=tk.LEFT)
        self.gain_var = tk.DoubleVar(value=self.settings['gain'])
        ttk.Scale(f2, from_=1.0, to=8.0, variable=self.gain_var, orient=tk.HORIZONTAL).pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.gain_lbl = ttk.Label(f2, text=f"{self.settings['gain']:.1f}", width=5)
        self.gain_lbl.pack(side=tk.RIGHT)
        self.gain_var.trace_add('write', lambda *a: self.update_label(self.gain_lbl, self.gain_var, 'gain', fmt='.1f'))

        ttk.Button(cam, text="Apply Camera", command=self.apply_camera_settings).pack(fill=tk.X, pady=3)

        # === DETECTION SETTINGS ===
        det = ttk.LabelFrame(right, text="Detection", padding=5)
        det.pack(fill=tk.X, pady=2)

        # Threshold
        f3 = ttk.Frame(det)
        f3.pack(fill=tk.X)
        ttk.Label(f3, text="Threshold:", width=10).pack(side=tk.LEFT)
        self.threshold_var = tk.IntVar(value=self.settings['threshold'])
        ttk.Scale(f3, from_=50, to=255, variable=self.threshold_var, orient=tk.HORIZONTAL).pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.thresh_lbl = ttk.Label(f3, text=str(self.settings['threshold']), width=5)
        self.thresh_lbl.pack(side=tk.RIGHT)
        self.threshold_var.trace_add('write', lambda *a: self.update_det('threshold', self.threshold_var, self.thresh_lbl))

        # Min Area
        f4 = ttk.Frame(det)
        f4.pack(fill=tk.X)
        ttk.Label(f4, text="Min Area:", width=10).pack(side=tk.LEFT)
        self.min_area_var = tk.IntVar(value=self.settings['min_area'])
        ttk.Scale(f4, from_=1, to=200, variable=self.min_area_var, orient=tk.HORIZONTAL).pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.min_lbl = ttk.Label(f4, text=str(self.settings['min_area']), width=5)
        self.min_lbl.pack(side=tk.RIGHT)
        self.min_area_var.trace_add('write', lambda *a: self.update_det('min_area', self.min_area_var, self.min_lbl))

        # Max Area
        f5 = ttk.Frame(det)
        f5.pack(fill=tk.X)
        ttk.Label(f5, text="Max Area:", width=10).pack(side=tk.LEFT)
        self.max_area_var = tk.IntVar(value=self.settings['max_area'])
        ttk.Scale(f5, from_=50, to=5000, variable=self.max_area_var, orient=tk.HORIZONTAL).pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.max_lbl = ttk.Label(f5, text=str(self.settings['max_area']), width=5)
        self.max_lbl.pack(side=tk.RIGHT)
        self.max_area_var.trace_add('write', lambda *a: self.update_det('max_area', self.max_area_var, self.max_lbl))

        # === RESULTS ===
        res = ttk.LabelFrame(right, text="Results", padding=5)
        res.pack(fill=tk.X, pady=2)

        self.blob_var = tk.StringVar(value="Blobs: 0 / 12")
        ttk.Label(res, textvariable=self.blob_var, font=('Courier', 16, 'bold')).pack()

        # === BUTTONS (always visible at bottom) ===
        btn = ttk.Frame(right)
        btn.pack(side=tk.BOTTOM, fill=tk.X, pady=5)

        ttk.Button(btn, text="SAVE SETTINGS", command=self.save_settings).pack(fill=tk.X, pady=2)
        ttk.Button(btn, text="QUIT", command=self.on_close).pack(fill=tk.X, pady=2)

    def update_label(self, lbl, var, key, fmt=None):
        val = var.get()
        if fmt:
            lbl.config(text=f"{val:{fmt}}")
            self.settings[key] = round(val, 1)
        else:
            lbl.config(text=str(int(val)))
            self.settings[key] = int(val)

    def update_det(self, key, var, lbl):
        val = int(var.get())
        lbl.config(text=str(val))
        self.settings[key] = val
        setattr(self.detector, key, val)

    def apply_camera_settings(self):
        self.status_var.set("Restarting camera...")
        self.stop_pi_stream()
        time.sleep(0.5)
        self.start_pi_stream()

    def start_pi_stream(self):
        exp = self.settings['exposure']
        gain = self.settings['gain']
        cmd = f'ssh {PI_HOST} "cd {PI_DIR} && python3 -u 08_simple_stream.py --host {LAPTOP_IP} --exposure {exp} --gain {gain}"'
        self.pi_process = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN))
        def read_out():
            if self.pi_process and self.pi_process.stdout:
                for line in self.pi_process.stdout:
                    if not self.running: break
                    print(f"[Pi] {line.decode().strip()}")
        threading.Thread(target=read_out, daemon=True).start()

    def stop_pi_stream(self):
        if self.pi_process:
            self.pi_process.terminate()
            try: self.pi_process.wait(timeout=2)
            except: self.pi_process.kill()
            self.pi_process = None
        subprocess.run(f'ssh {PI_HOST} "pkill -f simple_stream"', shell=True, capture_output=True)

    def receive_frames(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(('0.0.0.0', UDP_PORT))
        sock.settimeout(1.0)
        fps_time, fps_count = time.time(), 0

        while self.running:
            try:
                data, _ = sock.recvfrom(65535)
                frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                if frame is not None:
                    self.frame = frame
                    self.frame_count += 1
                    fps_count += 1
                    now = time.time()
                    if now - fps_time >= 1.0:
                        self.fps = fps_count / (now - fps_time)
                        fps_time, fps_count = now, 0
            except socket.timeout:
                continue
        sock.close()

    def update_display(self):
        if not self.running: return

        if self.frame is not None:
            frame = self.frame.copy()
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            self.blobs = self.detector.detect(gray)

            for i, (x, y, area) in enumerate(self.blobs):
                cv2.circle(frame, (int(x), int(y)), 12, (0, 255, 0), 2)
                cv2.putText(frame, str(i+1), (int(x)+10, int(y)-5), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)

            frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            img_tk = ImageTk.PhotoImage(image=Image.fromarray(frame_rgb))
            self.canvas.create_image(0, 0, anchor=tk.NW, image=img_tk)
            self.canvas.image = img_tk

            self.status_var.set(f"FPS: {self.fps:.1f} | Frames: {self.frame_count}")
            count = len(self.blobs)
            self.blob_var.set(f"Blobs: {count} / 12" + (" ✓" if count == 12 else ""))
        else:
            self.status_var.set("Waiting for stream...")

        self.root.after(30, self.update_display)

    def save_settings(self):
        with open(SETTINGS_FILE, 'w') as f:
            json.dump(self.settings, f, indent=2)
        self.status_var.set("Settings SAVED!")
        print(f"Saved: {self.settings}")

    def load_settings(self):
        try:
            with open(SETTINGS_FILE, 'r') as f:
                self.settings.update(json.load(f))
            print(f"Loaded: {self.settings}")
        except: pass

    def on_close(self):
        self.running = False
        self.stop_pi_stream()
        self.root.quit()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    IRDashboard().run()
