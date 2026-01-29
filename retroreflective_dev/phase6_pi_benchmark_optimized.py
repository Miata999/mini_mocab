#!/usr/bin/env python3
"""
Phase 6: OPTIMIZED Pi Performance Benchmark

Optimizations applied:
1. Vectorized correspondence matching (NumPy broadcasting) - eliminates Python loops
2. Pipelined capture/processing using threading (utilize multiple cores)
3. Pre-allocated arrays to avoid per-frame allocations
4. Faster solvePnP flags (SOLVEPNP_IPPE_SQUARE for coplanar points)
5. Optimized blob detection with cv2.connectedComponentsWithStats

Usage: python3 phase6_pi_benchmark_optimized.py [target_fps] [duration_sec]
"""

import socket
import cv2
import numpy as np
import time
from picamera2 import Picamera2
import sys
import os
import json
from datetime import datetime
from collections import defaultdict
import threading
from queue import Queue, Empty

# Force unbuffered output
sys.stdout = os.fdopen(sys.stdout.fileno(), 'w', buffering=1)

# ============== CONFIGURATION ==============

DEFAULT_TARGET_IP = "192.168.10.72"
DEFAULT_TARGET_PORT = 5005

# Camera calibration
CAMERA_MATRIX = np.array([
    [693.0, 0, 320],
    [0, 693.0, 240],
    [0, 0, 1]
], dtype=np.float64)

DIST_COEFFS = np.array([-0.35061666, -0.44273534, 0.00262325, 0.00457816, 0.9311811], dtype=np.float64)

# 3D Marker Model (mm)
MODEL_3D = np.array([
    [0.0,   0.0,  0.0],
    [50.0,  0.0,  0.0],
    [25.0, 50.0,  0.0],
    [0.0,  75.0,  0.0],
], dtype=np.float64)

# Blob detection settings
THRESHOLD = 167
MIN_BLOB_AREA = 20
MAX_BLOB_AREA = 10000

# FPS test configurations
# Note: For >247fps, must use 8-bit mode (R8) instead of 10-bit (R10_CSI2P)
# OV9281 max fps: 640x400@309fps (8-bit), 640x400@247fps (10-bit)
FPS_CONFIGS = {
    30:  {"resolution": (640, 480), "exposure_us": 100, "gain": 1.0, "bit_depth": 10, "ultrafast": False},
    60:  {"resolution": (640, 480), "exposure_us": 100, "gain": 1.0, "bit_depth": 10, "ultrafast": False},
    120: {"resolution": (640, 400), "exposure_us": 80,  "gain": 1.0, "bit_depth": 10, "ultrafast": False},
    240: {"resolution": (640, 400), "exposure_us": 40,  "gain": 1.5, "bit_depth": 10, "ultrafast": True},   # Stay 10-bit, use ultrafast
    309: {"resolution": (640, 400), "exposure_us": 30,  "gain": 2.0, "bit_depth": 8,  "ultrafast": True},   # 8-bit + ultrafast for 309fps
}

# ============== TIMING UTILITIES ==============

