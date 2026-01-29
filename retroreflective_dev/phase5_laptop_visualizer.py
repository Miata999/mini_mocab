#!/usr/bin/env python3
"""
Phase 5: Laptop UDP Pose Receiver & 3D Visualizer

Receives pose data via UDP and displays real-time 3D reconstruction of the marker panel.
Shows 4 markers as spheres connected by lines, updating with pose data.

Usage: python3 phase5_laptop_visualizer.py [--log-csv] [--port PORT]
"""

import os
import sys

# Suppress Qt threading warnings (harmless but noisy)
os.environ['QT_LOGGING_RULES'] = '*.debug=false;qt.qpa.*=false'

import socket
import time
import numpy as np
import matplotlib
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d import Axes3D
from matplotlib.animation import FuncAnimation
import threading
import argparse
import csv
from datetime import datetime
from collections import deque

# 3D Marker Model (same as Pi-side)
MODEL_3D = np.array([
    [0.0,   0.0,  0.0],   # M0 - top-left (origin)
    [50.0,  0.0,  0.0],   # M1 - top-right
    [25.0, 50.0,  0.0],   # M2 - center
    [0.0,  75.0,  0.0],   # M3 - bottom-left
], dtype=np.float64)

# Panel edge connections: M0-M1, M1-M2, M2-M3, M3-M0, M0-M2 (diagonal)
PANEL_EDGES = [
    (0, 1), (1, 2), (2, 3), (3, 0),  # Rectangle edges
    (0, 2)  # Diagonal
]

# ============== 3D TRANSFORMATION UTILITIES ==============

def euler_to_rotation_matrix(roll, pitch, yaw):
    """
    Convert Euler angles (degrees) to 3x3 rotation matrix.
    Uses XYZ rotation convention: roll(X) -> pitch(Y) -> yaw(Z)
    """
    # Convert to radians
    roll_rad = np.radians(roll)
    pitch_rad = np.radians(pitch)
    yaw_rad = np.radians(yaw)

    # Rotation matrices
    Rx = np.array([
        [1, 0, 0],
        [0, np.cos(roll_rad), -np.sin(roll_rad)],
        [0, np.sin(roll_rad), np.cos(roll_rad)]
    ])

    Ry = np.array([
        [np.cos(pitch_rad), 0, np.sin(pitch_rad)],
        [0, 1, 0],
        [-np.sin(pitch_rad), 0, np.cos(pitch_rad)]
    ])

    Rz = np.array([
        [np.cos(yaw_rad), -np.sin(yaw_rad), 0],
        [np.sin(yaw_rad), np.cos(yaw_rad), 0],
        [0, 0, 1]
    ])

    # Combined rotation: R = Rz @ Ry @ Rx (XYZ convention)
    R = Rz @ Ry @ Rx
    return R

def transform_model_points(model_3d, tvec, euler_angles):
    """
    Transform 3D model points using pose (translation + rotation).

    Args:
        model_3d: Nx3 array of model points
        tvec: [x, y, z] translation vector (mm)
        euler_angles: [roll, pitch, yaw] in degrees

    Returns:
        transformed_points: Nx3 array of transformed points
    """
    if tvec is None or euler_angles is None:
        return model_3d  # Return original points if no pose

    # Get rotation matrix
    R = euler_to_rotation_matrix(euler_angles[0], euler_angles[1], euler_angles[2])

    # Apply transformation: transformed = R @ model.T + tvec
    transformed = (R @ model_3d.T).T + tvec

    return transformed

# ============== UDP RECEIVER ==============

