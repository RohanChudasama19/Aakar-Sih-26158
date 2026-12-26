"""Download an optional Depth Anything V2 Small ONNX model for occluded-surface depth inference.

The downloaded weights are stored under `models/depth/model.onnx` (git-ignored via `*.onnx`).
AAKAR keeps learned monocular depth outputs cleanly separated from measured MVS geometry
inside `inferred_depth_regions.npz` and `inferred_depth_preview.ply`.
"""

from __future__ import annotations

import argparse
import hashlib
import urllib.request
from pathlib import Path

DEFAULT_URL = "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx"
DEFAULT_DEST = Path("models/depth/model.onnx")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check_model(dest: Path) -> bool:
    if not dest.exists():
        print(f"MISSING: {dest} (run without --check to download)")
        return False
    size_mb = dest.stat().st_size / (1024 * 1024)
    print(f"FOUND: {dest} ({size_mb:.2f} MB) sha256={sha256_file(dest)[:16]}...")
    return True


def download_model(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".onnx.part")
    print(f"Downloading Depth Anything V2 Small ONNX from:\n  {url}\nto:\n  {dest}")
    req = urllib.request.Request(url, headers={"User-Agent": "AAKAR-Depth-Setup"})
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
        total = 0
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            total += len(chunk)
    if total < 1024 * 1024:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Downloaded file too small ({total} bytes); aborting.")
    tmp.replace(dest)
    size_mb = dest.stat().st_size / (1024 * 1024)
    print(f"OK: saved {dest} ({size_mb:.2f} MB) sha256={sha256_file(dest)[:16]}...")
    print('Usage: set options={"enable_depth_completion": true, "depth_mode": "relative_inverse"}')
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description="Download optional Depth Anything V2 Small ONNX weights.")
    parser.add_argument("--url", default=DEFAULT_URL, help="ONNX model URL")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="Destination path")
    parser.add_argument("--check", action="store_true", help="Only check whether model file already exists")
    args = parser.parse_args()

    if args.check:
        return 0 if check_model(args.dest) else 1
    download_model(args.url, args.dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
