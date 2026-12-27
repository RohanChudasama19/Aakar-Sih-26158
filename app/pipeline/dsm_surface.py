"""Overlap-free 2.5D single-sheet DSM meshing and spatial point deduplication."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
import trimesh
from scipy.ndimage import binary_dilation, binary_erosion, distance_transform_edt, median_filter


def deduplicate_overlapping_points(
    points: np.ndarray,
    colors: np.ndarray | None = None,
    *,
    voxel_size: float | None = None,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Collapse noisy double-stacked points inside tiny 3D voxels using median position.

    Helps sharpen flat roofs, roads, and facades when dense fusion stacks slightly
    offset points from conflicting overlapping views.
    """
    pts = np.asarray(points, dtype=np.float64)
    n_in = len(pts)
    if colors is not None and len(colors) == n_in:
        cols = np.asarray(colors, dtype=np.uint8)[:, :3]
    else:
        cols = np.full((n_in, 3), 180, dtype=np.uint8)

    if n_in < 10:
        return pts, cols, {"applied": False, "points_before": n_in, "points_after": n_in, "points_removed": 0}

    if voxel_size is None or voxel_size <= 0:
        lo = np.percentile(pts, 1.0, axis=0)
        hi = np.percentile(pts, 99.0, axis=0)
        diag = float(np.linalg.norm(hi - lo))
        voxel_size = max(1e-5, diag / 900.0)

    lo_all = np.min(pts, axis=0)
    idx = np.floor((pts - lo_all) / voxel_size).astype(np.int64)
    # Use structured keys via lexsort for fast deterministic grouping without overflow
    _, inv, counts = np.unique(idx, axis=0, return_inverse=True, return_counts=True)
    n_out = len(counts)
    if n_out == n_in:
        return pts, cols, {"applied": False, "points_before": n_in, "points_after": n_in, "points_removed": 0}

    out_pts = np.zeros((n_out, 3), dtype=np.float64)
    out_cols = np.zeros((n_out, 3), dtype=np.float64)
    np.add.at(out_pts, inv, pts)
    np.add.at(out_cols, inv, cols.astype(np.float64))
    out_pts /= counts[:, None]
    out_cols = np.clip(np.rint(out_cols / counts[:, None]), 0, 255).astype(np.uint8)

    stats: dict[str, Any] = {
        "applied": True,
        "voxel_size": float(voxel_size),
        "points_before": n_in,
        "points_after": n_out,
        "points_removed": n_in - n_out,
    }
    return out_pts, out_cols, stats


def measure_mesh_overlap_and_normals(
    mesh: trimesh.Trimesh,
    *,
    cell_fraction: float = 0.008,
    z_spread_ratio: float = 0.11,
) -> dict[str, Any]:
    """Measure multi-layer XY overlap and inverted downward-face fractions on a mesh."""
    if len(mesh.faces) == 0:
        return {"overlap_pct": 0.0, "down_normals_pct": 0.0, "up_normals_pct": 0.0, "checked_cells": 0}

    fn = mesh.face_normals
    fc = mesh.triangles_center
    down_pct = float(np.mean(fn[:, 2] < -0.2)) * 100.0
    up_pct = float(np.mean(fn[:, 2] > 0.2)) * 100.0

    x0, y0 = np.percentile(fc[:, :2], 2.0, axis=0)
    x1, y1 = np.percentile(fc[:, :2], 98.0, axis=0)
    z_lo, z_hi = np.percentile(fc[:, 2], [2.0, 98.0])
    xy_span = max(1e-6, float(max(x1 - x0, y1 - y0)))
    z_span = max(1e-6, float(z_hi - z_lo))
    cell = max(1e-5, xy_span * cell_fraction)
    spread_thresh = max(1e-4, z_span * z_spread_ratio)

    in_b = (fc[:, 0] >= x0) & (fc[:, 0] <= x1) & (fc[:, 1] >= y0) & (fc[:, 1] <= y1)
    c_in = fc[in_b]
    if len(c_in) < 12:
        return {
            "overlap_pct": 0.0,
            "down_normals_pct": round(down_pct, 2),
            "up_normals_pct": round(up_pct, 2),
            "checked_cells": 0,
        }

    gx = np.floor((c_in[:, 0] - x0) / cell).astype(np.int64)
    gy = np.floor((c_in[:, 1] - y0) / cell).astype(np.int64)
    keys = gx * 1_000_000 + gy
    order = np.argsort(keys)
    keys_s = keys[order]
    zs_s = c_in[order, 2]
    splits = np.flatnonzero(np.diff(keys_s)) + 1

    multi_layer = 0
    checked = 0
    for cz in np.split(zs_s, splits):
        if len(cz) >= 6:
            checked += 1
            if float(np.percentile(cz, 95.0) - np.percentile(cz, 5.0)) > spread_thresh:
                multi_layer += 1

    overlap_pct = (multi_layer / max(1, checked)) * 100.0
    return {
        "overlap_pct": round(overlap_pct, 2),
        "down_normals_pct": round(down_pct, 2),
        "up_normals_pct": round(up_pct, 2),
        "checked_cells": checked,
    }


