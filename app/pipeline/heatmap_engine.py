import json
import os
import time
from typing import Any, Optional

import numpy as np
import trimesh
from scipy.spatial import cKDTree


def compute_surface_support(mesh_centroids, dense_pts):
    if len(dense_pts) == 0:
        return np.zeros(len(mesh_centroids), dtype=np.float32)
    kdtree = cKDTree(dense_pts)
    dists, _ = kdtree.query(mesh_centroids, k=1)
    return dists


def compute_point_density(mesh_centroids, dense_pts, k=50):
    if len(dense_pts) < k:
        return np.zeros(len(mesh_centroids), dtype=np.float32)
    kdtree = cKDTree(dense_pts)
    dists_k, _ = kdtree.query(mesh_centroids, k=k)
    radius_k = dists_k[:, -1]
    radius_k = np.maximum(radius_k, 1e-6)
    density = k / ((4.0 / 3.0) * np.pi * (radius_k**3))
    return density


def compute_camera_visibility(
    face_centroids: np.ndarray,
    face_normals: np.ndarray,
    camera_centers: np.ndarray,
    min_cos_angle: float = 0.05,
) -> np.ndarray:
    """Count cameras with a front-hemisphere line of sight toward each triangle."""
    n_faces = len(face_centroids)
    if n_faces == 0 or len(camera_centers) == 0:
        return np.zeros(n_faces, dtype=np.float32)

    cams = np.asarray(camera_centers, dtype=np.float64)
    normals = np.asarray(face_normals, dtype=np.float64)
    n_norm = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = normals / np.maximum(n_norm, 1e-9)

    cam_mean = cams.mean(axis=0)
    to_mean = cam_mean - face_centroids
    # Orient consistently toward camera cloud if mesh winding faces inward
    if float(np.median(np.sum(normals * to_mean, axis=1))) < 0.0:
        normals = -normals

    counts = np.zeros(n_faces, dtype=np.float32)
    batch = 50000
    for start in range(0, n_faces, batch):
        end = min(start + batch, n_faces)
        c_slice = face_centroids[start:end]
        n_slice = normals[start:end]
        vis = np.zeros(end - start, dtype=np.int32)
        for cam in cams:
            vec = cam[None, :] - c_slice
            dist = np.linalg.norm(vec, axis=1)
            cos_a = np.sum(vec * n_slice, axis=1) / np.maximum(dist, 1e-9)
            vis += (cos_a >= min_cos_angle).astype(np.int32)
        counts[start:end] = vis.astype(np.float32)
    return counts


def _load_alignment(work_dir: str) -> dict[str, Any]:
    report_path = os.path.join(work_dir, "mission_report.json")
    if os.path.exists(report_path):
        try:
            with open(report_path, "r", encoding="utf-8") as f:
                report = json.load(f)
            align = report.get("alignment")
            if isinstance(align, dict):
                return align
        except Exception:
            pass
    return {}


def _find_first(work_dir: str, candidates: list[str]) -> Optional[str]:
    for rel in candidates:
        cand = os.path.join(work_dir, *rel.split("/"))
        if os.path.exists(cand):
            return cand
    return None


def _apply_alignment(points: np.ndarray, alignment: dict[str, Any]) -> np.ndarray:
    s = float(alignment.get("scale", 1.0))
    rot = np.asarray(alignment.get("rotation", np.eye(3)), dtype=np.float64)
    trans = np.asarray(alignment.get("translation", np.zeros(3)), dtype=np.float64)
    return (s * points) @ rot.T + trans


