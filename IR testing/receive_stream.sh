#!/bin/bash
# Receive H.264 video stream from Pi
# Usage: ./receive_stream.sh [port]

PORT=${1:-5000}

echo "Receiving video stream on port $PORT"
echo "Press Ctrl+C to stop"
echo ""

# Try GStreamer first (better latency), fall back to ffplay
if [ -x /usr/bin/gst-launch-1.0 ]; then
    echo "Using GStreamer..."
    /usr/bin/gst-launch-1.0 -v \
        udpsrc port=$PORT ! \
        h264parse ! \
        avdec_h264 ! \
        videoconvert ! \
        autovideosink sync=false
else
    echo "Using FFplay..."
    ffplay -fflags nobuffer -flags low_delay \
        -probesize 32 -analyzeduration 0 \
        -i udp://0.0.0.0:$PORT
fi