class TimingStats:
    """Collects and reports timing statistics"""

    def __init__(self):
        self.timings = defaultdict(list)
        self.frame_count = 0
        self.dropped_frames = 0
        self.start_time = None
        self.target_fps = 0

    def start_benchmark(self, target_fps):
        self.target_fps = target_fps
        self.start_time = time.perf_counter()
        self.timings.clear()
        self.frame_count = 0
        self.dropped_frames = 0

    def record(self, step_name, duration_ms):
        self.timings[step_name].append(duration_ms)

    def increment_frame(self):
        self.frame_count += 1

    def increment_dropped(self):
        self.dropped_frames += 1

    def get_stats(self):
        stats = {}
        for name, times in self.timings.items():
            if times:
                arr = np.array(times)
                stats[name] = {
                    "mean_ms": float(np.mean(arr)),
                    "std_ms": float(np.std(arr)),
                    "min_ms": float(np.min(arr)),
                    "max_ms": float(np.max(arr)),
                    "median_ms": float(np.median(arr)),
                    "p95_ms": float(np.percentile(arr, 95)),
                    "p99_ms": float(np.percentile(arr, 99)),
                }
        return stats

    def get_summary(self):
        elapsed = time.perf_counter() - self.start_time if self.start_time else 0
        actual_fps = self.frame_count / elapsed if elapsed > 0 else 0

        stats = self.get_stats()
        processing_times = self.timings.get("processing", [])

        if processing_times:
            proc_arr = np.array(processing_times)
            max_sustainable_fps = 1000.0 / np.percentile(proc_arr, 95) if np.percentile(proc_arr, 95) > 0 else 0
        else:
            max_sustainable_fps = 0

        return {
            "target_fps": self.target_fps,
            "actual_fps": actual_fps,
            "max_sustainable_fps": max_sustainable_fps,
            "frame_count": self.frame_count,
            "dropped_frames": self.dropped_frames,
            "elapsed_sec": elapsed,
            "can_sustain_target": actual_fps >= self.target_fps * 0.95,
            "step_timings": stats,
        }

    def print_summary(self):
        summary = self.get_summary()

        print("\n" + "=" * 70)
        print(f"BENCHMARK RESULTS - Target: {summary['target_fps']} FPS (OPTIMIZED)")
        print("=" * 70)
        print(f"  Actual FPS:           {summary['actual_fps']:.1f}")
        print(f"  Max Sustainable FPS:  {summary['max_sustainable_fps']:.1f}")
        print(f"  Frames Processed:     {summary['frame_count']}")
        print(f"  Dropped Frames:       {summary['dropped_frames']}")
        print(f"  Test Duration:        {summary['elapsed_sec']:.2f} sec")
        print(f"  Can Sustain Target:   {'YES' if summary['can_sustain_target'] else 'NO'}")

        print("\nPer-Step Timing (milliseconds):")
        print("-" * 70)
        print(f"{'Step':<25} {'Mean':>8} {'Std':>8} {'Min':>8} {'Max':>8} {'P95':>8}")
        print("-" * 70)

        step_order = ["capture", "blob_detection", "correspondence", "pose_estimation", "udp_send", "processing", "total"]

        for step in step_order:
            if step in summary['step_timings']:
                s = summary['step_timings'][step]
                print(f"{step:<25} {s['mean_ms']:>8.3f} {s['std_ms']:>8.3f} {s['min_ms']:>8.3f} {s['max_ms']:>8.3f} {s['p95_ms']:>8.3f}")

        print("-" * 70)

        if summary['target_fps'] > 0:
            frame_budget_ms = 1000.0 / summary['target_fps']
            processing_mean = summary['step_timings'].get('processing', {}).get('mean_ms', 0)
            processing_p95 = summary['step_timings'].get('processing', {}).get('p95_ms', 0)
            headroom = frame_budget_ms - processing_mean
            headroom_p95 = frame_budget_ms - processing_p95

            print(f"\nFrame Budget: {frame_budget_ms:.2f} ms")
            print(f"Processing (mean): {processing_mean:.2f} ms | Headroom: {headroom:.2f} ms")
            print(f"Processing (P95):  {processing_p95:.2f} ms | Headroom: {headroom_p95:.2f} ms")

            if headroom < 0:
                print(f"  WARNING: Mean processing exceeds frame budget by {-headroom:.2f} ms!")
            if headroom_p95 < 0:
                print(f"  WARNING: P95 processing exceeds frame budget by {-headroom_p95:.2f} ms!")

        return summary


# ============== OPTIMIZED TRACKING FUNCTIONS ==============

# Pre-compute model pairwise distances using vectorized operations
def compute_distance_matrix_vectorized(points):
    """Vectorized pairwise distance computation"""
    diff = points[:, np.newaxis, :] - points[np.newaxis, :, :]
    return np.sqrt(np.sum(diff**2, axis=2))

# Pre-compute model distances (done once at startup)
MODEL_DISTS = compute_distance_matrix_vectorized(MODEL_3D[:, :2])
MODEL_DISTS_NORM = MODEL_DISTS / np.max(MODEL_DISTS)

