#!/bin/bash
# Phase 5: UDP Pose Transmission Startup Script
#
# This script:
#   1. Starts the Pi UDP pose transmitter
#   2. Starts the laptop 3D visualizer
#   3. Cleans up when done

PI_USER="evan"
PI_IP="192.168.10.85"
PI_DIR="~/Documents/mini_mocab/retroreflective_dev"
LOCAL_DIR="$(dirname "$0")"

# Default settings
LOG_CSV=""
VISUALIZER_ARGS=""

echo "=============================================="
echo "  Phase 5: UDP Pose Transmission"
echo "=============================================="
echo ""
echo "Pi performs tracking → sends pose via UDP → laptop visualizes in 3D"
echo ""

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --log-csv)
            LOG_CSV="--log-csv"
            VISUALIZER_ARGS="$VISUALIZER_ARGS --log-csv"
            echo "CSV logging: ENABLED"
            ;;
        --no-viz)
            VISUALIZER_ARGS="$VISUALIZER_ARGS --no-viz"
            echo "3D visualization: DISABLED"
            ;;
        --port)
            VISUALIZER_ARGS="$VISUALIZER_ARGS --port $2"
            shift
            ;;
        *)
            echo "Unknown option: $1"
            exit 1
            ;;
    esac
    shift
done

# Kill any existing processes
echo ""
echo "[1/3] Cleaning up old processes..."
ssh ${PI_USER}@${PI_IP} "pkill -f phase5_pi_tracker 2>/dev/null" 2>/dev/null
pkill -f phase5_laptop_visualizer 2>/dev/null
sleep 1

# Copy tracker to Pi (in case it's been updated)
echo "[2/3] Copying tracker to Pi..."
scp -q "${LOCAL_DIR}/phase5_pi_tracker.py" ${PI_USER}@${PI_IP}:${PI_DIR}/

# Start Pi tracker
echo "[3/3] Starting Pi UDP pose transmitter..."
ssh -tt ${PI_USER}@${PI_IP} "cd ${PI_DIR} && python3 phase5_pi_tracker.py" &
PI_PID=$!
echo "Waiting for tracker to initialize..."
sleep 3  # Give camera time to initialize

# Start laptop visualizer
echo ""
echo "Starting laptop 3D visualizer..."
echo ""
echo "=============================================="
echo "  CONTROLS:"
echo "  - 3D view: Mouse to rotate/zoom/pan"
echo "  - Close window or Ctrl+C to quit"
if [[ -n "$LOG_CSV" ]]; then
    echo "  - CSV logging: ENABLED (saved to logs/)"
fi
echo "=============================================="
echo ""

cd "${LOCAL_DIR}"
python3 phase5_laptop_visualizer.py $VISUALIZER_ARGS

# Cleanup
echo ""
echo "Cleaning up..."
ssh ${PI_USER}@${PI_IP} "pkill -f phase5_pi_tracker" 2>/dev/null
kill $PI_PID 2>/dev/null
echo "Done."