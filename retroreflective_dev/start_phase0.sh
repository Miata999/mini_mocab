#!/bin/bash
# Phase 0: Hardware Verification Startup Script
#
# This script:
#   1. Copies the streamer to the Pi (if needed)
#   2. Starts the Pi camera streamer in the background
#   3. Starts the laptop viewer
#   4. Cleans up when done

PI_USER="evan"
PI_IP="192.168.10.85"
PI_DIR="~/Documents/retroreflective_6dof"
LOCAL_DIR="$(dirname "$0")"

echo "=============================================="
echo "  Phase 0: Hardware Verification"
echo "=============================================="
echo ""
echo "Goal: Verify retroreflective markers are visible"
echo "Pass: 4 blobs, intensity>200, background<50"
echo ""

# Kill any existing processes
echo "[1/4] Cleaning up old processes..."
ssh ${PI_USER}@${PI_IP} "pkill -f phase0_pi_streamer 2>/dev/null" 2>/dev/null
pkill -f phase0_laptop_viewer 2>/dev/null
sleep 1

# Copy streamer to Pi
echo "[2/4] Copying streamer to Pi..."
scp -q "${LOCAL_DIR}/phase0_pi_streamer.py" ${PI_USER}@${PI_IP}:${PI_DIR}/

# Start Pi streamer
echo "[3/4] Starting Pi camera streamer..."
ssh -tt ${PI_USER}@${PI_IP} "cd ${PI_DIR} && python3 phase0_pi_streamer.py" &
PI_PID=$!
echo "Waiting for camera to initialize..."
sleep 5  # Give camera time to initialize

# Start laptop viewer
echo "[4/4] Starting laptop viewer..."
echo ""
echo "=============================================="
echo "  CONTROLS:"
echo "  - Use sliders to adjust parameters"
echo "  - Press S to save snapshot"
echo "  - Press Q to quit"
echo "=============================================="
echo ""

cd "${LOCAL_DIR}"
python3 phase0_laptop_viewer.py

# Cleanup
echo ""
echo "Cleaning up..."
ssh ${PI_USER}@${PI_IP} "pkill -f phase0_pi_streamer" 2>/dev/null
kill $PI_PID 2>/dev/null
echo "Done."