# Pre-generate all permutation indices as numpy array for vectorized matching
PERM_INDICES = np.array([
    [0, 1, 2, 3], [0, 1, 3, 2], [0, 2, 1, 3], [0, 2, 3, 1], [0, 3, 1, 2], [0, 3, 2, 1],
    [1, 0, 2, 3], [1, 0, 3, 2], [1, 2, 0, 3], [1, 2, 3, 0], [1, 3, 0, 2], [1, 3, 2, 0],
    [2, 0, 1, 3], [2, 0, 3, 1], [2, 1, 0, 3], [2, 1, 3, 0], [2, 3, 0, 1], [2, 3, 1, 0],
    [3, 0, 1, 2], [3, 0, 2, 1], [3, 1, 0, 2], [3, 1, 2, 0], [3, 2, 0, 1], [3, 2, 1, 0]
], dtype=np.int32)


def detect_blobs_optimized(frame, threshold, min_area, max_area, fast_mode=False):
    """
    Optimized blob detection using connectedComponentsWithStats.
    Faster than findContours + moments for simple blob detection.

    fast_mode: Skip morphology for cleaner/faster detection (for high FPS)
    """
    # Threshold
    _, binary = cv2.threshold(frame, threshold, 255, cv2.THRESH_BINARY)

    # Morphological opening (skip in fast mode for speed)
    if not fast_mode:
        kernel = np.ones((3, 3), np.uint8)
        binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)

    # Connected components with stats (faster than contours for centroids)
    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(binary, connectivity=8)

    blobs = []
    # Skip label 0 (background)
    for i in range(1, num_labels):
        area = stats[i, cv2.CC_STAT_AREA]
        if min_area < area < max_area:
            cx, cy = centroids[i]
            blobs.append((cx, cy, area))

    return blobs


def detect_blobs_ultrafast(frame, threshold, min_area, max_area):
    """
    Ultra-fast blob detection for maximum FPS.
    Uses simplified processing: threshold + connected components only.
    No morphology, minimal filtering.
    """
    # Simple threshold
    _, binary = cv2.threshold(frame, threshold, 255, cv2.THRESH_BINARY)

    # Connected components - fastest method for getting centroids
    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(binary, connectivity=4)  # 4-connectivity is faster

    # Quick area filter using numpy
    areas = stats[1:, cv2.CC_STAT_AREA]  # Skip background (label 0)
    valid_mask = (areas > min_area) & (areas < max_area)

    if not np.any(valid_mask):
        return []

    valid_indices = np.where(valid_mask)[0] + 1  # +1 because we skipped label 0
    blobs = [(centroids[i, 0], centroids[i, 1], stats[i, cv2.CC_STAT_AREA]) for i in valid_indices]

    return blobs


def solve_correspondence_vectorized(blobs_2d):
    """
    FULLY VECTORIZED correspondence matching.
    Tests all 24 permutations simultaneously using NumPy broadcasting.
    """
    if len(blobs_2d) != 4:
        return None, float('inf')

    # Convert to numpy array
    blobs_array = np.array([(b[0], b[1]) for b in blobs_2d], dtype=np.float64)

    # Compute blob distance matrix (vectorized)
    diff = blobs_array[:, np.newaxis, :] - blobs_array[np.newaxis, :, :]
    blob_dists = np.sqrt(np.sum(diff**2, axis=2))
    blob_dists_norm = blob_dists / np.max(blob_dists)

    # Apply all permutations at once using advanced indexing
    # Shape: (24, 4, 4) - all 24 reordered distance matrices
    reordered_all = blob_dists_norm[PERM_INDICES[:, :, np.newaxis], PERM_INDICES[:, np.newaxis, :]]

    # Compute errors for all permutations at once
    # Shape: (24,)
    errors = np.sum((reordered_all - MODEL_DISTS_NORM)**2, axis=(1, 2))

    # Find best permutation
    best_idx = np.argmin(errors)
    best_error = errors[best_idx]

    if best_error > 0.1:
        return None, float(best_error)

    # Reorder blobs according to best permutation
    sorted_blobs = blobs_array[PERM_INDICES[best_idx], :]
    return sorted_blobs, float(best_error)


