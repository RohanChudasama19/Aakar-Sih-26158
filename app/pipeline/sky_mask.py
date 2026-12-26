"""Connected-to-top overcast sky masking and neutralization helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}


def is_nadir_frame(meta: dict[str, Any] | None) -> bool:
    """Return True if frame metadata indicates a near-nadir camera view."""
    if not meta:
        return False
    if meta.get("is_nadir"):
        return True
    for key in ("gimbal_pitch", "pitch_deg", "camera_pitch"):
        val = meta.get(key)
        if val is not None:
            try:
                if abs(float(val) + 90.0) < 25.0:
                    return True
            except (TypeError, ValueError):
                pass
    return False


def detect_sky_mask(
    bgr: np.ndarray,
    *,
    v_min: int = 175,
    s_max: int = 48,
    grad_max: float = 38.0,
    top_margin_px: int = 8,
    min_area_fraction: float = 0.005,
) -> np.ndarray:
    """Detect connected-to-top bright, desaturated, low-gradient overcast sky.

    Returns a uint8 mask where 255 = keep (foreground) and 0 = sky.
    Centered bright surfaces (stone, concrete, roofs) that do not touch the top
    border remain 255.
    """
    if bgr.ndim != 3 or bgr.shape[0] == 0 or bgr.shape[1] == 0:
        raise ValueError("Expected a non-empty HxWx3 BGR image.")

    h, w = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    grad = cv2.magnitude(gx, gy)

    candidate = ((hsv[:, :, 2] >= v_min) & (hsv[:, :, 1] <= s_max) & (grad <= grad_max)).astype(np.uint8)
    if not np.any(candidate):
        return np.full((h, w), 255, dtype=np.uint8)

    open_kernel = np.ones((5, 5), dtype=np.uint8)
    candidate = cv2.morphologyEx(candidate, cv2.MORPH_OPEN, open_kernel).astype(np.uint8)

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(candidate, connectivity=8)
    min_pixels = max(1, int(round(h * w * min_area_fraction)))
    sky = np.zeros((h, w), dtype=np.uint8)

    for label_idx in range(1, num_labels):
        top_y = int(stats[label_idx, cv2.CC_STAT_TOP])
        area = int(stats[label_idx, cv2.CC_STAT_AREA])
        if top_y < top_margin_px and area >= min_pixels:
            sky[labels == label_idx] = 255

    if np.any(sky):
        dilate_kernel = np.ones((5, 5), dtype=np.uint8)
        sky = cv2.dilate(sky, dilate_kernel, iterations=1).astype(np.uint8)

    return (255 - sky).astype(np.uint8)


def apply_sky_neutralization(
    bgr: np.ndarray,
    mask: np.ndarray,
    fill_bgr: tuple[int, int, int] = (106, 102, 98),
) -> np.ndarray:
    """Replace masked sky pixels (mask == 0) with a neutral tone to avoid white halos."""
    out = bgr.copy()
    sky_pixels = mask == 0
    if np.any(sky_pixels):
        out[sky_pixels] = np.array(fill_bgr, dtype=np.uint8)
    return out


def generate_sky_masks(
    frames_dir: Path,
    out_dir: Path,
    frames_meta: list[dict[str, Any]] | None = None,
    *,
    v_min: int = 175,
    s_max: int = 48,
    grad_max: float = 38.0,
) -> dict[str, Any]:
    """Generate COLMAP-compatible `<image_name>.png` sky masks for frames in `frames_dir`.

    If a dynamic mask already exists at `out_dir / f"{img.name}.png"`, it is intersected
    (bitwise AND) with the sky mask so dynamic object masking is preserved.
    """
    frames_dir = Path(frames_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    meta_by_name: dict[str, dict[str, Any]] = {}
    if frames_meta:
        for entry in frames_meta:
            name = entry.get("name")
            if isinstance(name, str):
                meta_by_name[name] = entry

    images = sorted(p for p in frames_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS)
    masked_frames = 0
    skipped_nadir = 0
    sky_fractions: list[float] = []

    for img_path in images:
        mask_path = out_dir / f"{img_path.name}.png"
        meta = meta_by_name.get(img_path.name)

        if is_nadir_frame(meta):
            skipped_nadir += 1
            if not mask_path.exists():
                bgr = cv2.imread(str(img_path))
                if bgr is not None:
                    cv2.imwrite(str(mask_path), np.full(bgr.shape[:2], 255, dtype=np.uint8))
            sky_fractions.append(0.0)
            continue

        bgr = cv2.imread(str(img_path))
        if bgr is None:
            continue

        sky_keep = detect_sky_mask(bgr, v_min=v_min, s_max=s_max, grad_max=grad_max)
        sky_frac = float(np.mean(sky_keep == 0))
        sky_fractions.append(sky_frac)
        if sky_frac > 0.0:
            masked_frames += 1

        if mask_path.exists():
            existing = cv2.imread(str(mask_path), cv2.IMREAD_GRAYSCALE)
            if existing is not None and existing.shape == sky_keep.shape:
                sky_keep = cv2.bitwise_and(existing, sky_keep)

        cv2.imwrite(str(mask_path), sky_keep)

    return {
        "enabled": True,
        "frames_processed": len(images),
        "frames_with_sky_masked": masked_frames,
        "nadir_frames_skipped": skipped_nadir,
        "mean_sky_fraction": float(np.mean(sky_fractions)) if sky_fractions else 0.0,
    }
