#!/usr/bin/env python3
"""
Phase 6: Pi Performance Benchmark & Profiling

Tests tracking pipeline at various frame rates (60, 120, 240, 309 fps)
and logs detailed timing for each processing step to identify bottlenecks.

Measured steps:
  1. Frame capture
  2. Blob detection (threshold + morphology + contours + centroids)
  3. Correspondence matching (distance matrix + permutation search)
  4. Pose estimation (solvePnP + Rodrigues)
  5. UDP transmission

Usage: python3 phase6_pi_benchmark.py [target_fps] [duration_sec]
       python3 phase6_pi_benchmark.py 120 10   # Test at 120fps for 10 seconds
       python3 phase6_pi_benchmark.py all 10   # Test all fps settings for 10 seconds each
"""

import socket
import cv2
import numpy as np
import time
from picamera2 import Picamera2
from itertools import permutations
import sys
import os
import json
from datetime import datetime
from collections import defaultdict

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
# Format: (target_fps, resolution, exposure_us)
# Note: OV9281 sensor capabilities vary by resolution
FPS_CONFIGS = {
    30:  {"resolution": (640, 480), "exposure_us": 100, "gain": 1.0},
    60:  {"resolution": (640, 480), "exposure_us": 100, "gain": 1.0},
    120: {"resolution": (640, 400), "exposure_us": 80,  "gain": 1.0},
    240: {"resolution": (320, 240), "exposure_us": 40,  "gain": 1.5},
    309: {"resolution": (320, 200), "exposure_us": 30,  "gain": 2.0},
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
        """Record timing for a processing step (in milliseconds)"""
        self.timings[step_name].append(duration_ms)

    def increment_frame(self):
        self.frame_count += 1

    def increment_dropped(self):
        self.dropped_frames += 1

    def get_stats(self):
        """Calculate statistics for all recorded timings"""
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
        """Get overall benchmark summary"""
        elapsed = time.perf_counter() - self.start_time if self.start_time else 0
        actual_fps = self.frame_count / elapsed if elapsed > 0 else 0

        stats = self.get_stats()

        # Calculate max sustainable FPS based on processing time (not capture wait)
        processing_times = self.timings.get("processing", [])

        if processing_times:
            proc_arr = np.array(processing_times)
            # Use P95 for conservative estimate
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
        """Print formatted summary"""
        summary = self.get_summary()

        print("\n" + "=" * 70)
        print(f"BENCHMARK RESULTS - Target: {summary['target_fps']} FPS")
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

        # Order of steps for display
        step_order = ["capture", "blob_detection", "correspondence", "pose_estimation", "udp_send", "processing", "total"]

        for step in step_order:
            if step in summary['step_timings']:
                s = summary['step_timings'][step]
                print(f"{step:<25} {s['mean_ms']:>8.3f} {s['std_ms']:>8.3f} {s['min_ms']:>8.3f} {s['max_ms']:>8.3f} {s['p95_ms']:>8.3f}")

        print("-" * 70)

        # Budget analysis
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


# ============== TRACKING FUNCTIONS ==============

# Precompute model distance matrix
def compute_distance_matrix(points):
    n = len(points)
    dists = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            dists[i, j] = np.linalg.norm(np.array(points[i][:2]) - np.array(points[j][:2]))
    return dists

MODEL_DISTS = compute_distance_matrix(MODEL_3D[:, :2])
MODEL_DISTS_NORM = MODEL_DISTS / np.max(MODEL_DISTS)

# Pre-generate permutations (avoid regenerating each frame)
PERMUTATIONS = list(permutations(range(4)))


def detect_blobs(frame, threshold, min_area, max_area):
    """Detect bright blobs and return sub-pixel centroids"""
    _, binary = cv2.threshold(frame, threshold, 255, cv2.THRESH_BINARY)

    kernel = np.ones((3,3), np.uint8)
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)

    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    blobs = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if min_area < area < max_area:
            hull = cv2.convexHull(cnt)
            hull_area = cv2.contourArea(hull)
            if hull_area > 0:
                solidity = area / hull_area
                if solidity > 0.7:
                    M = cv2.moments(cnt)
                    if M['m00'] > 0:
                        cx = M['m10'] / M['m00']
                        cy = M['m01'] / M['m00']
                        blobs.append((cx, cy, area))

    return blobs


def solve_correspondence(blobs_2d):
    """Match detected blobs to known 3D model positions"""
    if len(blobs_2d) != 4:
        return None, float('inf')

    blobs_array = np.array([(b[0], b[1]) for b in blobs_2d])

    blob_dists = compute_distance_matrix(blobs_array)
    blob_dists_norm = blob_dists / np.max(blob_dists)

    best_error = float('inf')
    best_perm = None

    for perm in PERMUTATIONS:
        reordered_dists = blob_dists_norm[np.ix_(perm, perm)]
        error = np.sum((reordered_dists - MODEL_DISTS_NORM) ** 2)

        if error < best_error:
            best_error = error
            best_perm = perm

    if best_error > 0.1:
        return None, best_error

    sorted_blobs = blobs_array[list(best_perm), :]
    return sorted_blobs, best_error