def _load_aligned_dense_points(work_dir: str, alignment: dict[str, Any], is_local_metric_mesh: bool):
    is_valid_geo = bool(alignment.get("valid")) and is_local_metric_mesh
    origin = alignment.get("origin")

    if is_valid_geo and origin is not None:
        metric_path = _find_first(work_dir, ["pointcloud/cloud_metric.ply", "dense_metric.ply"])
        if metric_path:
            cloud: Any = trimesh.load(metric_path)
            pts = np.asarray(cloud.vertices, dtype=np.float64) - np.asarray(origin, dtype=np.float64)
            return metric_path, pts, "GEOREFERENCED_METRIC"

    rel_path = _find_first(
        work_dir,
        [
            "pointcloud/cloud_relative.ply",
            "scene_dense.ply",
            "dense_relative.ply",
            "dense_filtered.ply",
            "cloud_relative.ply",
            "dense_raw.ply",
        ],
    )
    if not rel_path:
        return None, np.empty((0, 3), dtype=np.float64), "RELATIVE"

    cloud = trimesh.load(rel_path)
    pts = np.asarray(cloud.vertices, dtype=np.float64)
    if is_valid_geo and "scale" in alignment and "rotation" in alignment and "translation" in alignment:
        return rel_path, _apply_alignment(pts, alignment), "GEOREFERENCED_METRIC"

    return rel_path, pts, "RELATIVE"


