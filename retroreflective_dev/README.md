# Retroreflective 6-DOF Tracking - Development Scripts

This folder contains development/prototype scripts for the retroreflective marker tracking system.

## Project Overview

Goal: Track a rigid panel with 4 retroreflective markers using a Raspberry Pi 4 with IR camera, calculating 6-DOF pose at high frame rates.

**Main PRD:** `../retroreflective_PRD.md`

## Hardware Setup

| Component | Specification |
|-----------|--------------|
| Compute | Raspberry Pi 4 (evan@192.168.10.85) |
| Camera | Arducam OV9281 (1280x800, Global Shutter, Mono) |
| Illumination | 850nm IR Ring Light (12V, manually powered) |
| Target | 50mm x 75mm panel with 4 x 15mm retroreflective markers |
| Laptop | 192.168.10.72 (viewer/development machine) |

## Phase 0: Hardware Verification (COMPLETED)

### Purpose
Verify IR illumination produces clean, high-contrast blobs from retroreflective markers.

### Quick Start
```bash
cd ~/Documents/mini_mocab/retroreflective_dev
./start_phase0.sh
```

### Files

| File | Location | Purpose |
|------|----------|---------|
| `phase0_pi_streamer.py` | Runs on Pi | Camera capture, TCP video streaming, exposure/gain control |
| `phase0_laptop_viewer.py` | Runs on Laptop | Video display, blob detection, parameter sliders |
| `start_phase0.sh` | Laptop | Launcher script (copies to Pi, starts both processes) |

### Architecture

```
Raspberry Pi                              Laptop
┌────────────────────┐                   ┌────────────────────┐
│ phase0_pi_streamer │                   │ phase0_laptop_     │
│                    │                   │ viewer             │
│  ┌──────────────┐  │   TCP:5000        │  ┌──────────────┐  │
│  │ Picamera2    │──┼──(video frames)──►│  │ cv2.imshow   │  │
│  │ OV9281 Mono  │  │                   │  │ blob detect  │  │
│  └──────────────┘  │   TCP:5001        │  └──────────────┘  │
│  ┌──────────────┐  │◄─(EXP/GAIN cmds)──│  ┌──────────────┐  │
│  │ Control Loop │  │                   │  │ Sliders      │  │
│  └──────────────┘  │                   │  └──────────────┘  │
└────────────────────┘                   └────────────────────┘
```

### Protocol Details

**Video Stream (TCP:5000):**
- Length-prefixed framing: 4-byte big-endian uint32 length, then JPEG data
- JPEG quality: 70
- Target framerate: ~30 FPS (achieved: 24.5 FPS)

**Control Channel (TCP:5001):**
- Text commands terminated by newline
- `EXP:<microseconds>` - Set exposure (e.g., `EXP:500`)
- `GAIN:<float>` - Set analog gain (e.g., `GAIN:2.0`)
- Response: `OK\n`

### Viewer Controls

**Sliders:**
- Threshold (0-255): Brightness cutoff for blob detection
- Min Blob Area (px): Filter out small noise
- Max Blob Area (px): Filter out large reflections
- Exposure (x100μs): Camera exposure time (sent to Pi)
- Gain (x0.1): Camera analog gain (sent to Pi)

**Keyboard:**
- `S` - Save snapshot (.png) and config (.json)
- `Q` - Quit

### Pass Criteria

| Metric | Requirement | Achieved |
|--------|-------------|----------|
| Blobs detected | 4 | 4 ✓ |
| Blob intensity | > 200 | 227-242 ✓ |
| Background | < 50 | 28.7 ✓ |
| Contrast ratio | > 4:1 | ~8.5:1 ✓ |

### Verified Working Settings

```json
{
  "threshold": 167,
  "exposure_us": 100,
  "gain": 0.1,
  "min_blob_area": 84,
  "max_blob_area": 1657
}
```

**Important:** The exposure needed was MUCH lower than initially estimated (0.1ms vs 1-2ms) because the IR markers are very bright.

### Troubleshooting

**"Connection refused":**
- Pi streamer not running or not ready yet
- Viewer has retry logic (10 attempts, 2s apart)

**No video / black screen:**
- Check IR ring light is powered ON
- Try increasing exposure via slider

**Markers washed out / blooming:**
- Decrease exposure (try 1-5 on slider = 100-500μs)
- Decrease gain

**Too many blobs detected:**
- Increase threshold
- Adjust min/max blob area
- Check for reflective objects in frame

**Qt warnings in console:**
- `QObject::moveToThread` warnings are harmless (OpenCV Qt backend issue)
- Font warnings are harmless

## Pi-Side File Location

Scripts are copied to: `~/Documents/retroreflective_6dof/` on the Pi

## Development Notes

### Why TCP instead of UDP?
UDP packet fragmentation caused decode failures. TCP with length-prefixed framing is reliable and simpler.

### Camera Notes
- OV9281 is monochrome - does NOT support `AwbEnable` (auto white balance)
- YUV420 format: Y-channel (first height rows) is grayscale image
- Global shutter eliminates rolling shutter artifacts

### Network
- Pi IP: 192.168.10.85
- Laptop IP: 192.168.10.72
- WiFi connection (sufficient for 640x480 @ 24.5 FPS)

## Next Steps

After Phase 0 passes, proceed to:
- **Phase 1:** Camera calibration (fisheye model, AprilTag target)
- **Phase 2:** Blob detection pipeline
- **Phase 3:** Correspondence solver
- **Phase 4:** Pose estimation (solvePnP)

See `../retroreflective_PRD.md` for full development plan.
