#!/usr/bin/env python3
"""
Fisheye Recalibration Script

Attempts to recalibrate the camera using:
1. cv2.fisheye.calibrate with sanitized inputs
2. cv2.calibrateCamera with CALIB_RATIONAL_MODEL (8 coeffs) as fallback
3. Estimated intrinsics from sensor specs as last resort

OV9281 Sensor Specs:
- Native resolution: 1280x800
- Pixel size: 3µm
- Lens: 2.8mm focal length, 127° FOV (fisheye)

For 640x480 at 2.8mm lens:
- Expected fx ≈ 2.8mm / 0.003mm * (640/1280) ≈ 467 pixels
- For fisheye 127° FOV, expect fx ≈ 300-500 pixels
"""

import cv2
import numpy as np
import glob
import os

# Configuration
IMAGE_DIR = "/home/evan/Documents/mini_mocab/config/calibration_images"
OUTPUT_DIR = "/home/evan/Documents/mini_mocab/config"
ARUCO_DICT = cv2.aruco.DICT_APRILTAG_36h11
MARKER_SIZE_MM = 50.8  # 2 inches = 50.8mm (adjust if different)
IMAGE_SIZE = (640, 480)

def detect_aruco_corners(image_path, aruco_dict, detector):
    """Detect ArUco marker corners in an image"""
    img = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        return None, None, None

    # Detect markers
    corners, ids, rejected = detector.detectMarkers(img)

    if ids is None or len(ids) == 0:
        return None, None, img

    return corners, ids, img

def get_aruco_object_points(marker_size):
    """Get 3D object points for a single ArUco marker (4 corners)"""
    half = marker_size / 2.0
    # Corners in order: top-left, top-right, bottom-right, bottom-left
    obj_points = np.array([
        [-half,  half, 0],
        [ half,  half, 0],
        [ half, -half, 0],
        [-half, -half, 0]
    ], dtype=np.float64)
    return obj_points

def try_fisheye_calibration(obj_points_list, img_points_list, image_size):
    """Attempt fisheye calibration with sanitized inputs"""
    print("\n=== Attempting Fisheye Calibration ===")

    N = len(obj_points_list)
    print(f"Using {N} images with {sum(len(p) for p in img_points_list)} total points")

    # Convert to fisheye-expected format
    objpoints = [pts.reshape(-1, 1, 3).astype(np.float64) for pts in obj_points_list]
    imgpoints = [pts.reshape(-1, 1, 2).astype(np.float64) for pts in img_points_list]

    # Initialize outputs
    K = np.eye(3, dtype=np.float64)
    D = np.zeros((4, 1), dtype=np.float64)

    # Start with reasonable initial guess based on sensor specs
    K[0, 0] = 400  # fx estimate
    K[1, 1] = 400  # fy estimate
    K[0, 2] = image_size[0] / 2  # cx
    K[1, 2] = image_size[1] / 2  # cy

    # Fisheye calibration flags
    flags = (cv2.fisheye.CALIB_RECOMPUTE_EXTRINSIC +
             cv2.fisheye.CALIB_FIX_SKEW +
             cv2.fisheye.CALIB_CHECK_COND)

    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-6)

    try:
        rms, K, D, rvecs, tvecs = cv2.fisheye.calibrate(
            objpoints,
            imgpoints,
            image_size,
            K,
            D,
            flags=flags,
            criteria=criteria
        )

        print(f"Fisheye RMS Error: {rms:.4f} pixels")
        print(f"K matrix:\n{K}")
        print(f"D coefficients: {D.flatten()}")

        # Sanity check focal length
        fx, fy = K[0, 0], K[1, 1]
        if fx < 100 or fx > 1000 or fy < 100 or fy > 1000:
            print(f"WARNING: Focal lengths ({fx:.1f}, {fy:.1f}) seem unreasonable for fisheye")
            return None, None, rms

        return K, D, rms

    except cv2.error as e:
        print(f"Fisheye calibration failed: {e}")
        return None, None, None