class UDPPoseReceiver:
    """Receives pose data via UDP"""

    def __init__(self, port=5005, buffer_size=100):
        self.port = port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("0.0.0.0", self.port))
        self.sock.settimeout(1.0)  # Non-blocking with 1s timeout

        # Pose data buffer
        self.pose_buffer = deque(maxlen=buffer_size)
        self.latest_pose = None
        self.running = False
        self.thread = None

        print(f"UDP Receiver listening on port {port}")

    def start(self):
        """Start receiving in background thread"""
        self.running = True
        self.thread = threading.Thread(target=self._receive_loop, daemon=True)
        self.thread.start()

    def stop(self):
        """Stop receiving"""
        self.running = False
        if self.thread:
            self.thread.join(timeout=1.0)
        self.sock.close()

    def _receive_loop(self):
        """Background UDP receive loop"""
        while self.running:
            try:
                data, addr = self.sock.recvfrom(1024)
                message = data.decode('utf-8').strip()

                # Parse CSV: frame_id,timestamp_ms,valid,x,y,z,roll,pitch,yaw
                parts = message.split(',')
                if len(parts) == 9:
                    try:
                        valid = int(parts[2])
                        pose_data = {
                            'frame_id': int(parts[0]),
                            'timestamp_ms': int(parts[1]),
                            'valid': valid == 1,
                            'tvec': np.array([float(parts[3]), float(parts[4]), float(parts[5])]),
                            'euler': np.array([float(parts[6]), float(parts[7]), float(parts[8])])
                        }

                        self.pose_buffer.append(pose_data)
                        self.latest_pose = pose_data

                    except ValueError as e:
                        print(f"Parse error: {e} - Message: {message}")

                # Also support old 8-field format for backwards compatibility
                elif len(parts) == 8:
                    try:
                        pose_data = {
                            'frame_id': int(parts[0]),
                            'timestamp_ms': int(parts[1]),
                            'valid': True,  # Assume valid for old format
                            'tvec': np.array([float(parts[2]), float(parts[3]), float(parts[4])]),
                            'euler': np.array([float(parts[5]), float(parts[6]), float(parts[7])])
                        }

                        self.pose_buffer.append(pose_data)
                        self.latest_pose = pose_data

                    except ValueError as e:
                        print(f"Parse error: {e} - Message: {message}")

            except socket.timeout:
                continue  # Expected timeout
            except Exception as e:
                if self.running:  # Only print if not shutting down
                    print(f"UDP receive error: {e}")
                break

    def get_latest_pose(self):
        """Get most recent pose data"""
        return self.latest_pose

    def get_pose_history(self):
        """Get buffered pose history"""
        return list(self.pose_buffer)

# ============== 3D VISUALIZER ==============