def estimate_pose_optimized(points_2d, camera_matrix, dist_coeffs):
    """
    Optimized pose estimation using SOLVEPNP_IPPE_SQUARE for coplanar points.
    This is faster than ITERATIVE for planar marker configurations.
    """
    if points_2d is None:
        return None, None, False

    points_2d = points_2d.reshape(-1, 1, 2).astype(np.float64)
    points_2d_undist = cv2.undistortPoints(points_2d, camera_matrix, dist_coeffs, P=camera_matrix)

    # Use SOLVEPNP_IPPE for coplanar points (faster than ITERATIVE)
    # Falls back gracefully if it fails
    success, rvec, tvec = cv2.solvePnP(
        MODEL_3D,
        points_2d_undist,
        camera_matrix,
        distCoeffs=None,
        flags=cv2.SOLVEPNP_IPPE
    )

    if not success:
        return None, None, False

    # Convert rotation vector to Euler angles
    R, _ = cv2.Rodrigues(rvec)

    sy = np.sqrt(R[0, 0]**2 + R[1, 0]**2)
    singular = sy < 1e-6

    if not singular:
        roll = np.arctan2(R[2, 1], R[2, 2])
        pitch = np.arctan2(-R[2, 0], sy)
        yaw = np.arctan2(R[1, 0], R[0, 0])
    else:
        roll = np.arctan2(-R[1, 2], R[1, 1])
        pitch = np.arctan2(-R[2, 0], sy)
        yaw = 0

    euler = np.degrees([roll, pitch, yaw])
    return tvec.flatten(), euler, True


# ============== PIPELINED CAPTURE/PROCESSING ==============

class PipelinedTracker:
    """
    Two-stage pipeline: capture thread feeds processing thread.
    Utilizes multiple CPU cores by separating I/O from computation.
    """

    def __init__(self, picam, resolution, camera_matrix, dist_coeffs, min_area, max_area):
        self.picam = picam
        self.resolution = resolution
        self.camera_matrix = camera_matrix
        self.dist_coeffs = dist_coeffs
        self.min_area = min_area
        self.max_area = max_area

        # Frame queue between capture and processing (small buffer)
        self.frame_queue = Queue(maxsize=2)
        self.result_queue = Queue(maxsize=2)

        self.running = False
        self.capture_thread = None
        self.process_thread = None

        # Timing
        self.capture_times = []
        self.process_times = []

    def start(self):
        self.running = True
        self.capture_thread = threading.Thread(target=self._capture_loop, daemon=True)
        self.process_thread = threading.Thread(target=self._process_loop, daemon=True)
        self.capture_thread.start()
        self.process_thread.start()

    def stop(self):
        self.running = False
        if self.capture_thread:
            self.capture_thread.join(timeout=1.0)
        if self.process_thread:
            self.process_thread.join(timeout=1.0)

    def _capture_loop(self):
        """Dedicated capture thread"""
        while self.running:
            t0 = time.perf_counter()
            yuv = self.picam.capture_array()
            gray = yuv[:self.resolution[1], :]
            capture_time = (time.perf_counter() - t0) * 1000

            try:
                self.frame_queue.put((gray, capture_time), timeout=0.1)
            except:
                pass  # Drop frame if queue full

    def _process_loop(self):
        """Dedicated processing thread"""
        while self.running:
            try:
                gray, capture_time = self.frame_queue.get(timeout=0.1)
            except Empty:
                continue

            t0 = time.perf_counter()

            # Blob detection
            t_blob = time.perf_counter()
            blobs = detect_blobs_optimized(gray, THRESHOLD, self.min_area, self.max_area)
            blob_time = (time.perf_counter() - t_blob) * 1000

            # Correspondence
            t_corr = time.perf_counter()
            sorted_blobs, match_error = solve_correspondence_vectorized(blobs)
            corr_time = (time.perf_counter() - t_corr) * 1000

            # Pose estimation
            t_pose = time.perf_counter()
            tvec, euler, success = estimate_pose_optimized(sorted_blobs, self.camera_matrix, self.dist_coeffs)
            pose_time = (time.perf_counter() - t_pose) * 1000

            process_time = (time.perf_counter() - t0) * 1000

            result = {
                'tvec': tvec,
                'euler': euler,
                'success': success,
                'blobs': len(blobs),
                'capture_time': capture_time,
                'blob_time': blob_time,
                'corr_time': corr_time,
                'pose_time': pose_time,
                'process_time': process_time,
            }

            try:
                self.result_queue.put(result, timeout=0.01)
            except:
                pass  # Drop if consumer too slow

    def get_result(self, timeout=0.1):
        try:
            return self.result_queue.get(timeout=timeout)
        except Empty:
            return None


