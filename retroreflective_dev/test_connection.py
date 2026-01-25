#!/usr/bin/env python3
"""Quick test to verify connection to Pi and receive one frame"""
import socket
import struct
import cv2
import numpy as np

PI_IP = "192.168.10.85"
VIDEO_PORT = 5000

print(f"Connecting to {PI_IP}:{VIDEO_PORT}...")

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.settimeout(5.0)

try:
    sock.connect((PI_IP, VIDEO_PORT))
    print("Connected!")

    # Read one frame
    header = b''
    while len(header) < 4:
        chunk = sock.recv(4 - len(header))
        header += chunk

    length = struct.unpack('!I', header)[0]
    print(f"Frame length: {length} bytes")

    data = b''
    while len(data) < length:
        data += sock.recv(min(65536, length - len(data)))

    print(f"Received {len(data)} bytes")

    # Decode
    arr = np.frombuffer(data, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    print(f"Frame shape: {frame.shape}")
    print(f"Frame min/max: {frame.min()} / {frame.max()}")

    # Quick blob test
    _, binary = cv2.threshold(frame, 167, 255, cv2.THRESH_BINARY)
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    blobs = [c for c in contours if 50 < cv2.contourArea(c) < 2000]
    print(f"Blobs detected: {len(blobs)}")

    # Save frame for inspection
    cv2.imwrite('test_frame.png', frame)
    cv2.imwrite('test_binary.png', binary)
    print("Saved test_frame.png and test_binary.png")

except Exception as e:
    print(f"Error: {e}")
finally:
    sock.close()
