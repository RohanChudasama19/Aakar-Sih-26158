"""Download Matt1up/drone-building-scans (shingle-roof, CC BY 4.0) oblique+nadir frames
and package them into an AAKAR-ready MP4 + synced GPS CSV + flight.json dataset.

Raw ~11 MB DJI JPEGs are resized in memory/temp and deleted after video encoding so
C: free disk space stays well above AAKAR's 15 GB preflight check.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import io
import json
import math
import shutil
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ExifTags

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app import schemas  # noqa: E402

HF_BASE = "https://huggingface.co/datasets/Matt1up/drone-building-scans/resolve/main"


def _dms_to_deg(dms: Any, ref: str) -> float:
    deg = float(dms[0]) + float(dms[1]) / 60.0 + float(dms[2]) / 3600.0
    if ref in ("S", "W"):
        deg = -deg
    return deg


def _extract_gps_from_jpeg_bytes(raw_bytes: bytes) -> tuple[float, float, float]:
    with Image.open(io.BytesIO(raw_bytes)) as im:
        exif = im.getexif()
        gps_ifd = exif.get_ifd(0x8825) if exif else {}
        if not gps_ifd:
            raise ValueError("Missing GPS EXIF IFD")
        tags = {ExifTags.GPSTAGS.get(k, k): v for k, v in gps_ifd.items()}
        lat = _dms_to_deg(tags["GPSLatitude"], str(tags.get("GPSLatitudeRef", "N")))
        lon = _dms_to_deg(tags["GPSLongitude"], str(tags.get("GPSLongitudeRef", "E")))
        alt = float(tags.get("GPSAltitude", 288.0))
        if tags.get("GPSAltitudeRef", 0) in (1, b"\x01"):
            alt = -alt
        return lat, lon, alt


def _select_and_order_frames(max_nadir: int = 36) -> list[str]:
    url = f"{HF_BASE}/shingle-roof/poses/colmap/images.txt"
    img_txt = urllib.request.urlopen(url, timeout=20).read().decode("utf-8", "ignore")
    poses: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for line in img_txt.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "DJI_" not in s:
            continue
        p = s.split()
        qw, qx, qy, qz = map(float, p[1:5])
        tx, ty, tz = map(float, p[5:8])
        R = np.array(
            [
                [1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
                [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
                [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)],
            ],
            dtype=float,
        )
        C = -R.T @ np.array([tx, ty, tz], dtype=float)
        poses[p[9]] = (C, R[2])

    obl2 = sorted([k for k in poses if 315 <= int(k.split("_")[2]) <= 405 and poses[k][1][2] <= -0.18])
    obl1 = sorted([k for k in poses if 166 <= int(k.split("_")[2]) <= 206 and poses[k][1][2] <= -0.18])
    nadir_all = sorted([k for k in poses if 1 <= int(k.split("_")[2]) <= 138 and poses[k][1][2] < -0.8])
    step = max(1, len(nadir_all) // max(1, max_nadir))
    nadir = nadir_all[::step][:max_nadir]

    pool = obl2 + obl1 + nadir
    # Greedy nearest-neighbor + 2-opt tour minimizing spatial + viewing-angle jumps
    remaining = list(pool)
    ordered = [remaining.pop(0)]
    while remaining:
        c_cur, f_cur = poses[ordered[-1]]
        best_i = min(
            range(len(remaining)),
            key=lambda i: float(np.linalg.norm(poses[remaining[i]][0] - c_cur))
            + 8.0 * (1.0 - float(np.dot(poses[remaining[i]][1], f_cur))),
        )
        ordered.append(remaining.pop(best_i))

    def cost(a: str, b: str) -> float:
        ca, fa = poses[a]
        cb, fb = poses[b]
        return float(np.linalg.norm(ca - cb)) + 8.0 * (1.0 - float(np.dot(fa, fb)))

    n = len(ordered)
    for _ in range(3):
        improved = False
        for i in range(1, n - 2):
            for j in range(i + 2, n - 1):
                before = cost(ordered[i - 1], ordered[i]) + cost(ordered[j], ordered[j + 1])
                after = cost(ordered[i - 1], ordered[j]) + cost(ordered[i], ordered[j + 1])
                if after + 1e-6 < before:
                    ordered[i : j + 1] = reversed(ordered[i : j + 1])
                    improved = True
        if not improved:
            break
    return ordered


def _download_one(args: tuple[int, str, Path, int, int]) -> tuple[int, str, Path, tuple[float, float, float]]:
    idx, fname, cache_dir, out_w, out_h = args
    cache_path = cache_dir / f"{idx:04d}_{fname}"
    gps_cache = cache_dir / f"{idx:04d}_{fname}.json"
    if cache_path.exists() and gps_cache.exists():
        gps = tuple(json.loads(gps_cache.read_text(encoding="utf-8")))
        return idx, fname, cache_path, gps  # type: ignore[return-value]

    url = f"{HF_BASE}/shingle-roof/images/{fname}"
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            raw = urllib.request.urlopen(url, timeout=60).read()
            gps = _extract_gps_from_jpeg_bytes(raw)
            arr = np.frombuffer(raw, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError(f"Failed decoding {fname}")
            if (img.shape[1], img.shape[0]) != (out_w, out_h):
                img = cv2.resize(img, (out_w, out_h), interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(cache_path), img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
            gps_cache.write_text(json.dumps(list(gps)), encoding="utf-8")
            return idx, fname, cache_path, gps
        except Exception as exc:
            last_err = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed downloading {fname}: {last_err}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Download and package shingle-roof oblique+nadir house dataset.")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "data" / "shingle_roof_building")
    parser.add_argument("--width", type=int, default=1600)
    parser.add_argument("--height", type=int, default=1200)
    parser.add_argument("--fps", type=float, default=5.0)
    parser.add_argument("--max-nadir", type=int, default=36)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()

    out_dir: Path = args.out
    cache_dir = REPO_ROOT / "workspace" / "_shingle_cache"
    free_gb = shutil.disk_usage(REPO_ROOT).free / (1024 ** 3)
    if free_gb < 17.0:
        raise RuntimeError(f"Only {free_gb:.1f} GB free; keep >= 17 GB free before downloading.")

    ordered = _select_and_order_frames(max_nadir=args.max_nadir)
    print(f"Selected {len(ordered)} oblique+nadir frames. Downloading resized cache to {cache_dir}...", flush=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    tasks = [(i, name, cache_dir, args.width, args.height) for i, name in enumerate(ordered)]
    results: list[tuple[int, str, Path, tuple[float, float, float]]] = []
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for done_cnt, item in enumerate(pool.map(_download_one, tasks), 1):
            results.append(item)
            if done_cnt % 15 == 0 or done_cnt == len(tasks):
                print(f"Downloaded {done_cnt}/{len(tasks)} frames ({time.time() - t0:.1f}s)...", flush=True)

    results.sort(key=lambda x: x[0])
    out_dir.mkdir(parents=True, exist_ok=True)
    video_name = "shingle_roof_video.mp4"
    video_path = out_dir / video_name
    writer = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"mp4v"), args.fps, (args.width, args.height))
    if not writer.isOpened():
        raise RuntimeError(f"Could not open VideoWriter at {video_path}")

    for _, _, p, _ in results:
        frame = cv2.imread(str(p))
        writer.write(frame)
    writer.release()

    probe = cv2.VideoCapture(str(video_path))
    actual_fps = float(probe.get(cv2.CAP_PROP_FPS) or args.fps)
    actual_frames = int(probe.get(cv2.CAP_PROP_FRAME_COUNT) or len(results))
    actual_w = int(probe.get(cv2.CAP_PROP_FRAME_WIDTH) or args.width)
    actual_h = int(probe.get(cv2.CAP_PROP_FRAME_HEIGHT) or args.height)
    probe.release()

    usable = min(actual_frames, len(results))
    dur_sec = usable / actual_fps
    start_dt = datetime(2026, 8, 16, 17, 31, 26, tzinfo=timezone.utc)
    end_dt = start_dt + timedelta(seconds=dur_sec)

    gps_path = out_dir / "gps.csv"
    with gps_path.open("w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh)
        wr.writerow(["timestamp_utc", "frame", "latitude", "longitude", "altitude_m"])
        for i in range(usable):
            lat, lon, alt = results[i][3]
            ts = (start_dt + timedelta(seconds=i / actual_fps)).isoformat().replace("+00:00", "Z")
            wr.writerow([ts, i, f"{lat:.9f}", f"{lon:.9f}", f"{alt:.4f}"])

    scale_x = actual_w / 4096.0
    scale_y = actual_h / 3072.0
    fx = 2780.0 * scale_x
    fy = 2780.0 * scale_y
    home_lat, home_lon, home_alt = results[0][3]
    flight_meta = {
        "mission_name": "Shingle-Roof Building (DJI Oblique+Nadir)",
        "drone_model": "DJI FC9313",
        "camera_sensor": "8.7mm f/1.8 4096x3072",
        "video_file": video_name,
        "video_resolution": f"{actual_w}x{actual_h}",
        "video_fps": actual_fps,
        "video_duration_sec": dur_sec,
        "home_point": {"latitude": home_lat, "longitude": home_lon, "altitude_m": home_alt},
        "start_time_utc": start_dt.isoformat().replace("+00:00", "Z"),
        "end_time_utc": end_dt.isoformat().replace("+00:00", "Z"),
        "camera_intrinsics": {
            "camera_model": "PINHOLE",
            "image_width_px": actual_w,
            "image_height_px": actual_h,
            "fx": fx,
            "fy": fy,
            "cx": actual_w / 2.0,
            "cy": actual_h / 2.0,
            "distortion": [],
        },
    }
    flight_path = out_dir / "flight.json"
    flight_path.write_text(json.dumps(flight_meta, indent=2), encoding="utf-8")

    # Clean temporary resized cache now that MP4 is built
    shutil.rmtree(cache_dir, ignore_errors=True)

    meta_ok = schemas.metadata(flight_path)
    gps_ok = schemas.telemetry(gps_path)
    cam_ok = schemas.intrinsics(meta_ok, actual_w, actual_h)
    summary = {
        "out_dir": str(out_dir),
        "video_path": str(video_path),
        "gps_path": str(gps_path),
        "flight_path": str(flight_path),
        "resolution": f"{actual_w}x{actual_h}",
        "fps": actual_fps,
        "frames": usable,
        "duration_sec": round(dur_sec, 2),
        "video_size_mb": round(video_path.stat().st_size / (1024 ** 2), 2),
        "gps_rows": len(gps_ok),
        "camera_model": cam_ok.model_type.value,
        "free_gb": round(shutil.disk_usage(REPO_ROOT).free / (1024 ** 3), 2),
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
