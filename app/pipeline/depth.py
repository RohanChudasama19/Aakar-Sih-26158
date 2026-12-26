"""Optional custom ONNX depth: NCHW RGB [0,1] -> positive Z-depth [1,1,H,W].
Depth scale is fit to visible sparse geometry. Learned completions remain separate.
"""

import json
from pathlib import Path

import cv2
import numpy as np


def _load_preprocess_frames(directory: Path):
    pp_path = directory.parent / "preprocess.json"
    if pp_path.exists():
        try:
            return json.loads(pp_path.read_text()).get("frames")
        except Exception:
            return None
    return None


def _resolve_frame_path(directory: Path, pose_idx: int, preprocess_frames, sorted_images: list[Path]):
    if preprocess_frames and 0 <= pose_idx < len(preprocess_frames):
        candidate = directory / preprocess_frames[pose_idx]["name"]
        if candidate.exists():
            return candidate
    for ext in (".png", ".jpg", ".jpeg"):
        candidate = directory / f"{pose_idx:06d}{ext}"
        if candidate.exists():
            return candidate
    if 0 <= pose_idx < len(sorted_images):
        return sorted_images[pose_idx]
    return None


def _resolve_model_hw(shape: list | tuple, default_size: int = 518) -> tuple[int, int]:
    """Resolve ONNX NCHW spatial dimensions (supporting fixed and dynamic axes)."""
    raw_h, raw_w = shape[-2], shape[-1]
    h = int(raw_h) if isinstance(raw_h, int) else default_size
    w = int(raw_w) if isinstance(raw_w, int) else default_size
    if min(h, w) < 32 or max(h, w) > 2048:
        raise ValueError("Depth ONNX input requires NCHW spatial dimensions between 32 and 2048")
    return h, w


def _fit_depth_scale(pred: np.ndarray, z_true: np.ndarray, mode: str) -> tuple[float, float, float] | None:
    """Align predicted depth (positive Z or relative inverse) to sparse SfM Z.

    Returns `(scale, shift, median_relative_error)` or `None` if alignment is degenerate.
    """
    if mode == "relative_inverse":
        # Depth Anything / MiDaS outputs affine-invariant inverse depth: 1/z ~ a * pred + b
        inv_z = 1.0 / np.maximum(z_true, 1e-6)
        if np.std(pred) < 1e-6:
            return None
        design = np.column_stack([pred, np.ones_like(pred)])
        coeffs, *_ = np.linalg.lstsq(design, inv_z, rcond=None)
        a, b = float(coeffs[0]), float(coeffs[1])
        est_inv = a * pred + b
        if np.mean(est_inv > 1e-6) < 0.8:
            return None
        est_z = 1.0 / np.maximum(est_inv, 1e-6)
        rel = float(np.median(np.abs(est_z - z_true) / np.maximum(z_true, 1e-6)))
        return a, b, rel

    keep = pred > 1e-5
    if int(np.sum(keep)) < 20:
        return None
    scale = float(np.median(z_true[keep] / pred[keep]))
    rel = float(np.median(np.abs(scale * pred[keep] - z_true[keep]) / np.maximum(z_true[keep], 1e-6)))
    return scale, 0.0, rel