def estimate_pose(points_2d, camera_matrix, dist_coeffs):
    """Estimate 6-DOF pose using solvePnP"""
    if points_2d is None:
        return None, None, False

    points_2d = points_2d.reshape(-1, 1, 2).astype(np.float64)
    points_2d_undist = cv2.undistortPoints(points_2d, camera_matrix, dist_coeffs, P=camera_matrix)

    success, rvec, tvec = cv2.solvePnP(
        MODEL_3D,
        points_2d_undist,
        camera_matrix,
        distCoeffs=None,
        flags=cv2.SOLVEPNP_ITERATIVE
    )

    if not success:
        return None, None, False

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


# ============== BENCHMARK RUNNER ==============

def run_benchmark(target_fps, duration_sec, target_ip, target_port):
    """Run benchmark at specified FPS for given duration"""

    if target_fps not in FPS_CONFIGS:
        print(f"Error: No configuration for {target_fps} FPS")
        print(f"Available: {list(FPS_CONFIGS.keys())}")
        return None

    config = FPS_CONFIGS[target_fps]
    resolution = config["resolution"]
    exposure_us = config["exposure_us"]
    gain = config["gain"]

    print(f"\n{'='*60}")
    print(f"Starting benchmark: {target_fps} FPS")
    print(f"{'='*60}")
    print(f"  Resolution:  {resolution[0]}x{resolution[1]}")
    print(f"  Exposure:    {exposure_us} μs")
    print(f"  Gain:        {gain}")
    print(f"  Duration:    {duration_sec} sec")
    print(f"  UDP Target:  {target_ip}:{target_port}")

    # Initialize UDP socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp_target = (target_ip, target_port)

    picam = None
    try:
        # Initialize camera
        print("\nInitializing camera...")
        picam = Picamera2()

        # Calculate frame duration for the sensor
        frame_duration_us = int(1_000_000 / target_fps)

        cam_config = picam.create_video_configuration(
            main={"size": resolution, "format": "YUV420"},
            controls={
                "ExposureTime": exposure_us,
                "AnalogueGain": gain,
                "AeEnable": False,
                "FrameDurationLimits": (frame_duration_us, frame_duration_us),
            },
            buffer_count=4  # More buffers for high FPS
        )
        picam.configure(cam_config)
        picam.start()
        time.sleep(0.5)

        # Adjust camera matrix for resolution scaling
        scale_x = resolution[0] / 640.0
        scale_y = resolution[1] / 480.0
        scaled_camera_matrix = CAMERA_MATRIX.copy()
        scaled_camera_matrix[0, 0] *= scale_x
        scaled_camera_matrix[1, 1] *= scale_y
        scaled_camera_matrix[0, 2] *= scale_x
        scaled_camera_matrix[1, 2] *= scale_y

        # Adjust blob detection for resolution
        min_area = int(MIN_BLOB_AREA * scale_x * scale_y)
        max_area = int(MAX_BLOB_AREA * scale_x * scale_y)

        print("Camera ready!")

        # Initialize timing stats
        stats = TimingStats()
        stats.start_benchmark(target_fps)

        frame_id = 0
        frame_budget_ms = 1000.0 / target_fps
        processing_budget_ms = frame_budget_ms  # Processing must complete within frame period

        print(f"\nRunning benchmark for {duration_sec} seconds...")
        print(f"Frame budget: {frame_budget_ms:.2f} ms")

        benchmark_start = time.perf_counter()
        last_status_time = benchmark_start

        while (time.perf_counter() - benchmark_start) < duration_sec:
            frame_start = time.perf_counter()

            # 1. Capture frame (includes waiting for camera)
            t0 = time.perf_counter()
            yuv = picam.capture_array()
            gray = yuv[:resolution[1], :]
            t1 = time.perf_counter()
            capture_time = (t1 - t0) * 1000
            stats.record("capture", capture_time)

            # Start of actual processing (after frame is received)
            processing_start = time.perf_counter()

            # 2. Blob detection
            t0 = time.perf_counter()
            blobs = detect_blobs(gray, THRESHOLD, min_area, max_area)
            t1 = time.perf_counter()
            stats.record("blob_detection", (t1 - t0) * 1000)

            # 3. Correspondence matching
            t0 = time.perf_counter()
            sorted_blobs, match_error = solve_correspondence(blobs)
            t1 = time.perf_counter()
            stats.record("correspondence", (t1 - t0) * 1000)

            # 4. Pose estimation
            t0 = time.perf_counter()
            tvec, euler, success = estimate_pose(sorted_blobs, scaled_camera_matrix, DIST_COEFFS)
            t1 = time.perf_counter()
            stats.record("pose_estimation", (t1 - t0) * 1000)

            # 5. UDP transmission
            t0 = time.perf_counter()
            timestamp_ms = int(time.time() * 1000)
            if tvec is not None and euler is not None:
                valid = 1
                message = f"{frame_id},{timestamp_ms},{valid},{tvec[0]:.3f},{tvec[1]:.3f},{tvec[2]:.3f},{euler[0]:.3f},{euler[1]:.3f},{euler[2]:.3f}"
            else:
                valid = 0
                message = f"{frame_id},{timestamp_ms},{valid},0,0,0,0,0,0"
            sock.sendto(message.encode('utf-8'), udp_target)
            t1 = time.perf_counter()
            stats.record("udp_send", (t1 - t0) * 1000)

            # Record processing time (excludes capture/wait time)
            processing_end = time.perf_counter()
            processing_ms = (processing_end - processing_start) * 1000
            stats.record("processing", processing_ms)

            # Record total frame time (includes capture)
            frame_end = time.perf_counter()
            total_ms = (frame_end - frame_start) * 1000
            stats.record("total", total_ms)

            # Check if processing exceeded frame budget
            # We compare processing time (not total) since capture waits for frame
            if processing_ms > processing_budget_ms:
                stats.increment_dropped()

            stats.increment_frame()
            frame_id += 1

            # Print status every second
            if time.perf_counter() - last_status_time >= 1.0:
                elapsed = time.perf_counter() - benchmark_start
                current_fps = stats.frame_count / elapsed
                avg_proc = np.mean(stats.timings["processing"][-30:]) if stats.timings["processing"] else 0
                print(f"  [{elapsed:.1f}s] Frames: {stats.frame_count}, FPS: {current_fps:.1f}, Blobs: {len(blobs)}, Processing: {avg_proc:.1f}ms")
                last_status_time = time.perf_counter()

    except KeyboardInterrupt:
        print("\nBenchmark interrupted")
    finally:
        if picam:
            try:
                picam.stop()
                picam.close()
            except:
                pass
        sock.close()
        # Give camera time to fully release
        time.sleep(1)

    # Print and return results
    summary = stats.print_summary()
    return summary