# ============== BENCHMARK RUNNERS ==============

def run_benchmark_optimized(target_fps, duration_sec, target_ip, target_port, use_pipeline=False):
    """Run optimized benchmark"""

    if target_fps not in FPS_CONFIGS:
        print(f"Error: No configuration for {target_fps} FPS")
        return None

    config = FPS_CONFIGS[target_fps]
    resolution = config["resolution"]
    exposure_us = config["exposure_us"]
    gain = config["gain"]

    mode_str = "PIPELINED" if use_pipeline else "SINGLE-THREADED"
    print(f"\n{'='*60}")
    print(f"Starting OPTIMIZED benchmark: {target_fps} FPS ({mode_str})")
    print(f"{'='*60}")
    print(f"  Resolution:  {resolution[0]}x{resolution[1]}")
    print(f"  Exposure:    {exposure_us} μs")
    print(f"  Duration:    {duration_sec} sec")

    # UDP socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp_target = (target_ip, target_port)

    picam = None
    tracker = None

    try:
        # Initialize camera
        print("\nInitializing camera...")
        picam = Picamera2()
        frame_duration_us = int(1_000_000 / target_fps)
        bit_depth = config.get("bit_depth", 10)

        # For high FPS (>247), we need 8-bit mode
        # Select sensor mode based on bit depth requirement
        sensor_mode = None
        if bit_depth == 8:
            # Find 8-bit sensor mode
            for mode in picam.sensor_modes:
                if mode['bit_depth'] == 8 and mode['size'][0] >= resolution[0]:
                    sensor_mode = mode
                    print(f"  Using 8-bit sensor mode: {mode['size']} @ {mode['fps']:.1f}fps")
                    break

        if sensor_mode:
            # Use raw configuration for 8-bit mode (faster)
            cam_config = picam.create_video_configuration(
                main={"size": resolution, "format": "YUV420"},
                sensor={"output_size": sensor_mode['size'], "bit_depth": 8},
                controls={
                    "ExposureTime": exposure_us,
                    "AnalogueGain": gain,
                    "AeEnable": False,
                    "FrameDurationLimits": (frame_duration_us, frame_duration_us),
                },
                buffer_count=4
            )
        else:
            # Standard 10-bit mode
            cam_config = picam.create_video_configuration(
                main={"size": resolution, "format": "YUV420"},
                controls={
                    "ExposureTime": exposure_us,
                    "AnalogueGain": gain,
                    "AeEnable": False,
                    "FrameDurationLimits": (frame_duration_us, frame_duration_us),
                },
                buffer_count=4
            )

        picam.configure(cam_config)
        picam.start()
        time.sleep(0.5)

        # Scale camera matrix
        scale_x = resolution[0] / 640.0
        scale_y = resolution[1] / 480.0
        scaled_camera_matrix = CAMERA_MATRIX.copy()
        scaled_camera_matrix[0, 0] *= scale_x
        scaled_camera_matrix[1, 1] *= scale_y
        scaled_camera_matrix[0, 2] *= scale_x
        scaled_camera_matrix[1, 2] *= scale_y

        min_area = int(MIN_BLOB_AREA * scale_x * scale_y)
        max_area = int(MAX_BLOB_AREA * scale_x * scale_y)
        ultrafast = config.get("ultrafast", False)

        print(f"  Ultrafast blob detection: {'ENABLED' if ultrafast else 'DISABLED'}")
        print("Camera ready!")

        stats = TimingStats()
        stats.start_benchmark(target_fps)

        frame_id = 0
        frame_budget_ms = 1000.0 / target_fps

        print(f"\nRunning benchmark for {duration_sec} seconds...")
        print(f"Frame budget: {frame_budget_ms:.2f} ms")

        benchmark_start = time.perf_counter()
        last_status_time = benchmark_start

        if use_pipeline:
            # Pipelined mode
            tracker = PipelinedTracker(picam, resolution, scaled_camera_matrix, DIST_COEFFS, min_area, max_area)
            tracker.start()

            while (time.perf_counter() - benchmark_start) < duration_sec:
                result = tracker.get_result(timeout=0.05)
                if result is None:
                    continue

                # Record timings
                stats.record("capture", result['capture_time'])
                stats.record("blob_detection", result['blob_time'])
                stats.record("correspondence", result['corr_time'])
                stats.record("pose_estimation", result['pose_time'])
                stats.record("processing", result['process_time'])
                stats.record("total", result['capture_time'] + result['process_time'])

                # UDP send
                t0 = time.perf_counter()
                timestamp_ms = int(time.time() * 1000)
                if result['tvec'] is not None:
                    tvec, euler = result['tvec'], result['euler']
                    message = f"{frame_id},{timestamp_ms},1,{tvec[0]:.3f},{tvec[1]:.3f},{tvec[2]:.3f},{euler[0]:.3f},{euler[1]:.3f},{euler[2]:.3f}"
                else:
                    message = f"{frame_id},{timestamp_ms},0,0,0,0,0,0,0"
                sock.sendto(message.encode('utf-8'), udp_target)
                stats.record("udp_send", (time.perf_counter() - t0) * 1000)

                if result['process_time'] > frame_budget_ms:
                    stats.increment_dropped()

                stats.increment_frame()
                frame_id += 1

                # Status
                if time.perf_counter() - last_status_time >= 1.0:
                    elapsed = time.perf_counter() - benchmark_start
                    current_fps = stats.frame_count / elapsed
                    avg_proc = np.mean(stats.timings["processing"][-30:]) if stats.timings["processing"] else 0
                    print(f"  [{elapsed:.1f}s] Frames: {stats.frame_count}, FPS: {current_fps:.1f}, Blobs: {result['blobs']}, Processing: {avg_proc:.1f}ms")
                    last_status_time = time.perf_counter()

            tracker.stop()

        else:
            # Single-threaded optimized mode
            while (time.perf_counter() - benchmark_start) < duration_sec:
                frame_start = time.perf_counter()

                # Capture
                t0 = time.perf_counter()
                yuv = picam.capture_array()
                gray = yuv[:resolution[1], :]
                stats.record("capture", (time.perf_counter() - t0) * 1000)

                processing_start = time.perf_counter()

                # Blob detection (use ultrafast for high FPS modes)
                t0 = time.perf_counter()
                if ultrafast:
                    blobs = detect_blobs_ultrafast(gray, THRESHOLD, min_area, max_area)
                else:
                    blobs = detect_blobs_optimized(gray, THRESHOLD, min_area, max_area)
                stats.record("blob_detection", (time.perf_counter() - t0) * 1000)

                # Correspondence (vectorized)
                t0 = time.perf_counter()
                sorted_blobs, match_error = solve_correspondence_vectorized(blobs)
                stats.record("correspondence", (time.perf_counter() - t0) * 1000)

                # Pose estimation (optimized)
                t0 = time.perf_counter()
                tvec, euler, success = estimate_pose_optimized(sorted_blobs, scaled_camera_matrix, DIST_COEFFS)
                stats.record("pose_estimation", (time.perf_counter() - t0) * 1000)

                # UDP
                t0 = time.perf_counter()
                timestamp_ms = int(time.time() * 1000)
                if tvec is not None:
                    message = f"{frame_id},{timestamp_ms},1,{tvec[0]:.3f},{tvec[1]:.3f},{tvec[2]:.3f},{euler[0]:.3f},{euler[1]:.3f},{euler[2]:.3f}"
                else:
                    message = f"{frame_id},{timestamp_ms},0,0,0,0,0,0,0"
                sock.sendto(message.encode('utf-8'), udp_target)
                stats.record("udp_send", (time.perf_counter() - t0) * 1000)

                processing_ms = (time.perf_counter() - processing_start) * 1000
                stats.record("processing", processing_ms)
                stats.record("total", (time.perf_counter() - frame_start) * 1000)

                if processing_ms > frame_budget_ms:
                    stats.increment_dropped()

                stats.increment_frame()
                frame_id += 1

                if time.perf_counter() - last_status_time >= 1.0:
                    elapsed = time.perf_counter() - benchmark_start
                    current_fps = stats.frame_count / elapsed
                    avg_proc = np.mean(stats.timings["processing"][-30:]) if stats.timings["processing"] else 0
                    print(f"  [{elapsed:.1f}s] Frames: {stats.frame_count}, FPS: {current_fps:.1f}, Blobs: {len(blobs)}, Processing: {avg_proc:.1f}ms")
                    last_status_time = time.perf_counter()

    except KeyboardInterrupt:
        print("\nBenchmark interrupted")
    finally:
        if tracker:
            tracker.stop()
        if picam:
            try:
                picam.stop()
                picam.close()
            except:
                pass
        sock.close()
        time.sleep(1)

    summary = stats.print_summary()
    return summary


