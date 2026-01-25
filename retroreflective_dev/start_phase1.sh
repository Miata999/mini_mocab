#!/bin/bash
# Phase 1 Launcher

PI_USER="evan"
PI_IP="192.168.10.85"
SRC_DIR=~/Documents/mini_mocab/retroreflective_dev

echo "=== Phase 1: Camera Calibration ==="
echo "Syncing code to Pi..."

rsync -avz -e ssh --exclude '__pycache__' $SRC_DIR/ $PI_USER@$PI_IP:~/retroreflective_dev/

if [ $? -ne 0 ]; then
    echo "Sync failed! Check network/SSH."
    exit 1
fi

echo "Starting Pi Streamer (visible light mode)..."
# Kill old processes
ssh $PI_USER@$PI_IP "pkill -f phase1_pi_calibration.py || true"
# Start new streamer in background
ssh $PI_USER@$PI_IP "nohup python3 ~/retroreflective_dev/phase1_pi_calibration.py > /dev/null 2>&1 &"

echo "Waiting for Pi to stabilize..."
sleep 5

echo "Starting Laptop Calibration Tool..."
python3 $SRC_DIR/phase1_laptop_calibration.py

echo "Use 'ssh $PI_USER@$PI_IP pkill -f phase1_pi_calibration.py' to stop the Pi manually if needed."