def try_rational_calibration(obj_points_list, img_points_list, image_size):
    """Attempt standard calibration with rational model (8 distortion coeffs)"""
    print("\n=== Attempting Rational Model Calibration ===")

    objpoints = [pts.astype(np.float32) for pts in obj_points_list]
    imgpoints = [pts.astype(np.float32) for pts in img_points_list]

    # Flags for rational model (handles wide-angle better)
    flags = (cv2.CALIB_RATIONAL_MODEL +
             cv2.CALIB_FIX_PRINCIPAL_POINT)

    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-6)

    try:
        rms, K, D, rvecs, tvecs = cv2.calibrateCamera(
            objpoints,
            imgpoints,
            image_size,
            None,
            None,
            flags=flags,
            criteria=criteria
        )

        print(f"Rational Model RMS Error: {rms:.4f} pixels")
        print(f"K matrix:\n{K}")
        print(f"D coefficients ({len(D.flatten())} params): {D.flatten()}")

        # Sanity check
        fx, fy = K[0, 0], K[1, 1]
        if fx < 100 or fx > 1000 or fy < 100 or fy > 1000:
            print(f"WARNING: Focal lengths ({fx:.1f}, {fy:.1f}) seem unreasonable")
            return None, None, rms

        return K, D, rms

    except cv2.error as e:
        print(f"Rational calibration failed: {e}")
        return None, None, None

def try_standard_calibration(obj_points_list, img_points_list, image_size):
    """Attempt standard calibration with 5 distortion coeffs + better constraints"""
    print("\n=== Attempting Standard Calibration (Constrained) ===")

    objpoints = [pts.astype(np.float32) for pts in obj_points_list]
    imgpoints = [pts.astype(np.float32) for pts in img_points_list]

    # Initial K guess based on sensor specs
    K_init = np.array([
        [400, 0, 320],
        [0, 400, 240],
        [0, 0, 1]
    ], dtype=np.float64)

    # Constrain focal length to reasonable range by fixing aspect ratio
    flags = (cv2.CALIB_FIX_ASPECT_RATIO +
             cv2.CALIB_FIX_PRINCIPAL_POINT +
             cv2.CALIB_USE_INTRINSIC_GUESS)

    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-6)

    try:
        rms, K, D, rvecs, tvecs = cv2.calibrateCamera(
            objpoints,
            imgpoints,
            image_size,
            K_init.copy(),
            None,
            flags=flags,
            criteria=criteria
        )

        print(f"Standard (Constrained) RMS Error: {rms:.4f} pixels")
        print(f"K matrix:\n{K}")
        print(f"D coefficients: {D.flatten()}")

        fx, fy = K[0, 0], K[1, 1]
        if fx < 100 or fx > 1000 or fy < 100 or fy > 1000:
            print(f"WARNING: Focal lengths ({fx:.1f}, {fy:.1f}) seem unreasonable")
            return None, None, rms

        return K, D, rms

    except cv2.error as e:
        print(f"Standard calibration failed: {e}")
        return None, None, None

def estimate_from_sensor_specs():
    """Estimate camera intrinsics from OV9281 sensor specifications"""
    print("\n=== Estimating from Sensor Specs ===")

    # OV9281 specs
    sensor_width_px = 1280
    sensor_height_px = 800
    pixel_size_mm = 0.003  # 3 microns
    focal_length_mm = 2.8

    # At native resolution
    fx_native = focal_length_mm / pixel_size_mm
    fy_native = fx_native  # Square pixels

    # Scale to 640x480
    scale_x = IMAGE_SIZE[0] / sensor_width_px
    scale_y = IMAGE_SIZE[1] / sensor_height_px

    fx = fx_native * scale_x
    fy = fy_native * scale_y
    cx = IMAGE_SIZE[0] / 2
    cy = IMAGE_SIZE[1] / 2

    K = np.array([
        [fx, 0, cx],
        [0, fy, cy],
        [0, 0, 1]
    ], dtype=np.float64)

    # For fisheye, use equidistant model coefficients (approximate)
    # These are rough estimates for a 127° FOV fisheye
    D = np.array([[-0.1], [0.01], [0.0], [0.0]], dtype=np.float64)

    print(f"Estimated from specs:")
    print(f"  Focal length: {focal_length_mm}mm")
    print(f"  Pixel size: {pixel_size_mm*1000}µm")
    print(f"  fx at 640x480: {fx:.1f} px")
    print(f"  fy at 640x480: {fy:.1f} px")
    print(f"K matrix:\n{K}")

    return K, D

