# IR Camera Streaming Project - Raspberry Pi

## Project Overview
Testing and calibrating an IR-sensitive camera (Arducam OV9281 NoIR) on Raspberry Pi 4 for retroreflective tracking. Current goal: verify IR ring visibility, tune camera settings, and establish reliable video streaming over WiFi.

---

## System Architecture
```
┌─────────────────┐         WiFi            ┌──────────────────┐
│  Laptop (ai-0)  │◄────────────────────────►│  Raspberry Pi 4  │
│                 │                           │  (evan)          │
│  - Code editing │                           │  - OV9281 NoIR   │
│  - Video viewer │                           │  - 850nm IR ring │
│  - Claude Code  │                           │  - Processing    │
└─────────────────┘                           └──────────────────┘
```

**Network:**
- Pi IP: `192.168.10.85`
- Username: `evan`
- Connection: WiFi (bandwidth-limited, expect ~5-10 Mbps usable)

---

## Hardware Specs

### Camera: Arducam OV9281 NoIR
- **Sensor**: OV9281 1MP Monochrome
- **Shutter**: Global shutter (no rolling shutter artifacts)
- **IR Sensitivity**: NoIR (no IR cut filter) - sees 850nm IR
- **Max Resolution**: 1280x800
- **Max FPS**: 309fps (at lower resolutions)
- **Interface**: CSI ribbon cable to Pi
- **Control**: libcamera/picamera2 (NOT OpenCV VideoCapture)

### IR Illumination
- **Type**: 850nm IR LED ring/bar (to be tested)
- **Wavelength**: 850nm (optimal for OV9281)
- **Purpose**: Illuminate retroreflective markers for tracking
- **Note**: Camera should see bright spots where IR reflects back

---

## Development Workflow

### How Code Execution Works
1. **Write code on LAPTOP** in `~/Documents/image_tracking/`
2. **Sync to Pi**: `./run_on_pi.sh script.py` (auto-syncs via rsync + SSH)
3. **Pi executes** the code with camera
4. **Results stream back** to laptop terminal or network

### Remote Commands
```bash
# Run code on Pi (from laptop)
./run_on_pi.sh test_camera.py

# SSH directly to Pi
ssh evan@192.168.10.85

# Check what's on Pi
ssh evan@192.168.10.85 "ls -la ~/vision_test"

# Check Pi temperature
ssh evan@192.168.10.85 "vcgencmd measure_temp"
```

---

## Current Phase: Calibration & Marker Identification

### Phase 1: IR Visibility Testing ✅ COMPLETE
1. ✅ Connect to camera
2. ✅ Capture single frame
3. ✅ **Verify IR ring is visible** in image
4. ✅ Test camera exposure settings for IR
5. ✅ Establish WiFi video stream (60fps achieved!)
6. ⏳ Camera calibration (distortion correction)

### Why This Order Matters
- **Test IR visibility FIRST**: No point streaming if camera can't see IR ✅
- **Static images before streaming**: Simpler debugging ✅
- **Local files before network**: Eliminate streaming as variable ✅
- **Low res before high res**: WiFi bandwidth is limited ✅

---

## Critical Technical Considerations

### Camera Control (Pi Camera-specific)
⚠️ **DO NOT use `cv2.VideoCapture()` for Pi Camera**

The OV9281 connects via CSI, which requires `picamera2` library:
```python
from picamera2 import Picamera2

# Correct way to initialize
picam2 = Picamera2()
config = picam2.create_video_configuration(
    main={"size": (640, 480), "format": "YUV420"},
    controls={
        "FrameRate": 30,
        "ExposureTime": 10000,  # 10ms (tune for IR)
        "AnalogueGain": 4.0     # Boost for IR sensitivity
    }
)
picam2.configure(config)
picam2.start()
frame = picam2.capture_array()
```

**Why not OpenCV?**
- `cv2.VideoCapture()` works for USB cameras only
- CSI cameras need libcamera/picamera2
- picamera2 gives full control over exposure, gain, etc.

### IR Camera Exposure Settings

**The camera will NOT auto-expose correctly for IR!**

Key settings to control:
- **ExposureTime**: Higher = brighter IR (start with 10-50ms)
- **AnalogueGain**: Amplify sensor signal (2.0-8.0 range)
- **AeEnable**: DISABLE auto-exposure (it will fight you)
- **AwbEnable**: DISABLE auto white balance (irrelevant for mono)