def _load_aligned_camera_centers(work_dir: str, alignment: dict[str, Any], is_local_metric_mesh: bool) -> np.ndarray:
    cam_path = os.path.join(work_dir, "sparse", "cameras.json")
    if not os.path.exists(cam_path):
        return np.empty((0, 3), dtype=np.float64)
    try:
        with open(cam_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        centers = data.get("centers") or []
        if not centers:
            return np.empty((0, 3), dtype=np.float64)
        pts = np.asarray(centers, dtype=np.float64)
        if bool(alignment.get("valid")) and is_local_metric_mesh and "scale" in alignment:
            pts = _apply_alignment(pts, alignment)
        return pts
    except Exception:
        return np.empty((0, 3), dtype=np.float64)


def generate_mission_heatmaps(jid: str, data_dir: str):
    work_dir = os.path.join(data_dir, jid, "work", "outputs")

    # Prefer mesh/model.glb so face indices match the interactive Three.js viewer directly.
    mesh_rel_candidates = [
        "mesh/model.glb",
        "representations/scene_textured.glb",
        "model.glb",
        "mesh_filtered.ply",
        "scene_mesh.ply",
    ]
    mesh_path = _find_first(work_dir, mesh_rel_candidates)
    alignment = _load_alignment(work_dir)
    mesh_norm = os.path.normpath(mesh_path) if mesh_path else ""
    is_local_metric_mesh = bool(
        mesh_norm
        and (
            mesh_norm.endswith(os.path.join("mesh", "model.glb"))
            or mesh_norm.endswith("mesh_filtered.ply")
            or mesh_norm.endswith(os.path.join("representations", "scene_textured.glb"))
        )
    )

    dense_path, dense_pts, coord_state = _load_aligned_dense_points(work_dir, alignment, is_local_metric_mesh)
    if not mesh_path or not dense_path:
        return {"status": "skipped", "reason": f"Missing geometry: mesh={mesh_path}, dense={dense_path}"}

    t0 = time.time()
    mesh: Any = trimesh.load(mesh_path, force="mesh")
    face_centroids = np.asarray(mesh.triangles_center, dtype=np.float64)
    face_normals = np.asarray(mesh.face_normals, dtype=np.float64)

    n_dense_total = len(dense_pts)
    support_pts = dense_pts
    if len(support_pts) > 1_000_000:
        step = max(1, len(support_pts) // 1_000_000)
        support_pts = support_pts[::step]

    density_pts = dense_pts
    density_scale = 1.0
    if len(density_pts) > 400_000:
        step = max(1, len(density_pts) // 400_000)
        density_pts = density_pts[::step]
        density_scale = float(n_dense_total) / float(len(density_pts))

    support = compute_surface_support(face_centroids, support_pts)
    k_neighbors = min(50, max(1, len(density_pts)))
    density = compute_point_density(face_centroids, density_pts, k=k_neighbors) * density_scale

    d_norm = np.clip(support / (np.percentile(support, 95) + 1e-6), 0, 1)
    inv_dens = np.clip(1.0 / (density + 1e-6), 0, 1)

    if n_dense_total == 0:
        risk = np.zeros_like(support)
    else:
        risk = (d_norm + inv_dens) / 2.0

    cam_centers = _load_aligned_camera_centers(work_dir, alignment, is_local_metric_mesh)
    has_cam_vis = len(cam_centers) > 0
    cam_vis = compute_camera_visibility(face_centroids, face_normals, cam_centers) if has_cam_vis else np.array([])

    dist_units = "meters" if coord_state == "GEOREFERENCED_METRIC" else "relative_distance"
    dens_units = "points_per_m3" if coord_state == "GEOREFERENCED_METRIC" else "points_per_cubic_unit"

    out_dir = os.path.join(work_dir, "heatmaps")
    os.makedirs(out_dir, exist_ok=True)

    def save_artifact(name, values, units, limitations, status="AVAILABLE"):
        manifest: dict[str, Any] = {
            "schema_version": 1,
            "mission_id": jid,
            "metric_name": name,
            "metric_units": units,
            "coordinate_state": coord_state,
            "scientific_limitations": limitations,
            "status": status,
        }

        if status == "AVAILABLE":
            arr = np.asarray(values, dtype=np.float32)
            bin_tmp = os.path.join(out_dir, f"{name}.bin.tmp")
            bin_dst = os.path.join(out_dir, f"{name}.bin")
            with open(bin_tmp, "wb") as f:
                f.write(arr.tobytes())
            os.replace(bin_tmp, bin_dst)
            manifest["num_faces"] = int(len(arr))
            manifest["valid_count"] = int(len(arr))
            manifest["min"] = float(np.min(arr)) if len(arr) else 0.0
            manifest["max"] = float(np.max(arr)) if len(arr) else 0.0
            manifest["median"] = float(np.median(arr)) if len(arr) else 0.0
        else:
            manifest["num_faces"] = int(len(face_centroids))
            manifest["valid_count"] = 0

        json_tmp = os.path.join(out_dir, f"{name}.json.tmp")
        json_dst = os.path.join(out_dir, f"{name}.json")
        with open(json_tmp, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
        os.replace(json_tmp, json_dst)

    save_artifact(
        "SURFACE_SUPPORT",
        support,
        dist_units,
        "Nearest-neighbor distance to dense cloud; noise may falsify support",
    )
    save_artifact(
        "POINT_DENSITY",
        density,
        dens_units,
        "Spherical k-NN density approximation",
    )

    risk_status = "AVAILABLE" if n_dense_total > 0 else "UNAVAILABLE"
    save_artifact(
        "RECONSTRUCTION_RISK",
        risk,
        "normalized_0_1",
        "Diagnostic heuristic combining support distance and inverse density",
        status=risk_status,
    )
    if has_cam_vis:
        save_artifact(
            "POTENTIAL_CAMERA_VISIBILITY",
            cam_vis,
            "camera_count",
            "Front-hemisphere camera count without self-occlusion raycasting",
            status="AVAILABLE",
        )
    else:
        save_artifact(
            "POTENTIAL_CAMERA_VISIBILITY",
            [],
            "camera_count",
            "Camera centers unavailable (missing sparse/cameras.json)",
            status="UNAVAILABLE",
        )

    # DO NOT serialize zero-filled array for unavailable geometric error.
    save_artifact(
        "GEOMETRIC_ERROR",
        [],
        "meters",
        "Dense per-face ground-truth reference not available (missing LiDAR/reference mesh).",
        status="NOT_VERIFIED",
    )

    t1 = time.time()
    return {
        "status": "success",
        "time_sec": round(t1 - t0, 2),
        "peak_ram_mb": 0,
        "faces": int(len(face_centroids)),
        "dense_pts": int(n_dense_total),
        "coordinate_state": coord_state,
    }