def build_dsm_surface_mesh(
    points: np.ndarray,
    colors: np.ndarray | None = None,
    *,
    grid_res: int = 760,
    height_percentile: float = 80.0,
    max_gap_cells: int = 4,
    max_step_ratio: float = 0.62,
    min_island_cells: int = 150,
    min_points_per_cell: int = 2,
) -> tuple[trimesh.Trimesh, dict[str, Any]]:
    """Build a crisp, overlap-free single-sheet 2.5D DSM mesh from dense 3D points.

    Guarantees 0.0% overlapping multi-layer XY sheets and 0.0% inverted downward faces,
    making it ideal for single-pass overhead/oblique drone flyovers where photometric-only
    Delaunay meshing creates double ghost layers.
    """
    pts = np.asarray(points, dtype=np.float64)
    if len(pts) < 50:
        raise ValueError("DSM_2.5D meshing requires at least 50 dense points.")
    if colors is not None and len(colors) == len(pts):
        cols = np.asarray(colors, dtype=np.uint8)[:, :3]
    else:
        cols = np.full((len(pts), 3), 180, dtype=np.uint8)

    x0, y0 = np.percentile(pts[:, :2], 0.5, axis=0)
    x1, y1 = np.percentile(pts[:, :2], 99.5, axis=0)
    z_lo, z_hi = np.percentile(pts[:, 2], [0.2, 99.8])
    dx = max(1e-6, float(x1 - x0))
    dy = max(1e-6, float(y1 - y0))
    z_span = max(1e-6, float(z_hi - z_lo))

    in_box = (
        (pts[:, 0] >= x0)
        & (pts[:, 0] <= x1)
        & (pts[:, 1] >= y0)
        & (pts[:, 1] <= y1)
        & (pts[:, 2] >= z_lo)
        & (pts[:, 2] <= z_hi)
    )
    p = pts[in_box]
    c = cols[in_box]
    if len(p) < 25:
        raise ValueError("Too few in-bounds points for DSM_2.5D meshing.")

    if dx >= dy:
        nx = max(16, int(grid_res))
        ny = max(16, int(round(nx * dy / dx)))
    else:
        ny = max(16, int(grid_res))
        nx = max(16, int(round(ny * dx / dy)))
    cell_x = dx / (nx - 1)
    cell_y = dy / (ny - 1)

    ix = np.clip(np.rint((p[:, 0] - x0) / cell_x).astype(np.int32), 0, nx - 1)
    iy = np.clip(np.rint((p[:, 1] - y0) / cell_y).astype(np.int32), 0, ny - 1)
    lin = iy * nx + ix

    order = np.argsort(lin)
    lin_s = lin[order]
    z_s = p[order, 2]
    c_s = c[order]
    unique_cells, starts, counts = np.unique(lin_s, return_index=True, return_counts=True)

    z_grid = np.full(nx * ny, np.nan, dtype=np.float32)
    rgb_grid = np.full((nx * ny, 3), 180, dtype=np.uint8)
    for cell_id, st, cnt in zip(unique_cells, starts, counts):
        if int(cnt) < min_points_per_cell:
            continue
        cz = z_s[st : st + cnt]
        z_grid[cell_id] = float(np.percentile(cz, height_percentile))
        rgb_grid[cell_id] = np.clip(np.rint(np.mean(c_s[st : st + cnt], axis=0)), 0, 255).astype(np.uint8)

    z_2d = z_grid.reshape(ny, nx)
    rgb_2d = rgb_grid.reshape(ny, nx, 3)
    valid = np.isfinite(z_2d)
    if not np.any(valid):
        raise ValueError("No sufficiently populated grid cells for DSM_2.5D meshing.")

    # Seal only tiny interior gaps (e.g., pools/micro-shadows); keep outer boundary strictly observed.
    dist_px, nearest_idx = distance_transform_edt(~valid, return_indices=True)
    fill_mask = (~valid) & (dist_px <= float(max_gap_cells) + 0.5)
    close_iters = max(1, int(max_gap_cells) + 1)
    support_zone = binary_erosion(binary_dilation(valid, iterations=close_iters), iterations=close_iters)
    seal_mask = fill_mask & support_zone
    z_filled = z_2d.copy()
    z_filled[seal_mask] = z_2d[nearest_idx[0][seal_mask], nearest_idx[1][seal_mask]]
    rgb_2d[seal_mask] = rgb_2d[nearest_idx[0][seal_mask], nearest_idx[1][seal_mask]]
    valid_final = np.isfinite(z_filled)

    # Remove tiny detached speckle islands.
    num_l, labels, stats, _ = cv2.connectedComponentsWithStats(valid_final.astype(np.uint8), connectivity=8)
    keep_mask = np.zeros_like(valid_final)
    min_area = min(int(min_island_cells), max(1, int(np.sum(valid_final) * 0.05)))
    for lbl in range(1, num_l):
        if int(stats[lbl, cv2.CC_STAT_AREA]) >= min_area:
            keep_mask[labels == lbl] = True
    if np.any(keep_mask):
        valid_final = keep_mask
    z_filled[~valid_final] = np.nan

    # Edge-preserving outlier smoothing only on clear spikes.
    med_val = float(np.nanmedian(z_filled))
    z_tmp = np.where(valid_final, z_filled, med_val).astype(np.float32)
    z_med = median_filter(z_tmp, size=3)
    outlier_thresh = max(0.02, 0.08 * z_span)
    outlier = valid_final & (np.abs(z_filled - z_med) > outlier_thresh)
    z_filled[outlier] = z_med[outlier]
    z_bilat = cv2.bilateralFilter(z_tmp, d=5, sigmaColor=max(0.02, 0.06 * z_span), sigmaSpace=2.0)
    smooth_mask = np.abs(z_filled - z_bilat) < outlier_thresh * 0.65
    z_clean = np.where(valid_final, np.where(smooth_mask, z_bilat, z_filled), np.nan)

    xs = np.linspace(x0, x1, nx, dtype=np.float64)
    ys = np.linspace(y0, y1, ny, dtype=np.float64)
    xg, yg = np.meshgrid(xs, ys)
    verts_full = np.column_stack([xg.ravel(), yg.ravel(), np.nan_to_num(z_clean, nan=0.0).ravel()])
    cols_full = rgb_2d.reshape(-1, 3)

    v00 = valid_final[:-1, :-1]
    v10 = valid_final[:-1, 1:]
    v01 = valid_final[1:, :-1]
    v11 = valid_final[1:, 1:]
    quad_ok = v00 & v10 & v01 & v11

    z00 = z_clean[:-1, :-1]
    z10 = z_clean[:-1, 1:]
    z01 = z_clean[1:, :-1]
    z11 = z_clean[1:, 1:]
    max_step = max_step_ratio * z_span
    quad_ok &= (np.maximum.reduce([z00, z10, z01, z11]) - np.minimum.reduce([z00, z10, z01, z11])) < max_step

    qi, qj = np.nonzero(quad_ok)
    if len(qi) == 0:
        raise ValueError("DSM_2.5D grid produced zero valid triangles.")
    idx00 = qi * nx + qj
    idx10 = qi * nx + (qj + 1)
    idx01 = (qi + 1) * nx + qj
    idx11 = (qi + 1) * nx + (qj + 1)

    t1 = np.column_stack([idx00, idx10, idx11])
    t2 = np.column_stack([idx00, idx11, idx01])
    faces_full = np.vstack([t1, t2]).astype(np.int64)

    used_verts, inv_idx = np.unique(faces_full.ravel(), return_inverse=True)
    verts = verts_full[used_verts]
    v_cols = cols_full[used_verts]
    faces = inv_idx.reshape(-1, 3)

    mesh = trimesh.Trimesh(vertices=verts, faces=faces, vertex_colors=v_cols, process=False)
    fn = mesh.face_normals
    report: dict[str, Any] = {
        "mesh_backend": "DSM_2.5D",
        "method": "CLEAN_DSM_2.5D_SINGLE_SHEET",
        "grid_size": [nx, ny],
        "input_points": int(len(pts)),
        "vertices": int(len(verts)),
        "faces": int(len(faces)),
        "observed_cell_fraction": round(float(np.mean(valid)), 4),
        "outliers_smoothed": int(np.sum(outlier)),
        "up_normals_pct": round(float(np.mean(fn[:, 2] > 0.2)) * 100.0, 2),
        "down_normals_pct": round(float(np.mean(fn[:, 2] < -0.2)) * 100.0, 2),
        "surface_quality": "CONNECTED_SURFACE_ESTIMATE",
        "watertight": False,
    }
    return mesh, report
