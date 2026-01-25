# Retroreflective 6-DOF Tracking System Documentation

## Project Status
- **Phase 0 (Hardware Verification):** Completed. IR system validated.
- **Phase 1 (Calibration):** In Progress.

## Phase 1: Camera Calibration
**Objective:** Calibrate the Arducam OV9281 Fisheye lens to allow accurate 3D pose estimation.

### Design Decisions
1. **Illumination:** Switched to **Visible Light** (overhead room lighting) for calibration.
   - *Reasoning:* Calibration requires detecting a printed ArUco/AprilTag pattern. The high-powered IR ring light operates as a retroreflector illuminator and would likely wash out the paper target or cause specular highlights that obscure the tag bits. The NoIR camera sees visible light well enough for this purpose.

2. **Calibration Target:**
   - Type: AprilTag 36h11
   - ID: 0
   - Size: 2.0 inches (50.8 mm)
   - *Note:* Using a single tag is sufficient for a mono fisheye calibration if enough angles are captured.

3. **Software Architecture:**
   - **Pi Side (`phase1_pi_calibration.py`):** Runs `picamera2`. Defaults to `AeEnable=True` (Auto-Exposure) to handle variable room lighting. Streams JPEG over TCP (reliable) to ensure frames aren't corrupted during the critical calibration capture.
   - **Laptop Side (`phase1_laptop_calibration.py`):** Uses `cv2` and `cv2.aruco`. Provides a UI to accumulate "good" frames (varied angles) and runs the `cv2.fisheye.calibrate` routine.

### Execution Log
- **[2026-01-24]** Started Phase 1. Created `phase1_pi_calibration.py` and `phase1_laptop_calibration.py`.
- **[2026-01-24]** Bugfix: Removed `AwbEnable` from Pi code. The OV9281 Mono driver throws an error if AWB is requested. `AeEnable` (Auto Exposure) remains ON for visible light calibration.
- **[2026-01-24]** Bugfix: Updated ArUco detection code to use `cv2.aruco.ArucoDetector` class, fixing compatibility with OpenCV 4.7+.
- **[2026-01-24]** Bugfix: Fixed `cv2.fisheye.calibrate` assertion error by enforcing `float64` data types and removing explicit output buffer arguments.
- **[2026-01-24]** Success: Final verification passed. `camera_intrinsics_standard.npz` generated.
  - RMS Error: 0.56 px (Acceptable for Phase 1).
  - K Matrix: `[[5248, 0, 320], [0, 4447, 244], [0, 0, 1]]`
  - Distortion: 5-parameter radial model `[-21.0, 586.3, -0.06, 0.36, 6.4]`
  - Note: High D coefficients confirm extreme fisheye distortion is being modeled, though Standard model is an approximation. Phase 2 tracking will use these params for undistortion.
