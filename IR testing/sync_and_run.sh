#!/bin/bash
# Sync scripts to Pi and optionally run one
#
# Usage:
#   ./sync_and_run.sh                    # Just sync files
#   ./sync_and_run.sh 01_capture         # Sync and run script
#   ./sync_and_run.sh 05_data --fps 60   # Sync and run with args

PI_HOST="evan@192.168.10.85"
PI_DIR="~/vision_test/ir_testing"
LOCAL_DIR="$(dirname "$0")"
LAPTOP_IP="192.168.10.72"

# Create directory on Pi if needed
ssh "$PI_HOST" "mkdir -p $PI_DIR" 2>/dev/null

echo "Syncing to $PI_HOST:$PI_DIR..."
rsync -avz --exclude '*.png' --exclude '*.jpg' --exclude '__pycache__' \
    "$LOCAL_DIR/"*.py "$PI_HOST:$PI_DIR/"

if [ $? -ne 0 ]; then
    echo "Sync failed!"
    exit 1
fi

echo "Sync complete."

# If script name provided, run it
if [ -n "$1" ]; then
    SCRIPT=$(ls "$LOCAL_DIR"/*.py 2>/dev/null | grep "$1" | head -1)
    if [ -n "$SCRIPT" ]; then
        SCRIPT_NAME=$(basename "$SCRIPT")
        shift  # Remove script name from args
        echo ""
        # Auto-add laptop IP for video stream script
        if [[ "$SCRIPT_NAME" == *"video"* ]] && [[ ! "$*" =~ "--host" ]]; then
            echo "Running: python3 $SCRIPT_NAME --host $LAPTOP_IP $@"
            echo "=========================================="
            ssh -t "$PI_HOST" "cd $PI_DIR && python3 $SCRIPT_NAME --host $LAPTOP_IP $@"
        else
            echo "Running: python3 $SCRIPT_NAME $@"
            echo "=========================================="
            ssh -t "$PI_HOST" "cd $PI_DIR && python3 $SCRIPT_NAME $@"
        fi
    else
        echo "No script matching '$1' found."
        echo "Available scripts:"
        ls "$LOCAL_DIR"/*.py | xargs -n1 basename
    fi
fi
