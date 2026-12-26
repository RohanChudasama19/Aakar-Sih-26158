"""Exact +Z-up camera auto-leveling for relative (non-georeferenced) reconstructions."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial.transform import Rotation


def _rodrigues_align(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """Return a 3x3 proper rotation matrix R such that R @ src == dst."""
    u = np.asarray(src, dtype=np.float64)
    v = np.asarray(dst, dtype=np.float64)
    u = u / np.linalg.norm(u)
    v = v / np.linalg.norm(v)

    dot = float(np.clip(np.dot(u, v), -1.0, 1.0))
    if dot >= 1.0 - 1e-12:
        return np.eye(3, dtype=np.float64)

    if dot <= -1.0 + 1e-12:
        ref = np.array([1.0, 0.0, 0.0], dtype=np.float64)
        if abs(np.dot(u, ref)) > 0.9:
            ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        axis = np.cross(u, ref)
        axis = axis / np.linalg.norm(axis)
        return Rotation.from_rotvec(np.pi * axis).as_matrix()

    cross = np.cross(u, v)
    skew = np.array(
        [
            [0.0, -cross[2], cross[1]],
            [cross[2], 0.0, -cross[0]],
            [-cross[1], cross[0], 0.0],
        ],
        dtype=np.float64,
    )
    return np.eye(3, dtype=np.float64) + skew + (skew @ skew) * (1.0 / (1.0 + dot))


def compute_leveling_rotation(
    poses: dict[Any, np.ndarray],
    target_up: tuple[float, float, float] = (0.0, 0.0, 1.0),
    *,
    nadir_cos_threshold: float = 0.7,
) -> tuple[np.ndarray, float, np.ndarray, int]:
    """Compute a Rodrigues rotation aligning mean non-nadir camera-up to `target_up`.

    Expects world-to-camera 3x4 pose matrices `[R_cam | t_cam]` in COLMAP convention
    (camera +Z forward, -Y up in world coordinates).

    Returns `(R_level, angle_deg, mean_up, non_nadir_count)`.
    """
    target = np.asarray(target_up, dtype=np.float64)
    target = target / np.linalg.norm(target)

    if not poses:
        return np.eye(3, dtype=np.float64), 0.0, target.copy(), 0

    ups: list[np.ndarray] = []
    fwds: list[np.ndarray] = []
    for p in poses.values():
        arr = np.asarray(p, dtype=np.float64)
        r_cam = arr[:3, :3]
        ups.append(r_cam.T @ np.array([0.0, -1.0, 0.0], dtype=np.float64))
        fwds.append(r_cam.T @ np.array([0.0, 0.0, 1.0], dtype=np.float64))

    ups_arr = np.vstack(ups)
    fwds_arr = np.vstack(fwds)

    init_up = np.mean(ups_arr, axis=0)
    init_norm = float(np.linalg.norm(init_up))
    if init_norm < 1e-8:
        return np.eye(3, dtype=np.float64), 0.0, target.copy(), 0
    init_up = init_up / init_norm

    non_nadir_mask = np.abs(fwds_arr @ init_up) < nadir_cos_threshold
    non_nadir_count = int(np.sum(non_nadir_mask))
    if non_nadir_count < 3:
        return np.eye(3, dtype=np.float64), 0.0, init_up, non_nadir_count

    mean_up = np.mean(ups_arr[non_nadir_mask], axis=0)
    mean_norm = float(np.linalg.norm(mean_up))
    if mean_norm < 1e-8:
        return np.eye(3, dtype=np.float64), 0.0, target.copy(), non_nadir_count
    mean_up = mean_up / mean_norm

    r_lvl = _rodrigues_align(mean_up, target)
    angle_deg = float(np.degrees(np.arccos(np.clip(np.dot(mean_up, target), -1.0, 1.0))))
    return r_lvl, angle_deg, mean_up, non_nadir_count


def transform_colmap_txt(src_dir: Path, dst_dir: Path, r_lvl: np.ndarray, t_lvl: np.ndarray) -> None:
    """Apply rigid transform `X' = r_lvl @ X + t_lvl` to a COLMAP TXT sparse model."""
    src_dir = Path(src_dir)
    dst_dir = Path(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)

    r_lvl = np.asarray(r_lvl, dtype=np.float64)
    t_lvl = np.asarray(t_lvl, dtype=np.float64)

    cameras_src = src_dir / "cameras.txt"
    if cameras_src.exists():
        shutil.copy2(str(cameras_src), str(dst_dir / "cameras.txt"))

    images_src = src_dir / "images.txt"
    if images_src.exists():
        out_lines: list[str] = []
        raw_lines = images_src.read_text(encoding="utf-8").splitlines()
        idx = 0
        while idx < len(raw_lines):
            line = raw_lines[idx]
            idx += 1
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                out_lines.append(line)
                continue
            vals = stripped.split()
            if len(vals) >= 10:
                qw, qx, qy, qz = map(float, vals[1:5])
                t_cam = np.array(list(map(float, vals[5:8])), dtype=np.float64)
                r_cam = Rotation.from_quat([qx, qy, qz, qw]).as_matrix()
                r_new = r_cam @ r_lvl.T
                t_new = t_cam - r_new @ t_lvl
                nx, ny, nz, nw = Rotation.from_matrix(r_new).as_quat()
                vals[1:5] = [f"{nw:.10f}", f"{nx:.10f}", f"{ny:.10f}", f"{nz:.10f}"]
                vals[5:8] = [f"{t_new[0]:.10f}", f"{t_new[1]:.10f}", f"{t_new[2]:.10f}"]
                out_lines.append(" ".join(vals))
            else:
                out_lines.append(line)
            if idx < len(raw_lines):
                out_lines.append(raw_lines[idx])
                idx += 1
        (dst_dir / "images.txt").write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    pts_src = src_dir / "points3D.txt"
    if pts_src.exists():
        out_pts: list[str] = []
        for line in pts_src.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                out_pts.append(line)
                continue
            vals = stripped.split()
            if len(vals) >= 4:
                xyz = np.array(list(map(float, vals[1:4])), dtype=np.float64)
                xyz_new = r_lvl @ xyz + t_lvl
                vals[1:4] = [f"{xyz_new[0]:.10f}", f"{xyz_new[1]:.10f}", f"{xyz_new[2]:.10f}"]
                out_pts.append(" ".join(vals))
            else:
                out_pts.append(line)
        (dst_dir / "points3D.txt").write_text("\n".join(out_pts) + "\n", encoding="utf-8")


def transform_colmap_model(model_path: Path, dst_dir: Path, r_lvl: np.ndarray, t_lvl: np.ndarray) -> Path:
    """Convert a COLMAP BIN/TXT model to leveled BIN model in `dst_dir`."""
    import subprocess

    from .colmap import get_colmap_env, resolve_colmap_executable

    colmap_exe = resolve_colmap_executable()
    if not colmap_exe:
        raise RuntimeError("COLMAP executable not found for leveling sparse model.")

    model_path = Path(model_path)
    dst_dir = Path(dst_dir)
    txt_in = dst_dir.parent / f"{dst_dir.name}_txt_in"
    txt_out = dst_dir.parent / f"{dst_dir.name}_txt_out"
    env = get_colmap_env()

    if (model_path / "cameras.txt").exists() and (model_path / "images.txt").exists():
        src_txt = model_path
    else:
        txt_in.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                colmap_exe,
                "model_converter",
                "--input_path",
                str(model_path),
                "--output_path",
                str(txt_in),
                "--output_type",
                "TXT",
            ],
            check=True,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        src_txt = txt_in

    transform_colmap_txt(src_txt, txt_out, r_lvl, t_lvl)
    dst_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            colmap_exe,
            "model_converter",
            "--input_path",
            str(txt_out),
            "--output_path",
            str(dst_dir),
            "--output_type",
            "BIN",
        ],
        check=True,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    return dst_dir


def level_reconstruction(
    reconstruction: dict[str, Any],
    geo: dict[str, Any],
    *,
    work_dir: Path | None = None,
    min_angle_deg: float = 2.0,
) -> dict[str, Any]:
    """Level a RELATIVE reconstruction to exact +Z-up and ground Z=0.

    Strictly a no-op when `geo.get("metric_state") != "RELATIVE"`, when fewer than
    3 non-nadir views are available, or when tilt is below `min_angle_deg`.
    If `reconstruction["model_path"]` exists on disk, its COLMAP model is transformed
    first into `sparse_leveled` so downstream PatchMatch/Delaunay stay in the exact
    same coordinate frame.
    """
    metric_state = geo.get("metric_state", "RELATIVE")
    if metric_state != "RELATIVE":
        return {"applied": False, "reason": f"Skipped for metric_state={metric_state}"}

    poses = reconstruction.get("poses") or {}
    r_lvl, angle_deg, mean_up, non_nadir_count = compute_leveling_rotation(poses)
    if non_nadir_count < 3:
        return {
            "applied": False,
            "reason": f"Only {non_nadir_count} non-nadir views available (need >= 3)",
            "non_nadir_views": non_nadir_count,
        }
    if angle_deg < min_angle_deg:
        return {
            "applied": False,
            "reason": f"Already level within {angle_deg:.2f} deg (< {min_angle_deg:.2f})",
            "tilt_angle_deg": angle_deg,
            "non_nadir_views": non_nadir_count,
        }

    pts = np.asarray(reconstruction.get("points", np.empty((0, 3))), dtype=np.float64)
    if len(pts) > 0:
        pts_rot = pts @ r_lvl.T
        t_lvl = np.array(
            [
                -float(np.median(pts_rot[:, 0])),
                -float(np.median(pts_rot[:, 1])),
                -float(np.percentile(pts_rot[:, 2], 5.0)),
            ],
            dtype=np.float64,
        )
    else:
        t_lvl = np.zeros(3, dtype=np.float64)

    model_path_str = reconstruction.get("model_path")
    new_model_path: Path | None = None
    if model_path_str:
        model_path = Path(model_path_str)
        if model_path.exists():
            target_dir = (Path(work_dir) if work_dir else model_path.parent) / "sparse_leveled"
            try:
                new_model_path = transform_colmap_model(model_path, target_dir, r_lvl, t_lvl)
            except Exception as exc:
                # Never rotate poses/points out of sync with the COLMAP sparse model.
                return {
                    "applied": False,
                    "reason": f"Could not transform COLMAP model: {exc}",
                    "tilt_angle_deg": angle_deg,
                }

    if len(pts) > 0:
        reconstruction["points"] = (pts @ r_lvl.T) + t_lvl

    new_poses: dict[Any, np.ndarray] = {}
    for idx, pose in poses.items():
        p = np.asarray(pose, dtype=np.float64)
        r_cam = p[:3, :3]
        t_cam = p[:3, 3]
        r_new = r_cam @ r_lvl.T
        t_new = t_cam - r_new @ t_lvl
        new_poses[idx] = np.c_[r_new, t_new]
    reconstruction["poses"] = new_poses

    if new_model_path is not None:
        reconstruction["model_path"] = str(new_model_path)

    geo["leveled_z_up"] = True
    geo["level_tilt_angle_deg"] = round(angle_deg, 3)

    return {
        "applied": True,
        "tilt_angle_deg": round(angle_deg, 3),
        "non_nadir_views": non_nadir_count,
        "source_up": [round(float(x), 5) for x in mean_up],
        "rotation": r_lvl.tolist(),
        "translation": t_lvl.tolist(),
    }