def infer(model, sfm, k, directory, out, notify, *, depth_mode: str = "metric_depth"):
    import onnxruntime as ort

    directory = Path(directory)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    avail = ort.get_available_providers()
    providers = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in avail] or ["CPUExecutionProvider"]
    session = ort.InferenceSession(str(model), providers=providers)
    inp = session.get_inputs()[0]
    h, w = _resolve_model_hw(inp.shape)

    points = []
    colors = []
    supported = 0
    poses = sfm.get("poses", {})
    sparse_points = np.asarray(sfm.get("points", []))
    if not poses or len(sparse_points) == 0:
        p = np.empty((0, 3))
        c = np.empty((0, 3), np.uint8)
        np.savez_compressed(
            out / "inferred_depth_regions.npz", points_sfm=p, colors=c, evidence=np.full(len(p), "inferred")
        )
        return {
            "frames_scale_aligned": 0,
            "inferred_points": 0,
            "depth_mode": depth_mode,
            "fused_into_measured_mesh": False,
            "note": "Learned depth is retained separately to avoid treating single-view estimates as measured surfaces.",
        }

    preprocess_frames = _load_preprocess_frames(directory)
    sorted_images = (
        sorted([f for f in directory.iterdir() if f.is_file() and f.suffix.lower() in {".png", ".jpg", ".jpeg"}])
        if directory.exists()
        else []
    )
    pose_keys = sorted(poses, key=lambda key: int(key))[::3]

    for q, j in enumerate(pose_keys):
        img_path = _resolve_frame_path(directory, int(j), preprocess_frames, sorted_images)
        if img_path is None:
            continue
        image = cv2.imread(str(img_path))
        if image is None:
            continue
        raw = cv2.cvtColor(cv2.resize(image, (w, h)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        depth = np.squeeze(session.run(None, {inp.name: raw.transpose(2, 0, 1)[None]})[0])
        if depth.ndim != 2 or not np.isfinite(depth).all() or not np.any(depth > 0):
            raise ValueError("Depth model must return a finite 2D positive Z-depth map")
        depth = cv2.resize(depth, (image.shape[1], image.shape[0]))
        pose = poses[j]
        r, t = pose[:, :3], pose[:, 3]
        cam = sparse_points @ r.T + t
        pix = cam @ k.T
        uv = np.rint(pix[:, :2] / np.maximum(pix[:, 2:3], 1e-8)).astype(int)
        good = (
            (cam[:, 2] > 0)
            & (uv[:, 0] >= 0)
            & (uv[:, 0] < image.shape[1])
            & (uv[:, 1] >= 0)
            & (uv[:, 1] < image.shape[0])
        )
        if good.sum() < 20:
            continue
        uv = uv[good]
        z_true = cam[good, 2]
        pred = depth[uv[:, 1], uv[:, 0]]
        fit = _fit_depth_scale(pred, z_true, depth_mode)
        if fit is None:
            continue
        scale, shift, relative = fit
        if relative > 0.25:
            continue
        yy, xx = np.mgrid[0 : image.shape[0] : 8, 0 : image.shape[1] : 8]
        sampled = depth[::8, ::8]
        if depth_mode == "relative_inverse":
            inv_map = scale * sampled + shift
            z = np.where(inv_map > 1e-6, 1.0 / np.maximum(inv_map, 1e-6), 0.0)
        else:
            z = sampled * scale
        rays = np.c_[xx.ravel(), yy.ravel(), np.ones(xx.size)] @ np.linalg.inv(k).T
        camera = rays * z.ravel()[:, None]
        valid = (z.ravel() > 0) & np.isfinite(camera).all(1)
        mask_path = directory.parent / "masks" / f"{img_path.name}.png"
        if mask_path.exists():
            mask = cv2.imread(str(mask_path), 0)
            if mask is not None and mask.shape[:2] == image.shape[:2]:
                valid &= mask[::8, ::8].ravel() > 0
        points.append(((camera - t) @ r)[valid])
        colors.append(image[::8, ::8, ::-1].reshape(-1, 3)[valid])
        supported += 1
        if callable(notify):
            notify(58 + 3 * (q + 1) / max(1, len(pose_keys)), f"Depth inference scale-aligned {supported} frames")
    p = np.concatenate(points) if points else np.empty((0, 3))
    c = np.concatenate(colors) if colors else np.empty((0, 3), np.uint8)
    np.savez_compressed(
        out / "inferred_depth_regions.npz", points_sfm=p, colors=c, evidence=np.full(len(p), "inferred")
    )
    if len(p) > 0:
        import trimesh

        trimesh.points.PointCloud(p, colors=c).export(out / "inferred_depth_preview.ply")
    active_providers = session.get_providers() if hasattr(session, "get_providers") else []
    return {
        "frames_scale_aligned": supported,
        "inferred_points": len(p),
        "depth_mode": depth_mode,
        "provider": active_providers[0] if active_providers else "CPUExecutionProvider",
        "fused_into_measured_mesh": False,
        "note": "Learned depth is retained separately to avoid treating single-view estimates as measured surfaces.",
    }
