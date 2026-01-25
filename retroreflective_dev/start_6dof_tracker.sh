#!/bin/bash
# Start the 6-DOF tracking system

PI_USER="evan"
PI_IP="192.168.10.85"
PI_DIR="~/Documents/retroreflective_6dof"
LOCAL_DIR="$(dirname "$0")"

echo "=============================================="
echo "  6-DOF Retroreflective Marker Tracker"
echo "=============================================="
echo ""

# Cleanup
echo "[1/4] Cleaning up old processes..."
ssh ${PI_USER}@${PI_IP} "pkill -f pi_tracker_streamer 2>/dev/null" 2>/dev/null
pkill -f phase2_tracker 2>/dev/null
sleep 1

# Copy streamer to Pi
echo "[2/4] Copying streamer to Pi..."
scp -q "${LOCAL_DIR}/pi_tracker_streamer.py" ${PI_USER}@${PI_IP}:${PI_DIR}/

# Start Pi streamer
echo "[3/4] Starting Pi camera streamer..."
ssh -tt ${PI_USER}@${PI_IP} "cd ${PI_DIR} && python3 pi_tracker_streamer.py" &
PI_PID=$!
sleep 4  # Give camera time to initialize

# Start laptop tracker
echo "[4/4] Starting 6-DOF tracker on laptop..."
echo ""
echo "=============================================="
echo "  CONTROLS:"
echo "  Q - Quit"
echo "  S - Save snapshot"
echo "  +/- - Adjust threshold"
echo "=============================================="
echo ""

cd "${LOCAL_DIR}"
python3 phase2_tracker.py

# Cleanup
echo ""
echo "Cleaning up..."
ssh ${PI_USER}@${PI_IP} "pkill -f pi_tracker_streamer" 2>/dev/null
kill $PI_PID 2>/dev/null
echo "Done."