class Pose3DVisualizer:
    """Real-time 3D pose visualization with matplotlib"""

    def __init__(self, title="Phase 5: 3D Pose Reconstruction"):
        self.title = title
        self.running = False

        # Setup 3D figure
        self.fig = plt.figure(figsize=(10, 8))
        self.ax = self.fig.add_subplot(111, projection='3d')
        self.ax.set_title(title)

        # Initialize plot elements
        self.marker_plots = []  # Spheres for markers
        self.edge_plots = []    # Lines connecting markers
        self.trail_plots = []   # Optional trajectory trails
        self.text_labels = []   # Text labels for markers

        # Trajectory history for optional trail visualization
        self.trajectory_history = deque(maxlen=50)

        # Set up the plot first
        self._setup_plot()

        # Initialize with default pose (identity)
        self._init_plot_elements()

        plt.ion()  # Interactive mode
        plt.show(block=False)

    def _setup_plot(self):
        """Set up 3D plot appearance"""
        self.ax.set_xlabel('X (mm)')
        self.ax.set_ylabel('Y (mm)')
        self.ax.set_zlabel('Z (mm)')

        # Set equal aspect ratio
        self.ax.set_box_aspect([1, 1, 1])

        # Set initial view limits (will auto-adjust)
        self.ax.set_xlim(-100, 200)
        self.ax.set_ylim(-100, 200)
        self.ax.set_zlim(0, 500)

        # Add grid
        self.ax.grid(True, alpha=0.3)

        # Set a nice viewing angle
        self.ax.view_init(elev=20, azim=-60)

    def _init_plot_elements(self):
        """Initialize plot elements once (for efficiency)"""
        # Marker colors for M0, M1, M2, M3
        self.marker_colors = ['red', 'green', 'blue', 'orange']

        # Create initial marker scatter plots (will update positions later)
        initial_points = MODEL_3D.copy()
        for i, point in enumerate(initial_points):
            scatter = self.ax.scatter([point[0]], [point[1]], [point[2]],
                                      c=self.marker_colors[i], s=100, alpha=0.8,
                                      label=f'M{i}')
            self.marker_plots.append(scatter)

            # Create text label
            text = self.ax.text(point[0] + 5, point[1] + 5, point[2] + 5,
                               f'M{i}', fontsize=8, color=self.marker_colors[i])
            self.text_labels.append(text)

        # Create edge lines
        for edge in PANEL_EDGES:
            p1, p2 = initial_points[edge[0]], initial_points[edge[1]]
            line, = self.ax.plot([p1[0], p2[0]], [p1[1], p2[1]], [p1[2], p2[2]],
                                c='black', linewidth=2, alpha=0.6)
            self.edge_plots.append(line)

        # Add legend
        self.ax.legend(loc='upper left', fontsize=8)

    def update_visualization(self, tvec, euler):
        """Update the 3D visualization with new pose"""

        # If tracking lost, just update the title but keep displaying last good pose
        if tvec is None or euler is None:
            self._update_info_text(None, None)
            self.fig.canvas.draw_idle()
            self.fig.canvas.flush_events()
            return

        # Transform model points
        transformed_points = transform_model_points(MODEL_3D, tvec, euler)

        # Update marker positions (more efficient than recreating)
        for i, point in enumerate(transformed_points):
            # Update scatter plot position using _offsets3d
            self.marker_plots[i]._offsets3d = ([point[0]], [point[1]], [point[2]])

            # Update text label position
            self.text_labels[i].set_position((point[0] + 5, point[1] + 5))
            self.text_labels[i].set_3d_properties(point[2] + 5, zdir='z')

        # Update edge line positions
        for idx, edge in enumerate(PANEL_EDGES):
            p1, p2 = transformed_points[edge[0]], transformed_points[edge[1]]
            self.edge_plots[idx].set_data([p1[0], p2[0]], [p1[1], p2[1]])
            self.edge_plots[idx].set_3d_properties([p1[2], p2[2]])

        # Store trajectory for optional trail
        self.trajectory_history.append(tvec.copy())

        # Update plot limits if we have valid pose (less frequently to avoid jitter)
        center = tvec
        radius = 150  # mm
        # Only update limits if center has moved significantly
        current_xlim = self.ax.get_xlim()
        current_center_x = (current_xlim[0] + current_xlim[1]) / 2
        if abs(center[0] - current_center_x) > 50:
            self.ax.set_xlim(center[0] - radius, center[0] + radius)
            self.ax.set_ylim(center[1] - radius, center[1] + radius)
            self.ax.set_zlim(max(0, center[2] - radius), center[2] + radius)

        # Update info text
        self._update_info_text(tvec, euler)

        # Redraw
        self.fig.canvas.draw_idle()
        self.fig.canvas.flush_events()

    def _update_info_text(self, tvec, euler):
        """Update pose information display"""
        if tvec is not None and euler is not None:
            info = f"X: {tvec[0]:.1f} Y: {tvec[1]:.1f} Z: {tvec[2]:.1f}\nRoll: {euler[0]:.1f} Pitch: {euler[1]:.1f} Yaw: {euler[2]:.1f}"
            self.ax.set_title(f"{self.title}\n{info}")
        else:
            self.ax.set_title(f"{self.title}\nTRACKING LOST")

    def close(self):
        """Clean up"""
        plt.close(self.fig)

# ============== CSV LOGGER ==============

