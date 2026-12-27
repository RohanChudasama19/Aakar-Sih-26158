"""COLMAP PatchMatch dense reconstruction backend with per-subprocess timing."""

import shutil
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, Tuple

import numpy as np

from .profiles import FAST_QUALITY_V1


def _is_valid_bin_map(path: Path, min_bytes: int = 100_000) -> bool:
    """Return True if a COLMAP depth/normal .bin map exists and is not truncated."""
    try:
        return path.is_file() and path.stat().st_size >= min_bytes
    except OSError:
        return False


class DenseBackend(ABC):
    @abstractmethod
    def run(
        self,
        sfm: Dict[str, Any],
        k: Any,
        directory: Path,
        work_dir: Path,
        options: Dict[str, Any],
        geo: Dict[str, Any],
        progress: Any,
    ) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
        pass


class CPUFallbackDenseBackend(DenseBackend):
    def __init__(self, fallback_reason: str | None = None):
        self.fallback_reason = fallback_reason

    def run(self, sfm, k, directory, work_dir, options, geo, progress):
        from .dense import cpu_densify

        default_pairs = min(24, max(12, len(sfm.get("poses", {})) // 2))
        p, c, r = cpu_densify(sfm, k, directory, progress, max_pairs=options.get("max_pairs", default_pairs))
        r["raw_points"] = len(p)
        r["backend"] = "CPU_FALLBACK"
        if self.fallback_reason:
            r["status"] = "DENSE_DEGRADED"
            r["fallback_reason"] = self.fallback_reason
        r["dense_support_confidence"] = {
            "formula": "Bidirectional Optical Flow constraint < 0.6px",
            "median_support": "2 views (stereo pairs only in CPU fallback)",
        }
        return p, c, r


def determine_dense_profile(num_frames: int, options: Dict[str, Any]) -> Dict[str, Any]:
    if options.get("profile") == "FAST_QUALITY":
        profile = FAST_QUALITY_V1["dense_settings"].copy()
        profile["name"] = "FAST_QUALITY"
        profile["min_num_pixels"] = FAST_QUALITY_V1["fusion_settings"]["min_num_pixels"]
        return profile

    if num_frames < 50:
        return {
            "name": "QUALITY",
            "max_image_size": 2048,
            "window_radius": 6,
            "window_step": 1,
            "num_iterations": 7,
            "geom_consistency": True,
            "num_matching_views": 10,
            "min_num_pixels": 4,
        }
    elif num_frames <= 200:
        return {
            "name": "BALANCED",
            "max_image_size": 1600,
            "window_radius": 5,
            "window_step": 1,
            "num_iterations": 5,
            "geom_consistency": True,
            "num_matching_views": 8,
            "min_num_pixels": 4,
        }
    else:
        return {
            "name": "FAST",
            "max_image_size": 1280,
            "window_radius": 4,
            "window_step": 2,
            "num_iterations": 3,
            "geom_consistency": True,
            "num_matching_views": 6,
            "min_num_pixels": 4,
        }


class ColmapPatchMatchBackend(DenseBackend):
    def run(self, sfm, k, directory, work_dir, options, geo, progress):
        import subprocess

        from .colmap import get_colmap_env, resolve_colmap_executable

        colmap_exe = resolve_colmap_executable()
        env = get_colmap_env()

        if not colmap_exe:
            raise RuntimeError("COLMAP not found in PATH")

        colmap_model_path = Path(sfm.get("model_path", work_dir / "sparse" / "0"))
        if not (colmap_model_path / "cameras.bin").exists() and not (colmap_model_path / "cameras.txt").exists():
            progress(50, "COLMAP sparse workspace not found. Falling back to CPU.")
            return CPUFallbackDenseBackend(
                fallback_reason="COLMAP sparse workspace not found or all profiles failed"
            ).run(sfm, k, directory, work_dir, options, geo, progress)

        primary_profile = determine_dense_profile(len(sfm["poses"]), options)
        profiles = [primary_profile]
        if primary_profile["name"] != "FAST":
            profiles.append(
                {
                    "name": "FAST",
                    "max_image_size": 1600,
                    "window_radius": 4,
                    "window_step": 2,
                    "num_iterations": 3,
                    "geom_consistency": True,
                    "num_matching_views": 6,
                }
            )

        for attempt, profile in enumerate(profiles):
            dense_dir = work_dir / f"dense_{profile['name'].lower()}"
            dense_dir.mkdir(parents=True, exist_ok=True)

            try:
                # 1. Undistort
                progress(45, f"Running COLMAP image_undistorter ({profile['name']} profile)")
                cmd_undistort = [
                    colmap_exe,
                    "image_undistorter",
                    "--image_path",
                    str(directory),
                    "--input_path",
                    str(colmap_model_path),
                    "--output_path",
                    str(dense_dir),
                    "--output_type",
                    "COLMAP",
                    "--max_image_size",
                    str(profile["max_image_size"]),
                ]
                t_u0 = time.monotonic()
                subprocess.run(cmd_undistort, check=True, capture_output=True, text=True, env=env)
                t_undistort = round(time.monotonic() - t_u0, 1)

                t_pm0 = time.monotonic()

                # ADAPTIVE DENSE REFERENCE SELECTION
                target_refs = (
                    FAST_QUALITY_V1["dense_settings"]["reference_target"] if profile["name"] == "FAST_QUALITY" else 140
                )
                stereo_dir = dense_dir / "stereo"
                stereo_dir.mkdir(exist_ok=True, parents=True)

                images_dir = dense_dir / "images"
                image_files = sorted([f.name for f in images_dir.iterdir() if f.is_file()])

                step = len(image_files) / max(1, target_refs) if len(image_files) > target_refs else 1
                ref_indices = {int(i * step) for i in range(min(len(image_files), target_refs))}
                ref_images = [img for i, img in enumerate(image_files) if i in ref_indices]

                # Effective PatchMatch resolution & quality: short/medium flights (<=120 frames) run at full
                # max_image_size (1600px) with radius=5, step=2, iter=4, 8 views (~4.5 min on RTX 3050)
                # for full-res dense coverage; longer flights scale to stay under the 15-min target.
                is_dense_flight = len(image_files) <= 120
                pm_max_size = (
                    int(profile["max_image_size"])
                    if is_dense_flight
                    else int(profile.get("patchmatch_max_image_size", profile["max_image_size"]))
                )
                if profile["name"] == "FAST_QUALITY" and not is_dense_flight:
                    pm_max_size = max(pm_max_size, 1280)
                eff_window_radius = int(profile["window_radius"])
                eff_window_step = (
                    max(int(profile["window_step"]), 2)
                    if profile["name"] == "FAST_QUALITY"
                    else int(profile["window_step"])
                )
                eff_num_iterations = (
                    max(int(profile["num_iterations"]), 4) if is_dense_flight else int(profile["num_iterations"])
                )
                eff_num_views = (
                    max(int(profile.get("num_matching_views", 8)), 8)
                    if is_dense_flight
                    else max(int(profile.get("num_matching_views", 6)), 6)
                )
                cache_gb = str(int(options.get("colmap_cache_gb", 6)))
                min_tri_angle = "2.5" if is_dense_flight else "2.5"

                # ==========================================
                # PASS 1: PHOTOMETRIC
                # ==========================================
                cfg_lines_photo = []
                for img in ref_images:
                    cfg_lines_photo.append(f"{img}")
                    cfg_lines_photo.append(f"__auto__, {eff_num_views}")

                photo_cfg_path = stereo_dir / "patch-match-photometric.cfg"
                photo_cfg_path.write_text("\n".join(cfg_lines_photo))

                import shutil

                shutil.copyfile(str(photo_cfg_path), str(stereo_dir / "patch-match.cfg"))

                progress(55, f"Running COLMAP patch_match_stereo PASS 1 (Photometric) ({profile['name']})")
                cmd_pm_photo = [
                    colmap_exe,
                    "patch_match_stereo",
                    "--workspace_path",
                    str(dense_dir),
                    "--workspace_format",
                    "COLMAP",
                    "--PatchMatchStereo.max_image_size",
                    str(pm_max_size),
                    "--PatchMatchStereo.geom_consistency",
                    "0",
                    "--PatchMatchStereo.window_radius",
                    str(eff_window_radius),
                    "--PatchMatchStereo.window_step",
                    str(eff_window_step),
                    "--PatchMatchStereo.num_iterations",
                    str(eff_num_iterations),
                    "--PatchMatchStereo.filter_min_ncc",
                    "0.03",
                    "--PatchMatchStereo.filter_min_triangulation_angle",
                    min_tri_angle,
                    "--PatchMatchStereo.cache_size",
                    cache_gb,
                ]
                r_pm_photo = subprocess.run(cmd_pm_photo, check=True, capture_output=True, text=True, env=env)
                with open(dense_dir / "pm_photo_log.txt", "w") as f:
                    f.write(r_pm_photo.stdout + "\n" + r_pm_photo.stderr)

                # Verify Photometric Output (size check catches 0-byte/truncated maps before Pass 2 or fusion)
                depth_dir = stereo_dir / "depth_maps"
                normal_dir = stereo_dir / "normal_maps"
                valid_photo_refs = [
                    img
                    for img in ref_images
                    if _is_valid_bin_map(depth_dir / f"{img}.photometric.bin")
                    and _is_valid_bin_map(normal_dir / f"{img}.photometric.bin")
                ]
                min_valid_refs = max(3, int(len(ref_images) * 0.7))
                if len(valid_photo_refs) < min_valid_refs:
                    raise RuntimeError(
                        f"Pass 1 Photometric failed: only {len(valid_photo_refs)}/{len(ref_images)} depth maps written"
                    )
                if len(valid_photo_refs) < len(ref_images):
                    skipped = len(ref_images) - len(valid_photo_refs)
                    progress(62, f"Pass 1 complete ({len(valid_photo_refs)}/{len(ref_images)}; skipped {skipped})")
                    ref_images = valid_photo_refs

                # ==========================================
                # PASS 2: GEOMETRIC
                # ==========================================
                if profile.get("geom_consistency", False) or profile.get("name") == "FAST_QUALITY":
                    progress(70, f"Running COLMAP patch_match_stereo PASS 2 (Geometric) ({profile['name']})")

                    # Parse sparse track overlap AND camera centers to avoid zero-baseline pairs
                    points_map = {}
                    centers_map = {}
                    img_txt = work_dir / "sparse_txt" / "images.txt"

                    if img_txt.exists():
                        lines = img_txt.read_text().splitlines()
                        i = 0
                        while i < len(lines):
                            header = lines[i].strip()
                            i += 1
                            if not header or header.startswith("#"):
                                continue
                            parts = header.split()
                            if len(parts) >= 10:
                                qw, qx, qy, qz = (float(parts[1]), float(parts[2]), float(parts[3]), float(parts[4]))
                                tx, ty, tz = (float(parts[5]), float(parts[6]), float(parts[7]))
                                R = np.array(
                                    [
                                        [1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
                                        [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
                                        [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)],
                                    ],
                                    dtype=float,
                                )
                                name = parts[9]
                                centers_map[name] = -R.T @ np.array([tx, ty, tz], dtype=float)
                                pts_line = lines[i].strip()
                                i += 1
                                pts_parts = pts_line.split()
                                pt_ids = {
                                    int(pts_parts[j]) for j in range(2, len(pts_parts), 3) if int(pts_parts[j]) != -1
                                }
                                points_map[name] = pt_ids

                    scene_diag = 0.0
                    if len(centers_map) >= 2:
                        c_arr = np.array(list(centers_map.values()), dtype=float)
                        scene_diag = float(np.linalg.norm(np.ptp(c_arr, axis=0)))
                    min_baseline = max(1e-4, scene_diag * 0.012) if scene_diag > 0 else 0.0

                    cfg_lines_geom = []
                    source_counts = []
                    num_views = eff_num_views

                    for img in ref_images:
                        cfg_lines_geom.append(f"{img}")

                        img_pts = points_map.get(img, set())
                        c_img = centers_map.get(img)
                        separated = []
                        fallback = []
                        for other in ref_images:
                            if other == img:
                                continue
                            shared = len(img_pts.intersection(points_map.get(other, set())))
                            c_other = centers_map.get(other)
                            baseline = (
                                float(np.linalg.norm(c_img - c_other))
                                if (c_img is not None and c_other is not None)
                                else min_baseline
                            )
                            entry = (shared, -abs(ref_images.index(img) - ref_images.index(other)), other)
                            if min_baseline <= 0 or baseline >= min_baseline:
                                separated.append(entry)
                            else:
                                fallback.append(entry)

                        separated.sort(reverse=True)
                        fallback.sort(reverse=True)
                        ranked = (
                            separated
                            if len([e for e in separated if e[0] > 0]) >= min(num_views, 4)
                            else (separated + fallback)
                        )
                        best_sources = [x[2] for x in ranked[:num_views]]

                        source_counts.append(len(best_sources))
                        if len(best_sources) == 0:
                            raise RuntimeError(f"Zero valid sources for {img} during geometric pass")

                        cfg_lines_geom.append(", ".join(best_sources))

                    geom_cfg_path = stereo_dir / "patch-match-geometric.cfg"
                    geom_cfg_path.write_text("\n".join(cfg_lines_geom))
                    shutil.copyfile(str(geom_cfg_path), str(stereo_dir / "patch-match.cfg"))

                    # Log source counts
                    if source_counts:
                        import statistics

                        print(
                            f"Geometric pass sources - min: {min(source_counts)}, median: {statistics.median(source_counts)}, max: {max(source_counts)}"
                        )

                    cmd_pm_geom = [
                        colmap_exe,
                        "patch_match_stereo",
                        "--workspace_path",
                        str(dense_dir),
                        "--workspace_format",
                        "COLMAP",
                        "--PatchMatchStereo.max_image_size",
                        str(pm_max_size),
                        "--PatchMatchStereo.geom_consistency",
                        "1",
                        "--PatchMatchStereo.window_radius",
                        str(eff_window_radius),
                        "--PatchMatchStereo.window_step",
                        str(eff_window_step),
                        "--PatchMatchStereo.num_iterations",
                        str(eff_num_iterations),
                        "--PatchMatchStereo.filter_min_ncc",
                        "0.03",
                        "--PatchMatchStereo.filter_min_triangulation_angle",
                        min_tri_angle,
                        "--PatchMatchStereo.filter_geom_consistency_max_cost",
                        "2.0",
                        "--PatchMatchStereo.cache_size",
                        cache_gb,
                    ]
                    r_pm_geom = subprocess.run(cmd_pm_geom, check=True, capture_output=True, text=True, env=env)
                    with open(dense_dir / "pm_geom_log.txt", "w") as f:
                        f.write(r_pm_geom.stdout + "\n" + r_pm_geom.stderr)

                    # Verify Geometric Output (size check catches 0-byte/truncated maps)
                    valid_geom_refs = [
                        img
                        for img in ref_images
                        if _is_valid_bin_map(depth_dir / f"{img}.geometric.bin")
                        and _is_valid_bin_map(normal_dir / f"{img}.geometric.bin")
                    ]
                    if len(valid_geom_refs) < max(3, int(len(ref_images) * 0.7)):
                        raise RuntimeError(
                            f"Pass 2 Geometric failed: only {len(valid_geom_refs)}/{len(ref_images)} depth maps written"
                        )

                t_patchmatch = round(time.monotonic() - t_pm0, 1)

                # 3. Stereo Fusion
                progress(85, f"Running COLMAP stereo_fusion ({profile['name']} profile)")
                used_min_pixels = (
                    2
                    if (profile["name"] == "FAST_QUALITY" and not is_dense_flight)
                    else min(int(profile.get("min_num_pixels", 3)), 3)
                )
                fused_ply = dense_dir / "fused.ply"
                input_type = "geometric" if profile["geom_consistency"] else "photometric"
                cmd_fusion = [
                    colmap_exe,
                    "stereo_fusion",
                    "--workspace_path",
                    str(dense_dir),
                    "--workspace_format",
                    "COLMAP",
                    "--input_type",
                    input_type,
                    "--output_path",
                    str(fused_ply),
                    "--StereoFusion.min_num_pixels",
                    str(used_min_pixels),
                    "--StereoFusion.max_reproj_error",
                    "3.5",
                    "--StereoFusion.max_depth_error",
                    "0.04",
                    "--StereoFusion.max_normal_error",
                    "20",
                    "--StereoFusion.check_num_images",
                    "50",
                    "--StereoFusion.cache_size",
                    cache_gb,
                ]
                t_f0 = time.monotonic()
                r_fusion = subprocess.run(cmd_fusion, check=True, capture_output=True, text=True, env=env)
                with open(dense_dir / "fusion_log.txt", "w") as f:
                    f.write(r_fusion.stdout + "\n" + r_fusion.stderr)

                if fused_ply.exists():
                    import trimesh

                    pc = trimesh.load(str(fused_ply))
                    points = np.array(pc.vertices)
                    colors = np.array(pc.visual.vertex_colors[:, :3])
                    # Adaptive fallback: if strict min_num_pixels missed outer trees/surroundings on UAV video,
                    # re-fuse at min_num_pixels=2 so dense meshing covers the full visible scene.
                    min_target_pts = max(450000, len(sfm["poses"]) * 12000)
                    if len(points) < min_target_pts and used_min_pixels > 2:
                        used_min_pixels = 2
                        progress(88, "Re-fusing dense cloud at min_num_pixels=2 for fuller surface coverage")
                        cmd_fusion_relaxed = list(cmd_fusion)
                        cmd_fusion_relaxed[cmd_fusion_relaxed.index("--StereoFusion.min_num_pixels") + 1] = "2"
                        r_fusion2 = subprocess.run(
                            cmd_fusion_relaxed, check=True, capture_output=True, text=True, env=env
                        )
                        with open(dense_dir / "fusion_log.txt", "a") as f:
                            f.write("\n--- RELAXED FUSION (min_num_pixels=2) ---\n")
                            f.write(r_fusion2.stdout + "\n" + r_fusion2.stderr)
                        pc = trimesh.load(str(fused_ply))
                        points = np.array(pc.vertices)
                        colors = np.array(pc.visual.vertex_colors[:, :3])

                    # Collapse noisy double-stacked points when fusing photometric-only or oversized clouds.
                    if options.get("dedup_dense_points", True) and (
                        input_type == "photometric" or len(points) > 2_500_000
                    ):
                        from .dsm_surface import deduplicate_overlapping_points

                        points, colors, _ = deduplicate_overlapping_points(points, colors)

                    t_fusion = round(time.monotonic() - t_f0, 1)
                    depth_maps = (
                        list((dense_dir / "stereo" / "depth_maps").glob("*.bin"))
                        if (dense_dir / "stereo" / "depth_maps").exists()
                        else []
                    )
                    normal_maps = (
                        list((dense_dir / "stereo" / "normal_maps").glob("*.bin"))
                        if (dense_dir / "stereo" / "normal_maps").exists()
                        else []
                    )

                    support_status = "INSUFFICIENT"
                    if len(points) > 100000:
                        support_status = "GOOD"
                    elif len(points) > len(sfm["poses"]) * 50:
                        support_status = "MARGINAL"

                    return (
                        points,
                        colors,
                        {
                            "backend": "COLMAP_PATCHMATCH",
                            "colmap_exe": colmap_exe,
                            "dense_workspace": str(dense_dir),
                            "profile": profile["name"],
                            "geom_consistency": profile["geom_consistency"],
                            "fusion_min_num_pixels": used_min_pixels,
                            "raw_points": len(points),
                            "depth_maps_generated": len(depth_maps),
                            "normal_maps_generated": len(normal_maps),
                            "dense_support_confidence": {
                                "formula": "Number of consistent stereo views observing a point",
                                "median_support": "Preserved in COLMAP binary workspace (fused.ply header lacks per-point view count)",
                                "support_status": support_status,
                            },
                            "subprocess_timings": {
                                "undistort_s": t_undistort,
                                "patchmatch_s": t_patchmatch,
                                "fusion_s": t_fusion,
                            },
                        },
                    )

            except subprocess.CalledProcessError:
                progress(86, f"COLMAP {profile['name']} profile failed (possibly OOM).")
                if attempt == len(profiles) - 1:
                    progress(87, "All COLMAP profiles exhausted. Falling back to CPU.")
                    return CPUFallbackDenseBackend(
                        fallback_reason="COLMAP sparse workspace not found or all profiles failed"
                    ).run(sfm, k, directory, work_dir, options, geo, progress)

        return CPUFallbackDenseBackend(fallback_reason="COLMAP sparse workspace not found or all profiles failed").run(
            sfm, k, directory, work_dir, options, geo, progress
        )


def execute_dense(
    sfm: Dict[str, Any],
    k: Any,
    directory: Path,
    work_dir: Path,
    options: Dict[str, Any],
    geo: Dict[str, Any],
    progress: Any,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:

    # Disk Space Precheck
    try:
        total, used, free = shutil.disk_usage(str(work_dir))
        # Estimate: 50MB per frame for workspace
        required = len(sfm["poses"]) * 50 * 1024 * 1024
        if free < required:
            raise RuntimeError(
                f"Insufficient disk space for dense reconstruction. Required: {required / 1024**2:.1f} MB, Free: {free / 1024**2:.1f} MB"
            )
    except RuntimeError as e:
        raise e
    except Exception:
        pass

    # Simple check for CUDA/COLMAP
    from .colmap import resolve_colmap_executable

    colmap_exe = resolve_colmap_executable()
    import os

    has_colmap = colmap_exe is not None and os.path.exists(colmap_exe)

    backend: DenseBackend
    if options.get("use_gpu", True):
        if not has_colmap:
            raise RuntimeError(
                "CRITICAL ERROR: colmap.exe is missing from your computer! The GPU engine cannot run without it."
            )
        backend = ColmapPatchMatchBackend()
    else:
        backend = CPUFallbackDenseBackend()
    points, colors, report = backend.run(sfm, k, directory, work_dir, options, geo, progress)
    if len(points) > 0:
        import open3d as o3d
        import trimesh

        trimesh.points.PointCloud(points, colors=colors).export(work_dir / "outputs" / "dense_raw.ply")

        pcd = o3d.geometry.PointCloud()
        pcd.points = o3d.utility.Vector3dVector(points)
        pcd.colors = o3d.utility.Vector3dVector(colors.astype(float) / 255.0)

        # Mild statistical outlier removal so distant surrounding trees/buildings are preserved
        cl, ind = pcd.remove_statistical_outlier(nb_neighbors=20, std_ratio=3.0)
        filtered_points = np.asarray(cl.points)
        filtered_colors = (np.asarray(cl.colors) * 255.0).astype(np.uint8)

        report["filtered_points"] = len(filtered_points)
        report["removed_points"] = len(points) - len(filtered_points)
        return filtered_points, filtered_colors, report

    return points, colors, report