**Why manual exposure?**
- Auto-exposure optimizes for visible light (which you don't care about)
- IR ring appears as bright spots in dark field
- Auto-exposure will try to dim them → counterproductive

### WiFi Streaming Challenges

**WiFi is NOT Ethernet**
- Ethernet (previous tests): ~100 Mbps, reliable
- WiFi: 5-10 Mbps usable, variable latency, packet loss

**30fps at what resolution costs what bandwidth?**

| Resolution | Raw Size | H.264 (compressed) | WiFi Feasible? |
|------------|----------|-------------------|----------------|
| 1280x800 | 24 Mbps | 3-5 Mbps | ⚠️ Marginal |
| 640x480 | 7 Mbps | 1-2 Mbps | ✅ Yes |
| 320x240 | 2 Mbps | 0.5-1 Mbps | ✅ Easy |

**Recommendation**: Start with 320x240 or 640x480

**UDP vs TCP for streaming:**
- **UDP**: Fast, no retransmit, tolerates packet loss (use this)
- **TCP**: Slow, retransmits lost packets, adds latency (avoid)

### Frame Rate Reality Check

**WiFi Streaming at 30fps requires:**
- Stable WiFi signal (check with `iwconfig` on Pi)
- H.264 hardware encoding on Pi (CPU can't keep up)
- Low-latency network pipeline (GStreamer, not OpenCV)
- Proper buffering strategy (1-2 frame buffer max)

**If 30fps doesn't work:**
- Drop to 15fps (easier on WiFi)
- Reduce resolution (320x240)
- Check WiFi signal strength: `ssh evan@10.42.0.144 "iwconfig"`
- Consider wired Ethernet for testing

---

## What You Might Not Be Thinking About

### 1. **IR Visibility is NOT Guaranteed**
- Even with NoIR camera, IR ring might be too dim
- Need to verify with single image first
- May need to increase IR LED power or camera gain
- 850nm IR has faint red glow (can you see it with naked eye?)

### 2. **Camera Won't Auto-Expose for IR**
- You MUST manually set exposure time and gain
- Auto mode optimizes for visible light (useless for IR)
- Expect lots of trial-and-error finding right settings

### 3. **WiFi Bandwidth is Tight**
- 30fps at high res might not work over WiFi
- H.264 encoding is REQUIRED (can't send raw frames)
- Pi's hardware encoder is fast, software encoding is too slow
- Test with lower FPS first (15fps) to validate pipeline

### 4. **Streaming ≠ Recording**
- OpenCV's `cv2.VideoWriter` is for files, not network streaming
- Need GStreamer pipeline for UDP/RTP streaming
- `rpicam-vid` command-line tool might be easier than Python

### 5. **Monochrome Sensor Quirks**
- Camera outputs grayscale (1 channel, not 3)
- Some formats give you Y channel of YUV (grayscale)
- RGB conversion is pointless (wastes CPU)

### 6. **Latency Accumulates**
- Capture: ~33ms (at 30fps)
- Encoding: ~10-20ms
- Network: ~5-50ms (WiFi variable)
- Decoding: ~10-20ms
- **Total**: 60-120ms typical (2-4 frames delay)

### 7. **Pi Can Overheat**
- Camera + encoding + WiFi = lots of heat
- Pi will throttle CPU if temp >80°C
- Check temp: `vcgencmd measure_temp`
- May need heatsink or fan

### 8. **Image Format Confusion**
- Pi Camera gives you YUV420 or RGB888
- OpenCV expects BGR (not RGB!)
- Grayscale is just Y channel of YUV (fast)
- Avoid unnecessary conversions

### 9. **Power Budget**
- IR LEDs draw significant current (500mA-2A)
- Pi needs 3A power supply (especially Pi 4)
- Shared power rail can cause voltage drops
- May need separate power for IR ring

### 10. **Calibration Needs Known Patterns**
- Can't calibrate with random IR reflections
- Need checkerboard or calibration target
- Retroreflective markers on calibration board
- OpenCV has built-in calibration tools

### 11. **Focus is Manual**
- Pi cameras have fixed or manual focus
- IR focuses slightly differently than visible light
- May need to refocus after switching to IR
- Wide angle lens (118° FOV) has limited depth of field at close range

### 12. **Synchronization for Multi-Camera**
- If adding second camera later (for stereo)
- OV9281 supports external trigger (good!)
- Need hardware sync, not software
- Plan for this now (mount positions, trigger wiring)

---

## Recommended Testing Sequence

### Phase 0: Verify Camera Works ✅
```bash
./sync_and_run.sh 01_capture
# Result: Camera works, captured test images
```

### Phase 1: Test IR Visibility ✅
```bash
./sync_and_run.sh 01_capture
# Result: IR ring VERY visible - brighter than expected!
# Had to reduce exposure significantly
```

**Success criteria**: IR ring visible as bright spots in dark image ✅

### Phase 2: Tune Exposure for IR ✅
```bash
./sync_and_run.sh 02_exposure
# Tested: 50μs to 1ms exposure, 1.0x to 4.0x gain
# Result: 10-100μs at 1.0x gain is optimal
# Key finding: IR LEDs are MUCH brighter than visible light
```

### Phase 3: Video Streaming ✅
```bash
# H.264 stream:
./sync_and_run.sh 04_video

# MJPEG stream (simpler, used by dashboard):
./sync_and_run.sh 08_simple --host 192.168.10.72

# Result: 40-60fps MJPEG, 30fps H.264 stable
```

### Phase 4: Real-time Parameter Tuning ✅
```bash
# Full dashboard with live video and sliders:
python3 "IR testing/07_dashboard.py"

# Result: Can tune exposure, gain, threshold, area filters in real-time
# Settings saved to ir_settings.json
```

### Phase 5: Calibration ⏳ TODO
```python
# Create/print checkerboard with retroreflective squares
# Capture 20+ images at different angles
# Run OpenCV calibration
# Save calibration parameters
```

---

## Code Patterns & Best Practices

### Camera Initialization Template
```python
from picamera2 import Picamera2
import time

picam2 = Picamera2()

# Print available camera modes
print("Available sensor modes:")
for mode in picam2.sensor_modes:
    print(f"  {mode}")

# Configure for IR tracking
config = picam2.create_video_configuration(
    main={
        "size": (640, 480),
        "format": "YUV420"  # Fast grayscale via Y channel
    },
    controls={
        "AeEnable": False,        # Disable auto-exposure
        "AwbEnable": False,       # Disable auto white balance  
        "ExposureTime": 20000,    # 20ms (tune this!)
        "AnalogueGain": 4.0,      # 4x amplification (tune this!)
        "FrameRate": 30
    }
)

picam2.configure(config)
picam2.start()
time.sleep(2)  # Let camera settle

# Capture loop
while True:
    frame = picam2.capture_array()  # Returns numpy array
    # frame is YUV420 format
    # Extract grayscale: gray = frame[:480, :]  (Y channel)
    
    # Your processing here
    
picam2.stop()
```

### WiFi Streaming Command (rpicam-vid)
```bash
# On Pi - send H.264 stream via UDP
rpicam-vid -t 0 --width 640 --height 480 --framerate 30 \
  --codec h264 --inline --nopreview \
  -o udp://<laptop-ip>:5000

# On Laptop - receive with GStreamer
gst-launch-1.0 udpsrc port=5000 ! \
  h264parse ! avdec_h264 ! videoconvert ! autovideosink
```

---

## Troubleshooting Guide

### "Camera not found"
```bash
# Check camera connection
vcgencmd get_camera

# Should see: supported=1 detected=1
# If not, check CSI ribbon cable
```

### "Can't see IR ring"
1. Is IR ring powered on? (check with phone camera - should see faint glow)
2. Is camera actually NoIR? (regular cameras block IR)
3. Try higher exposure time (50ms+)
4. Try higher gain (8.0)
5. Is room too bright? (IR works best in dark)

### "Stream is choppy/laggy"
1. Check WiFi signal: `iwconfig` (should be >-60 dBm)
2. Reduce resolution (640x480 → 320x240)
3. Reduce FPS (30 → 15)
4. Use H.264 encoding (required for WiFi)
5. Check Pi CPU temp (throttles at 80°C)

### "Auto-exposure fighting me"
```python
controls={
    "AeEnable": False,  # This disables it
    "ExposureTime": 20000  # Manual value in microseconds
}
```

### "Colors look wrong"
- Camera is MONOCHROME, there are no colors
- If seeing color, you're doing unnecessary RGB conversion
- Use YUV420 format, extract Y channel for grayscale

---

## Resources

### Documentation
- [picamera2 manual](https://datasheets.raspberrypi.com/camera/picamera2-manual.pdf)
- [OV9281 datasheet](https://www.ovt.com/sensors/OV9281)
- [OpenCV camera calibration](https://docs.opencv.org/4.x/dc/dbb/tutorial_py_calibration.html)

### Project Files
- Desktop: `~/Documents/image_tracking/`
- Pi: `/home/evan/vision_test/`

### Useful Commands
```bash
# Check Pi camera
vcgencmd get_camera

# Check Pi temperature
vcgencmd measure_temp

# Check WiFi signal
iwconfig

# Test network bandwidth
iperf3 -s  # On laptop
iperf3 -c <laptop-ip>  # On Pi
```

---

## Current Status

### ✅ Completed
- [x] Pi connected to WiFi
- [x] SSH access configured
- [x] Remote development workflow (`sync_and_run.sh`)
- [x] Camera identified: OV9281 NoIR
- [x] IR ring visibility verified - works great!
- [x] Optimal exposure settings found
- [x] Blob detection implemented and benchmarked
- [x] WiFi video streaming working (UDP MJPEG @ 60fps)
- [x] Full GUI dashboard with live parameter tuning
- [x] High-speed data-only tracking mode

### 🔄 In Progress
- [ ] Camera calibration (distortion correction)
- [ ] Multi-marker tracking accuracy testing

### 📋 Next Steps
- [ ] Create checkerboard calibration target with retroreflective markers
- [ ] Run OpenCV calibration routine
- [ ] Implement marker identification (which blob is which)
- [ ] Stereo camera setup (if needed for 3D)

---

## Test Results & Optimal Settings

### Optimal Camera Parameters
Found via `02_exposure_tuner.py` and refined in dashboard:
```json
{
  "exposure": 10,        // 10 microseconds (IR ring is VERY bright!)
  "gain": 1.0,           // Minimum gain needed
  "threshold": 245,      // High threshold for bright IR spots
  "min_area": 1,         // Small markers allowed
  "max_area": 500        // Filter out large blobs
}
```

**Key Finding**: The IR LED ring is much brighter than expected. Initial settings (10-50ms exposure) caused complete saturation. Optimal is 10-100 microseconds with 1.0x gain.

### Blob Detection Performance
Tested in `03_blob_detection.py`:
- **Threshold method**: ~0.5-1ms per frame (fastest, sufficient for IR)
- **OpenCV SimpleBlobDetector**: ~2-3ms per frame (more features, overkill for this use case)
- **Recommendation**: Use simple threshold detection for speed

### Streaming Performance
- **MJPEG over UDP** (`08_simple_stream.py`): ~40-60 fps achieved at 640x480
- **H.264 over UDP** (`04_video_stream.py`): 30fps stable, lower latency
- **Data-only mode** (`05_data_only_tracking.py`): 100+ fps possible

---

## Test Scripts Created

All scripts in `IR testing/` directory:

| Script | Purpose |
|--------|---------|
| `01_capture_single_frame.py` | Verify camera sees IR - captures single image with stats |
| `02_exposure_tuner.py` | Sweep exposure/gain matrix, find optimal settings |
| `03_blob_detection.py` | Compare threshold vs OpenCV blob detection, benchmark |
| `04_video_stream.py` | H.264 UDP streaming with keyboard controls |
| `05_data_only_tracking.py` | High-speed tracking, CSV output (no video overhead) |
| `06_video_with_tracking.py` | Video stream with tracking overlay |
| `07_dashboard.py` | **Full GUI** - live video, sliders for all params, save settings |
| `08_simple_stream.py` | Simple MJPEG streamer (used by dashboard) |

### Helper Scripts
| Script | Purpose |
|--------|---------|
| `sync_and_run.sh` | Sync scripts to Pi and run remotely |
| `receive_stream.sh` | GStreamer receiver for H.264 stream |
| `receive_tracking.py` | Python receiver with OpenCV display |

### Usage Examples
```bash
# Sync and run capture test
./sync_and_run.sh 01_capture

# Run exposure tuner
./sync_and_run.sh 02_exposure

# Run dashboard (recommended for tuning)
python3 07_dashboard.py

# High-speed data logging
./sync_and_run.sh 05_data --fps 120 --csv > tracking_log.csv
```

---

*Last Updated: 2026-01-22*
*Project: IR Camera Streaming & Calibration*
*Hardware: Raspberry Pi 4 + Arducam OV9281 NoIR + 850nm IR Ring*