class CSVLogger:
    """Buffers pose data and writes to CSV periodically"""

    def __init__(self, enabled=False, write_interval=30):
        self.enabled = enabled
        self.write_interval = write_interval  # Write every N frames

        if enabled:
            # Create logs directory
            os.makedirs('logs', exist_ok=True)

            # Create CSV file
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            self.filename = f'logs/phase5_pose_{timestamp}.csv'
            self.file = open(self.filename, 'w', newline='')
            self.writer = csv.writer(self.file)
            self.writer.writerow(['frame_id', 'timestamp_ms', 'valid', 'x_mm', 'y_mm', 'z_mm', 'roll_deg', 'pitch_deg', 'yaw_deg'])

            print(f"CSV logging enabled: {self.filename}")
        else:
            self.file = None
            self.writer = None

        # Buffer for pose data
        self.buffer = []
        self.frame_count = 0

    def log_pose(self, pose_data):
        """Add pose data to buffer and write periodically"""
        if not self.enabled or pose_data is None:
            return

        # Add to buffer
        self.buffer.append(pose_data)
        self.frame_count += 1

        # Write periodically
        if self.frame_count % self.write_interval == 0:
            self._flush_buffer()

    def flush(self):
        """Flush remaining buffer to file"""
        if self.enabled:
            self._flush_buffer()

    def _flush_buffer(self):
        """Write buffered data to CSV"""
        if self.writer and self.buffer:
            for pose in self.buffer:
                self.writer.writerow([
                    pose['frame_id'],
                    pose['timestamp_ms'],
                    1 if pose.get('valid', True) else 0,
                    f"{pose['tvec'][0]:.3f}",
                    f"{pose['tvec'][1]:.3f}",
                    f"{pose['tvec'][2]:.3f}",
                    f"{pose['euler'][0]:.3f}",
                    f"{pose['euler'][1]:.3f}",
                    f"{pose['euler'][2]:.3f}"
                ])
            self.file.flush()
            buffer_size = len(self.buffer)
            self.buffer = []
            print(f"Logged {buffer_size} frames to CSV")

    def close(self):
        """Close CSV file"""
        if self.file:
            self.flush()
            self.file.close()
            print(f"CSV log saved: {self.filename}")

# ============== MAIN VISUALIZER ==============

def main():
    parser = argparse.ArgumentParser(description='Phase 5: 3D Pose Visualizer')
    parser.add_argument('--port', type=int, default=5005, help='UDP port to listen on')
    parser.add_argument('--log-csv', action='store_true', help='Enable CSV logging')
    parser.add_argument('--no-viz', action='store_true', help='Disable 3D visualization (for testing)')

    args = parser.parse_args()

    print("=" * 60)
    print("Phase 5: 3D Pose Visualizer")
    print("=" * 60)
    print(f"UDP Port: {args.port}")
    print(f"CSV Logging: {'Enabled' if args.log_csv else 'Disabled'}")
    print(f"3D Visualization: {'Disabled' if args.no_viz else 'Enabled'}")
    print()

    # Initialize components
    receiver = UDPPoseReceiver(port=args.port)
    logger = CSVLogger(enabled=args.log_csv)

    if not args.no_viz:
        visualizer = Pose3DVisualizer()
    else:
        visualizer = None

    # Start receiving
    receiver.start()

    try:
        print("Waiting for pose data... (Ctrl+C to stop)")

        last_update = time.time()
        update_interval = 1.0 / 30.0  # 30 FPS max
        last_frame_id = -1
        tracking_status = "waiting"

        while True:
            pose_data = receiver.get_latest_pose()

            if pose_data and pose_data['frame_id'] != last_frame_id:
                last_frame_id = pose_data['frame_id']

                # Check validity
                is_valid = pose_data.get('valid', True)

                if is_valid:
                    # Extract pose
                    tvec = pose_data['tvec']
                    euler = pose_data['euler']

                    if tracking_status != "tracking":
                        print("Tracking acquired!")
                        tracking_status = "tracking"
                else:
                    tvec = None
                    euler = None
                    if tracking_status != "lost":
                        print("Tracking lost")
                        tracking_status = "lost"

                # Update visualization
                if visualizer and time.time() - last_update > update_interval:
                    visualizer.update_visualization(tvec, euler)
                    last_update = time.time()

                # Log to CSV (only valid poses)
                if is_valid:
                    logger.log_pose(pose_data)

            time.sleep(0.01)  # Small sleep to prevent busy waiting

    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        receiver.stop()
        logger.close()
        if visualizer:
            visualizer.close()
        print("Visualizer stopped")

if __name__ == "__main__":
    main()