def run_all_benchmarks(duration_sec, target_ip, target_port):
    """Run benchmarks at all configured FPS levels"""
    results = {}

    for fps in sorted(FPS_CONFIGS.keys()):
        print(f"\n{'#'*60}")
        print(f"# Testing {fps} FPS")
        print(f"{'#'*60}")

        result = run_benchmark(fps, duration_sec, target_ip, target_port)
        if result:
            results[fps] = result

        # Brief pause between tests
        time.sleep(2)

    # Print comparative summary
    print("\n" + "=" * 70)
    print("COMPARATIVE SUMMARY")
    print("=" * 70)
    print(f"{'Target FPS':<12} {'Actual FPS':<12} {'Max FPS':<12} {'Dropped':<10} {'Status':<10}")
    print("-" * 70)

    for fps in sorted(results.keys()):
        r = results[fps]
        status = "OK" if r['can_sustain_target'] else "FAILED"
        print(f"{r['target_fps']:<12} {r['actual_fps']:<12.1f} {r['max_sustainable_fps']:<12.1f} {r['dropped_frames']:<10} {status:<10}")

    print("-" * 70)

    # Identify bottlenecks
    print("\nBOTTLENECK ANALYSIS:")
    for fps in sorted(results.keys()):
        r = results[fps]
        if not r['can_sustain_target']:
            print(f"\n{fps} FPS - Cannot sustain target")

            # Find slowest step
            step_times = r['step_timings']
            if step_times:
                slowest = max(step_times.items(), key=lambda x: x[1]['mean_ms'] if x[0] != 'total' else 0)
                if slowest[0] != 'total':
                    print(f"  Bottleneck: {slowest[0]} ({slowest[1]['mean_ms']:.2f} ms mean)")

    # Save results to file
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    results_file = f"logs/phase6_benchmark_{timestamp}.json"
    os.makedirs("logs", exist_ok=True)

    # Convert numpy types for JSON serialization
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
    print("Phase 6: Pi Performance Benchmark")
    print("=" * 60)

    # Parse arguments
    if len(sys.argv) < 2:
        print("\nUsage:")
        print("  python3 phase6_pi_benchmark.py <fps> <duration>")
        print("  python3 phase6_pi_benchmark.py all <duration>")
        print("\nExamples:")
        print("  python3 phase6_pi_benchmark.py 60 10    # Test 60fps for 10 seconds")
        print("  python3 phase6_pi_benchmark.py all 10   # Test all fps for 10 seconds each")
        print(f"\nAvailable FPS: {list(FPS_CONFIGS.keys())}")
        sys.exit(1)

    target = sys.argv[1]
    duration = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    target_ip = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_TARGET_IP
    target_port = int(sys.argv[4]) if len(sys.argv) > 4 else DEFAULT_TARGET_PORT

    print(f"\nTarget IP: {target_ip}")
    print(f"Target Port: {target_port}")

    if target == "all":
        run_all_benchmarks(duration, target_ip, target_port)
    else:
        target_fps = int(target)
        run_benchmark(target_fps, duration, target_ip, target_port)

    print("\nBenchmark complete!")


if __name__ == "__main__":
    main()