def main():
    print("=" * 60)
    print("Fisheye Camera Recalibration")
    print("=" * 60)

    # Setup ArUco detector
    aruco_dict = cv2.aruco.getPredefinedDictionary(ARUCO_DICT)
    aruco_params = cv2.aruco.DetectorParameters()
    detector = cv2.aruco.ArucoDetector(aruco_dict, aruco_params)

    # Object points for the marker
    obj_pts_single = get_aruco_object_points(MARKER_SIZE_MM)

    # Collect points from all images
    image_files = sorted(glob.glob(os.path.join(IMAGE_DIR, "*.png")))
    print(f"\nFound {len(image_files)} images in {IMAGE_DIR}")

    obj_points_list = []
    img_points_list = []
    valid_images = []

    for img_path in image_files:
        corners, ids, img = detect_aruco_corners(img_path, aruco_dict, detector)

        if corners is not None and len(corners) > 0:
            # Take first marker's corners
            img_pts = corners[0].reshape(-1, 2)
            obj_points_list.append(obj_pts_single.copy())
            img_points_list.append(img_pts)
            valid_images.append(os.path.basename(img_path))

    print(f"Successfully detected markers in {len(valid_images)}/{len(image_files)} images")

    if len(obj_points_list) < 5:
        print("ERROR: Need at least 5 valid images for calibration")
        return

    # Print point distribution
    all_pts = np.vstack(img_points_list)
    print(f"\nPoint distribution in image:")
    print(f"  X range: {all_pts[:, 0].min():.0f} - {all_pts[:, 0].max():.0f} px")
    print(f"  Y range: {all_pts[:, 1].min():.0f} - {all_pts[:, 1].max():.0f} px")
    print(f"  Center coverage: {'Good' if all_pts[:, 0].std() > 100 else 'Poor'}")

    # Try different calibration approaches
    results = []

    # 1. Fisheye model
    K, D, rms = try_fisheye_calibration(obj_points_list, img_points_list, IMAGE_SIZE)
    if K is not None:
        results.append(('fisheye', K, D, rms))

    # 2. Rational model (8 coeffs)
    K, D, rms = try_rational_calibration(obj_points_list, img_points_list, IMAGE_SIZE)
    if K is not None:
        results.append(('rational', K, D, rms))

    # 3. Standard with constraints
    K, D, rms = try_standard_calibration(obj_points_list, img_points_list, IMAGE_SIZE)
    if K is not None:
        results.append(('standard_constrained', K, D, rms))

    # 4. Sensor spec estimate (always works)
    K_est, D_est = estimate_from_sensor_specs()
    results.append(('sensor_estimate', K_est, D_est, None))

    # Pick best result
    print("\n" + "=" * 60)
    print("RESULTS SUMMARY")
    print("=" * 60)

    best = None
    best_rms = float('inf')

    for name, K, D, rms in results:
        fx = K[0, 0]
        rms_str = f"{rms:.4f}" if rms else "N/A"
        status = "✓" if (200 < fx < 600) else "✗ (fx out of range)"
        print(f"\n{name}:")
        print(f"  fx={fx:.1f}, fy={K[1, 1]:.1f}, RMS={rms_str} {status}")

        if rms and rms < best_rms and 200 < fx < 600:
            best = (name, K, D)
            best_rms = rms

    # If no calibration worked well, use sensor estimate
    if best is None:
        print("\nNo calibration produced reasonable results.")
        print("Using sensor spec estimate (may have distortion errors at edges)")
        best = ('sensor_estimate', K_est, D_est)

    name, K, D = best
    print(f"\n>>> Selected: {name}")
    print(f"K matrix:\n{K}")
    print(f"D coefficients: {D.flatten()}")

    # Save result
    output_file = os.path.join(OUTPUT_DIR, "camera_intrinsics_recalibrated.npz")
    np.savez(output_file,
             K=K,
             D=D,
             calibration_method=name,
             image_size=IMAGE_SIZE)

    print(f"\n✓ Saved to: {output_file}")

    # Also save a backup of the questionable old calibration
    old_file = os.path.join(OUTPUT_DIR, "camera_intrinsics_standard.npz")
    if os.path.exists(old_file):
        backup = os.path.join(OUTPUT_DIR, "camera_intrinsics_standard_backup.npz")
        if not os.path.exists(backup):
            import shutil
            shutil.copy(old_file, backup)
            print(f"✓ Backed up old calibration to: {backup}")

if __name__ == "__main__":
    main()
