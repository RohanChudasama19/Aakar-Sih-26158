"""Generate a 10-minute (600s) drone benchmark dataset compatible with AAKAR.

Default mode builds a smooth, loop-continuous 1080p MP4 + time-synced GPS CSV +
flight.json from an existing real clip (data/hampi_video.mp4 + data/hampi_gps.csv +
data/flight.json) via forward/reverse ping-pong traversal so consecutive frames always
maintain smooth overlap and true geometric-GPS consistency without jump cuts.

Usage:
    python scripts/benchmarks/generate_10min_benchmark.py
    python scripts/benchmarks/generate_10min_benchmark.py --duration-sec 600 --out data/benchmark_10min
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app import schemas  # noqa: E402


def _ping_pong_indices(src_count: int, target_count: int) -> list[int]:
    """Build a continuous forward/reverse index sequence of length `target_count`."""
    if src_count <= 0:
        raise ValueError("Source video has zero frames.")
    if src_count == 1:
        return [0] * target_count
    cycle = list(range(src_count)) + list(range(src_count - 2, 0, -1))
    out: list[int] = []
    while len(out) < target_count:
        remaining = target_count - len(out)
        out.extend(cycle[:remaining])
    return out


def _load_source_gps(gps_path: Path, src_count: int) -> list[tuple[float, float, float]]:
    """Read (lat, lon, alt) per source frame from CSV, resampling if lengths differ."""
    df = pd.read_csv(gps_path)
    lat_col = "latitude" if "latitude" in df.columns else "lat"
    lon_col = "longitude" if "longitude" in df.columns else "lon"
    alt_col = "altitude_m" if "altitude_m" in df.columns else "altitude"
    lats = df[lat_col].to_numpy(dtype=float)
    lons = df[lon_col].to_numpy(dtype=float)
    alts = df[alt_col].to_numpy(dtype=float)
    if len(df) != src_count:
        src_x = np.linspace(0.0, 1.0, len(df))
        dst_x = np.linspace(0.0, 1.0, src_count)
        lats = np.interp(dst_x, src_x, lats)
        lons = np.interp(dst_x, src_x, lons)
        alts = np.interp(dst_x, src_x, alts)
    return list(zip(lats.tolist(), lons.tolist(), alts.tolist()))


def generate_benchmark(
    source_video: Path,
    source_gps: Path,
    source_flight: Path,
    out_dir: Path,
    duration_sec: float = 600.0,
    target_fps: float | None = None,
    max_width: int = 0,
    mission_name: str = "Hampi 10-Min Benchmark",
    jpeg_cache_quality: int = 96,
) -> dict[str, Any]:
    """Generate a 10-minute benchmark dataset and verify AAKAR schema compliance."""
    if not source_video.exists():
        raise FileNotFoundError(f"Source video not found: {source_video}")
    if not source_gps.exists():
        raise FileNotFoundError(f"Source GPS CSV not found: {source_gps}")
    if not source_flight.exists():
        raise FileNotFoundError(f"Source flight.json not found: {source_flight}")

    free_gb = shutil.disk_usage(out_dir.parent if not out_dir.exists() else out_dir).free / (1024 ** 3)
    if free_gb < 16.5:
        raise RuntimeError(
            f"Only {free_gb:.1f} GB free on drive; keep >= 16.5 GB free so AAKAR's 15 GB preflight passes."
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(source_video))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open source video: {source_video}")

    src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = float(target_fps) if target_fps and target_fps > 0 else src_fps

    if max_width > 0 and src_w > max_width:
        scale = max_width / float(src_w)
        out_w = max(2, int(round(src_w * scale)) // 2 * 2)
        out_h = max(2, int(round(src_h * scale)) // 2 * 2)
    else:
        out_w, out_h = src_w, src_h

    # Cache source frames in RAM as high-quality JPEGs to avoid multi-GB uncompressed RAM usage.
    cached_jpegs: list[bytes] = []
    encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), int(jpeg_cache_quality)]
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if (out_w, out_h) != (src_w, src_h):
            frame = cv2.resize(frame, (out_w, out_h), interpolation=cv2.INTER_AREA)
        ok_enc, buf = cv2.imencode(".jpg", frame, encode_params)
        if not ok_enc:
            raise RuntimeError("Failed to JPEG-cache source frame.")
        cached_jpegs.append(buf.tobytes())
    cap.release()

    src_count = len(cached_jpegs)
    if src_count < 30:
        raise RuntimeError(f"Source video too short ({src_count} frames).")

    gps_lut = _load_source_gps(source_gps, src_count)
    target_count = int(math.ceil(duration_sec * fps))
    indices = _ping_pong_indices(src_count, target_count)

    video_filename = "benchmark_10min_video.mp4"
    video_out = out_dir / video_filename
    writer = cv2.VideoWriter(
        str(video_out),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        (out_w, out_h),
    )
    if not writer.isOpened():
        raise RuntimeError(f"Failed to open VideoWriter at {video_out}")

    t0 = time.time()
    for step, idx in enumerate(indices):
        arr = np.frombuffer(cached_jpegs[idx], dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        writer.write(frame)
        if (step + 1) % 3000 == 0 or step + 1 == target_count:
            elapsed = time.time() - t0
            print(f"Encoded {step + 1}/{target_count} frames ({elapsed:.1f}s)...", flush=True)
    writer.release()

    # Probe written MP4 so metadata and GPS align cleanly with container FPS and frame count.
    probe = cv2.VideoCapture(str(video_out))
    if not probe.isOpened():
        raise RuntimeError(f"Written video could not be re-opened: {video_out}")
    actual_fps = float(probe.get(cv2.CAP_PROP_FPS) or fps)
    actual_frames = int(probe.get(cv2.CAP_PROP_FRAME_COUNT) or len(indices))
    actual_w = int(probe.get(cv2.CAP_PROP_FRAME_WIDTH) or out_w)
    actual_h = int(probe.get(cv2.CAP_PROP_FRAME_HEIGHT) or out_h)
    probe.release()

    usable_frames = min(actual_frames, len(indices))
    actual_duration_sec = usable_frames / actual_fps
    start_dt = datetime(2026, 9, 29, 10, 0, 0, tzinfo=timezone.utc)
    end_dt = start_dt + timedelta(seconds=actual_duration_sec)

    gps_out = out_dir / "gps.csv"
    with gps_out.open("w", newline="", encoding="utf-8") as handle:
        wr = csv.writer(handle)
        wr.writerow(["timestamp_utc", "frame", "latitude", "longitude", "altitude_m"])
        for frame_idx in range(usable_frames):
            lat, lon, alt = gps_lut[indices[frame_idx]]
            ts = (start_dt + timedelta(seconds=frame_idx / actual_fps)).isoformat().replace("+00:00", "Z")
            wr.writerow([ts, frame_idx, f"{lat:.9f}", f"{lon:.9f}", f"{alt:.4f}"])

    src_meta = json.loads(source_flight.read_text(encoding="utf-8"))
    intrinsics = dict(src_meta.get("camera_intrinsics") or {})
    if intrinsics and (actual_w, actual_h) != (src_w, src_h):
        scale_x = actual_w / float(src_w)
        scale_y = actual_h / float(src_h)
        for key in ("fx", "cx"):
            if key in intrinsics:
                intrinsics[key] = float(intrinsics[key]) * scale_x
        for key in ("fy", "cy"):
            if key in intrinsics:
                intrinsics[key] = float(intrinsics[key]) * scale_y
        if "image_width_px" in intrinsics:
            intrinsics["image_width_px"] = actual_w
        if "image_height_px" in intrinsics:
            intrinsics["image_height_px"] = actual_h

    flight_meta = {
        "mission_name": mission_name,
        "drone_model": src_meta.get("drone_model", "DJI Mavic Pro"),
        "camera_sensor": src_meta.get("camera_sensor", "CMOS"),
        "video_file": video_filename,
        "video_resolution": f"{actual_w}x{actual_h}",
        "video_fps": actual_fps,
        "video_duration_sec": actual_duration_sec,
        "home_point": src_meta["home_point"],
        "start_time_utc": start_dt.isoformat().replace("+00:00", "Z"),
        "end_time_utc": end_dt.isoformat().replace("+00:00", "Z"),
        "camera_intrinsics": intrinsics,
    }
    flight_out = out_dir / "flight.json"
    flight_out.write_text(json.dumps(flight_meta, indent=2), encoding="utf-8")

    # Validate using AAKAR schemas and sync tolerances from runner.py.
    loaded_meta = schemas.metadata(flight_out)
    loaded_gps = schemas.telemetry(gps_out)
    start_utc = datetime.fromisoformat(loaded_meta["start_time_utc"].replace("Z", "+00:00")).timestamp()
    sync_tol = max(0.25, 2.0 / actual_fps)
    max_sync_err = max(
        abs(row["time"] - start_utc - row["frame"] / actual_fps) for row in loaded_gps
    )
    if max_sync_err > sync_tol:
        raise RuntimeError(f"GPS/video sync mismatch {max_sync_err:.4f}s > {sync_tol:.4f}s")

    return {
        "out_dir": str(out_dir),
        "video_path": str(video_out),
        "gps_path": str(gps_out),
        "flight_path": str(flight_out),
        "resolution": f"{actual_w}x{actual_h}",
        "fps": actual_fps,
        "frames": usable_frames,
        "duration_sec": round(actual_duration_sec, 2),
        "video_size_mb": round(video_out.stat().st_size / (1024 ** 2), 2),
        "gps_rows": len(loaded_gps),
        "max_sync_error_sec": round(max_sync_err, 6),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a 10-minute AAKAR benchmark dataset.")
    parser.add_argument("--source-video", type=Path, default=REPO_ROOT / "data" / "hampi_video.mp4")
    parser.add_argument("--source-gps", type=Path, default=REPO_ROOT / "data" / "hampi_gps.csv")
    parser.add_argument("--source-flight", type=Path, default=REPO_ROOT / "data" / "flight.json")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "data" / "benchmark_10min")
    parser.add_argument("--duration-sec", type=float, default=600.0)
    parser.add_argument("--fps", type=float, default=None, help="Optional target FPS override.")
    parser.add_argument("--max-width", type=int, default=0, help="Optional downscale max width (0 keeps native).")
    parser.add_argument("--mission-name", type=str, default="Hampi 10-Min Benchmark")
    args = parser.parse_args()

    summary = generate_benchmark(
        source_video=args.source_video,
        source_gps=args.source_gps,
        source_flight=args.source_flight,
        out_dir=args.out,
        duration_sec=args.duration_sec,
        target_fps=args.fps,
        max_width=args.max_width,
        mission_name=args.mission_name,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