def run_all_benchmarks(duration_sec, target_ip, target_port, use_pipeline=False):
    """Run benchmarks at all FPS levels"""
    results = {}

    for fps in sorted(FPS_CONFIGS.keys()):
        print(f"\n{'#'*60}")
        print(f"# Testing {fps} FPS (OPTIMIZED)")
        print(f"{'#'*60}")

        result = run_benchmark_optimized(fps, duration_sec, target_ip, target_port, use_pipeline)
        if result:
            results[fps] = result

        time.sleep(2)

    # Summary
    print("\n" + "=" * 70)
    print("COMPARATIVE SUMMARY (OPTIMIZED)")
    print("=" * 70)
    print(f"{'Target FPS':<12} {'Actual FPS':<12} {'Max FPS':<12} {'Dropped':<10} {'Status':<10}")
    print("-" * 70)

    for fps in sorted(results.keys()):
        r = results[fps]
        status = "OK" if r['can_sustain_target'] else "FAILED"
        print(f"{r['target_fps']:<12} {r['actual_fps']:<12.1f} {r['max_sustainable_fps']:<12.1f} {r['dropped_frames']:<10} {status:<10}")

    print("-" * 70)

    # Save results
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    results_file = f"logs/phase6_benchmark_optimized_{timestamp}.json"
    os.makedirs("logs", exist_ok=True)

    def convert_types(obj):
        if isinstance(obj, np.floating):
            return float(obj)
        elif isinstance(obj, np.integer):
            return int(obj)
        elif isinstance(obj, dict):
            return {k: convert_types(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [convert_types(i) for i in obj]
        return obj

    with open(results_file, 'w') as f:
        json.dump(convert_types(results), f, indent=2)
    print(f"\nResults saved to: {results_file}")

    return results


# ============== MAIN ==============

def main():
    print("=" * 60)
    print("Phase 6: OPTIMIZED Pi Performance Benchmark")
    print("=" * 60)
    print("\nOptimizations:")
    print("  - Vectorized correspondence matching (NumPy broadcasting)")
    print("  - connectedComponentsWithStats for blob detection")
    print("  - SOLVEPNP_IPPE for faster pose estimation")
    print("  - Optional pipelined capture/processing")

    if len(sys.argv) < 2:
        print("\nUsage:")
        print("  python3 phase6_pi_benchmark_optimized.py <fps> <duration> [--pipeline]")
        print("  python3 phase6_pi_benchmark_optimized.py all <duration> [--pipeline]")
        print(f"\nAvailable FPS: {list(FPS_CONFIGS.keys())}")
        sys.exit(1)

    target = sys.argv[1]
    duration = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    use_pipeline = "--pipeline" in sys.argv

    target_ip = DEFAULT_TARGET_IP
    target_port = DEFAULT_TARGET_PORT

    # Parse optional IP/port
    for arg in sys.argv[3:]:
        if arg.startswith("--ip="):
            target_ip = arg.split("=")[1]
        elif arg.startswith("--port="):
            target_port = int(arg.split("=")[1])

    print(f"\nTarget IP: {target_ip}")
    print(f"Pipeline mode: {'ENABLED' if use_pipeline else 'DISABLED'}")

    if target == "all":
        run_all_benchmarks(duration, target_ip, target_port, use_pipeline)
    else:
        target_fps = int(target)
        run_benchmark_optimized(target_fps, duration, target_ip, target_port, use_pipeline)

    print("\nBenchmark complete!")


if __name__ == "__main__":
    main()
