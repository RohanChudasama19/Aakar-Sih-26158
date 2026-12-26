import json
import shutil
import time
from pathlib import Path

import numpy as np

from ..schemas import intrinsics, metadata, telemetry
from . import exports, georef, mesh, preprocess, semantic


class ReadinessBlockedError(Exception):
    def __init__(self, report):
        self.report = report
        super().__init__("Reconstruction blocked by readiness gate")


STAGES = {
    "A": "Ingest & preprocess",
    "B": "Pose estimation & GPS alignment",
    "C": "Dense reconstruction",
    "D": "Mesh extraction & texturing",
    "E": "Semantic layer",
    "F": "Export packaging & scene report",
}


def clean(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value


def _build_hardware_info() -> dict:
    """Return actual hardware info including real GPU from nvidia-smi."""
    import platform as _platform

    _g = _detect_gpu_info()
    return {
        "cpu": _platform.processor() or _platform.machine(),
        "gpu": _g.get("name", "unknown"),
        "gpu_driver": _g.get("driver", "unknown"),
        "vram_total_mib": _g.get("vram_total_mib"),
        "benchmark_verified": bool(_g),
    }


def _detect_gpu_info() -> dict:
    """Query nvidia-smi for actual GPU name/driver/VRAM. Returns empty dict if unavailable."""
    import subprocess as _sp

    try:
        r = _sp.run(
            ["nvidia-smi", "--query-gpu=name,driver_version,memory.total,memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.returncode == 0 and r.stdout.strip():
            parts = [p.strip() for p in r.stdout.strip().split(",")]
            return {
                "name": parts[0] if len(parts) > 0 else "unknown",
                "driver": parts[1] if len(parts) > 1 else "unknown",
                "vram_total_mib": int(parts[2]) if len(parts) > 2 else None,
                "vram_used_at_start_mib": int(parts[3]) if len(parts) > 3 else None,
            }
    except Exception:
        pass
    return {}


def run_pipeline(input_dir, work, options=None, callback=None):
    input_dir, work = Path(input_dir), Path(work)
    work.mkdir(parents=True, exist_ok=True)
    out = work / "outputs"
    out.mkdir(exist_ok=True)
    opts = dict(options or {})
    start = time.monotonic()
    stages = {}
    events = []
    current = "A"
    stage_start = start
    sub_stages: dict = {}

    import contextlib as _contextlib

    @_contextlib.contextmanager
    def timed(name: str):
        """Record wall-clock duration of a named sub-stage."""
        t0 = time.monotonic()
        try:
            yield
        finally:
            sub_stages[name] = round(time.monotonic() - t0, 3)

    def progress(p, message):
        e = {
            "stage": current,
            "progress": round(p, 1),
            "message": message,
            "elapsed_sec": round(time.monotonic() - start, 2),
        }
        events.append(e)
        with (work / "events.jsonl").open("a") as f:
            f.write(json.dumps(e) + "\n")
        if callback:
            callback(current, p, message)

    def stage(code, p):
        nonlocal current, stage_start
        if code != current:
            stages[current] = {"elapsed_sec": round(time.monotonic() - stage_start, 3), "status": "completed"}
        current = code
        stage_start = time.monotonic()
        progress(p, STAGES[code])

    video = next((p for p in input_dir.glob("video.*")), None)
    if video is None:
        raise ValueError("Missing video")
    if (input_dir / "flight.json").exists():
        meta = metadata(input_dir / "flight.json")
    else:
        from ..schemas import derive_metadata_from_video

        meta = derive_metadata_from_video(video, out_path=input_dir / "flight.json")
    gps = telemetry(input_dir / "gps.csv") if (input_dir / "gps.csv").exists() else []
    override = (
        json.loads((input_dir / "intrinsics.json").read_text()) if (input_dir / "intrinsics.json").exists() else None
    )

    stage("A", 1)

    # Run combined Readiness Analysis and Preprocessing
    progress(2, "Running input quality and readiness analysis")

    import app.schemas as schemas

    k_test = None
    try:
        k_test = schemas.intrinsics(meta, 960, 540, override)
    except Exception:
        pass

    with timed("frame_extraction"):
        ready_report, info = preprocess.extract(video, work / "frames", opts, gps, meta, k_test, progress)

    (out / "cv_quality_report.json").write_text(json.dumps(ready_report, indent=2))

    lines = [
        "RECONSTRUCTION READINESS REPORT",
        f"Status: {ready_report['status']}",
        f"Score: {ready_report['scores']['overall_readiness_score']:.1f}",
        "",
    ]
    if ready_report["blocking_reasons"]:
        lines.extend(["BLOCKING REASONS:", *[f"- {r}" for r in ready_report["blocking_reasons"]], ""])
    if ready_report["warnings"]:
        lines.extend(["WARNINGS:", *[f"- {r}" for r in ready_report["warnings"]], ""])
    if ready_report.get("recommendations"):
        lines.extend(["RECOMMENDATIONS:", *[f"- {r}" for r in ready_report["recommendations"]], ""])
    (out / "cv_quality_report.txt").write_text("\n".join(lines))

    if ready_report["status"] == "NOT_READY":
        raise ReadinessBlockedError(ready_report)

    if ready_report["status"] == "WARNING":
        progress(5, "Readiness analysis produced warnings. Proceeding.")
    else:
        progress(5, "Readiness analysis passed.")

    camera = intrinsics(meta, info["width"], info["height"], override)

    # Save camera artifact
    (out / "camera_model.json").write_text(json.dumps(clean(camera.to_dict()), indent=2))

    if abs(info["fps"] - float(meta["video_fps"])) > max(0.1, info["fps"] * 0.02):
        raise ValueError(
            "Flight metadata FPS differs from the decoded video; telemetry frame alignment would be unreliable"
        )
    if abs(info["duration_sec"] - float(meta["video_duration_sec"])) > max(1.0, info["duration_sec"] * 0.02):
        raise ValueError("Flight metadata duration differs from decoded video")
    from datetime import datetime

    start_utc = datetime.fromisoformat(meta["start_time_utc"].replace("Z", "+00:00")).timestamp()
    info["start_time_utc"] = start_utc

    if gps:
        for sample in gps:
            if abs(sample["time"] - start_utc - sample["frame"] / info["fps"]) > max(0.25, 2 / info["fps"]):
                raise ValueError("GPS UTC/frame values are inconsistent with the video FPS and flight start time")

    # Undistort images if needed
    import cv2

    from ..camera import Undistorter

    undistorter = Undistorter(camera)
    if any(camera.distortion):
        progress(10, "Undistorting extracted frames")
        undistorted_dir = work / "undistorted_frames"
        undistorted_dir.mkdir(exist_ok=True)
        undistorted_originals_dir = work / "undistorted_originals"
        undistorted_originals_dir.mkdir(exist_ok=True)

        for f in info["frames"]:
            # Undistort processed frames
            frame_path = work / "frames" / f["name"]
            img = cv2.imread(str(frame_path))
            if img is not None:
                img_u = undistorter.undistort_image(img)
                cv2.imwrite(str(undistorted_dir / f["name"]), img_u)

            # Undistort original frames
            orig_path = work / "originals" / f["name"]
            img_orig = cv2.imread(str(orig_path))
            if img_orig is not None:
                img_orig_u = undistorter.undistort_image(img_orig)
                cv2.imwrite(str(undistorted_originals_dir / f["name"]), img_orig_u)

        # Replace directory pointers for downstream stages
        frames_dir = undistorted_dir
        originals_dir = undistorted_originals_dir
        active_camera = undistorter.get_undistorted_camera()
    else:
        frames_dir = work / "frames"
        originals_dir = work / "originals"
        active_camera = camera

    k = active_camera.to_matrix()

    stage("B", 20)
    from .sfm_backend import execute_sfm

    force_cpu = not (opts.get("engine", "") or "").lower().startswith("colmap")

    with timed("sfm"):
        reconstruction = execute_sfm(frames_dir, info, active_camera, progress, force_cpu=force_cpu, options=opts)

    # Write SfM Report
    sfm_report = reconstruction.get("sfm_report", {})
    (out / "sfm_report.json").write_text(json.dumps(clean(sfm_report), indent=2))

    lines = [
        "STRUCTURE FROM MOTION (SFM) REPORT",
        f"Backend: {sfm_report.get('backend')}",
        f"Mapper Strategy: {sfm_report.get('mapper_strategy')}",
        f"Registered Cameras: {sfm_report.get('registered_cameras')}/{sfm_report.get('input_frames')} ({sfm_report.get('registration_ratio', 0) * 100:.1f}%)",
        f"Sparse Points: {sfm_report.get('sparse_point_count')}",
        f"Median Reprojection Error: {sfm_report.get('median_reprojection_error_px', 0.0):.3f} px",
        f"Median Track Length: {sfm_report.get('median_track_length', 0.0)}",
        f"BA Backend: {sfm_report.get('ba_backend')}",
        f"SfM Runtime: {sfm_report.get('sfm_runtime_sec', 0.0):.1f} s",
        "",
    ]
    if "fallback_reason" in sfm_report:
        lines.append(f"Fallback Reason: {sfm_report['fallback_reason']}")

    (out / "sfm_report.txt").write_text("\n".join(lines))

    with timed("georef"):
        geo = (
            georef.align(reconstruction, info, gps, input_dir)
            if gps
            else {
                "valid": False,
                "reason": "No GPS telemetry provided.",
                "rmse_m": None,
                "position_source": "RELATIVE",
                "metric_state": "RELATIVE",
            }
        )
    if geo.get("metric_state") == "RELATIVE" and opts.get("auto_level_relative", True):
        from .orientation import level_reconstruction

        level_stats = level_reconstruction(reconstruction, geo, work_dir=work)
        sfm_report["leveled_z_up"] = bool(level_stats.get("applied"))
        if level_stats.get("applied"):
            sfm_report["level_tilt_angle_deg"] = level_stats.get("tilt_angle_deg")
            (out / "sfm_report.json").write_text(json.dumps(clean(sfm_report), indent=2))
    np.savez_compressed(work / "sparse.npz", points=reconstruction["points"], colors=reconstruction["colors"])
    (work / "poses.json").write_text(json.dumps(clean(reconstruction["poses"])))
    (work / "alignment.json").write_text(json.dumps(clean(geo), indent=2))

    # Optional calibrated IMU orientation consistency check (strictly blocked without extrinsics)
    imu_fusion_report = None
    imu_csv = input_dir / "imu.csv"
    imu_ext = input_dir / "imu_camera_extrinsics.json"
    if imu_csv.exists() and imu_ext.exists():
        from .sensor_fusion import fuse_imu_orientation_priors

        start_utc = float(info.get("start_time_utc", 0.0))
        frame_times = {
            idx: start_utc + float(info["frames"][idx]["time_sec"])
            for idx in reconstruction["poses"]
            if 0 <= int(idx) < len(info.get("frames", []))
        }
        imu_fusion_report = fuse_imu_orientation_priors(reconstruction["poses"], imu_csv, imu_ext, frame_times)
        (out / "imu_fusion_report.json").write_text(json.dumps(clean(imu_fusion_report), indent=2))

    # Progressive Fast Preview: emit leveled/aligned sparse cloud + cameras before dense MVS
    fast_preview_report = None
    if opts.get("fast_preview", True):
        try:
            from .viewer_artifacts import generate_fast_preview

            fast_preview_report = generate_fast_preview(out, reconstruction, geo, time.monotonic() - start)
            if fast_preview_report.get("ready"):
                progress(
                    42,
                    f"Fast preview ready ({fast_preview_report['point_count']} pts, "
                    f"{fast_preview_report['camera_count']} cams)",
                )
        except Exception:
            pass

    stage("C", 43)
    from .dense_backend import execute_dense

    with timed("dense"):
        points, colors, dense_report = execute_dense(reconstruction, k, frames_dir, work, opts, geo, progress)
    depth_model_path = input_dir / "depth.onnx"
    if not depth_model_path.exists():
        repo_depth = Path("models/depth/model.onnx")
        if repo_depth.exists() and opts.get("enable_depth_completion", False):
            depth_model_path = repo_depth
    if depth_model_path.exists():
        from .depth import infer

        dense_report["custom_depth"] = infer(
            depth_model_path,
            reconstruction,
            k,
            originals_dir,
            out,
            progress,
            depth_mode=str(opts.get("depth_mode", "metric_depth")),
        )

    np.savez_compressed(work / "dense.npz", points=points, colors=colors)

    import trimesh

    if len(points) > 0:
        _pc_path = out / "dense_filtered.ply"
        trimesh.points.PointCloud(points, colors=colors).export(_pc_path)
        shutil.copy2(str(_pc_path), str(out / "dense_relative.ply"))  # avoid re-serializing identical data
        if geo["valid"]:
            from .exports import transform

            local = transform(points, geo)
            absolute = local + geo["origin"]
            trimesh.points.PointCloud(absolute, colors=colors).export(out / "dense_metric.ply")

    stage("D", 62)
    mesh_opts = {**opts}
    if dense_report.get("dense_workspace"):
        mesh_opts["dense_workspace"] = dense_report["dense_workspace"]
    with timed("mesh"):
        surface, mesh_report = mesh.build_mesh(
            points, colors, geo, reconstruction, k, originals_dir, out_dir=out, options=mesh_opts
        )
    stage("E", 78)
    with timed("semantics"):
        semantic_report = semantic.classify(
            points, colors, geo, surface, out, sfm=reconstruction, k=k, directory=originals_dir, options=opts
        )

    stage("F", 93)
    # Load semantic labels for export if available
    point_labels = None
    labels_file = out / "semantic_labels.npz"
    if labels_file.exists():
        try:
            with np.load(labels_file) as d:
                point_labels = d["point_labels"]
        except Exception:
            pass

    # Generate compact viewer artifacts (sparse PLY, display cloud, confidence mesh, semantic copy)
    try:
        from .viewer_artifacts import generate_all_viewer_artifacts

        generate_all_viewer_artifacts(
            out_dir=out,
            reconstruction=reconstruction,
            dense_points=points,
            dense_colors=colors,
            mesh=surface,
        )
    except Exception as _va_err:
        import warnings

        warnings.warn(f"Viewer artifact generation failed (non-fatal): {_va_err}")

    with timed("exports"):
        export_report = exports.export_all(surface, points, colors, geo, out, point_labels=point_labels)

    acc_report = None
    checkpoints_file = input_dir / "checkpoints.csv"
    if checkpoints_file.exists() and geo.get("valid") and (out / "mesh_filtered.ply").exists():
        try:
            from . import accuracy_validation

            acc_report = accuracy_validation.validate(
                geo, out / "mesh_filtered.ply", checkpoints_file, already_local=True
            )
            reports_dir_pre = out / "reports"
            reports_dir_pre.mkdir(exist_ok=True)
            (reports_dir_pre / "accuracy_report.json").write_text(json.dumps(clean(acc_report), indent=2))
        except Exception as _acc_err:
            import warnings as _warnings

            _warnings.warn(f"Independent accuracy validation failed (non-fatal): {_acc_err}")

    elapsed = time.monotonic() - start
    stages["F"] = {"elapsed_sec": round(time.monotonic() - stage_start, 3), "status": "completed"}
    warnings = [
        "This build uses geometric SfM + stereo, not trained Gaussian Splatting/InstantSplat.",
        "GPS alignment RMSE is a fit residual, not independently verified spatial accuracy.",
        "Unseen surfaces are not reconstructed. Frame registration is not a surface coverage measurement.",
        f"Texturing: {mesh_report.get('seam_reduction_method', 'Per-face camera projection')}.",
        f"Meshing: {mesh_report.get('method', '3D surface reconstruction')}; surface support is not proof of observed completeness.",
        "Semantic classes are unvalidated color/height heuristics."
        if semantic_report.get("semantic_backend") == "HEURISTIC_FALLBACK"
        else "Semantic classes are generated by a 2D->3D ONNX segmentation model without scene-specific ground truth validation.",
        "No learned deblurring: blurred frames are rejected to avoid invented detail.",
    ]
    if mesh_report["surface_quality"] != "CONNECTED_SURFACE_ESTIMATE":
        warnings.append(
            "Surface quality is insufficient: "
            + mesh_report["surface_quality"]
            + ". Processing completion does not mean a realistic model was recovered."
        )
    if not info["dynamic_masking"]:
        warnings.append("Dynamic segmentation disabled: semantic segmentation ONNX weights unavailable or disabled.")
    if info["truncated"]:
        warnings.append(
            "Frame budget reached before end of clip; visible-scene coverage is incomplete. Increase max_frames."
        )
    if not geo["valid"]:
        warnings.append(geo["reason"])
    if (input_dir / "imu.csv").exists() and not (
        imu_fusion_report and imu_fusion_report.get("status") == "ACTIVE"
    ):
        warnings.append(
            "IMU was archived but is not fused: this build has no calibrated IMU-to-camera extrinsics/time-offset estimator."
        )
    if any(
        "FAILED" in str(s) or "NOT_AVAILABLE" in str(s) for s in export_report.get("validation_results", {}).values()
    ):
        warnings.append("Some exports are unavailable or failed validation; consult manifest.json.")
    report = {
        "application": "AAKAR",
        "build_tier": "reduced_fidelity_reference_implementation",
        "mission": meta["mission_name"],
        "synthetic_input": bool(meta.get("synthetic", False)),
        "status": "completed_with_limitations",
        "processing_time_sec": round(elapsed, 3),
        "video_duration_sec": info["duration_sec"],
        "engine": reconstruction["engine"],
        "backends": {
            "SFM_BACKEND": sfm_report.get("backend", "unknown"),
            "DENSE_BACKEND": dense_report.get("backend", "unknown"),
            "COLMAP_EXECUTABLE": sfm_report.get("colmap_exe", "") or dense_report.get("colmap_exe", ""),
            "GPU_FEATURE_EXTRACTION": opts.get("use_gpu", True) and "COLMAP" in sfm_report.get("backend", ""),
            "GPU_MATCHING": opts.get("use_gpu", True) and "COLMAP" in sfm_report.get("backend", ""),
            "GPU_PATCHMATCH": "COLMAP_PATCHMATCH" in dense_report.get("backend", ""),
            "FALLBACK_REASON": sfm_report.get("fallback_reason", "") or dense_report.get("fallback_reason", ""),
        },
        "hardware": _build_hardware_info(),
        "targets": {
            "processing_time": {
                "target": "< 15 min for a 10-min video",
                "measured_sec": round(elapsed, 3),
                "ten_minute_benchmark_passed": (elapsed < 900.0) if info["duration_sec"] >= 595.0 else None,
                "reason": (
                    f"Measured {elapsed:.1f}s for {info['duration_sec']:.1f}s input (target < 900s)"
                    if info["duration_sec"] >= 595.0
                    else "Only this input was timed; no extrapolation to 10 minutes"
                ),
            },
            "spatial_accuracy": {
                "target": "<= 1 m",
                "position_source": geo.get("position_source", "UNKNOWN"),
                "gps_alignment_rmse_m": geo.get("rmse_m") if geo.get("position_source") != "GCP" else None,
                "gcp_alignment_rmse_m": geo.get("rmse_m") if geo.get("position_source") == "GCP" else None,
                "gcp_geometry_quality": geo.get("gcp_report", {}).get("geometry_quality")
                if geo.get("position_source") == "GCP"
                else None,
                "independent_error_m": acc_report.get("rmse_3d_m") if acc_report else geo.get("checkpoint_rmse_3d"),
                "passed": (
                    acc_report.get("status") == "PASSED"
                    if acc_report and acc_report.get("status") in ("PASSED", "FAILED")
                    else None
                ),
                "reason": (
                    acc_report.get("reason", f"Checkpoint validation status: {acc_report.get('status')}")
                    if acc_report
                    else "Requires independent checkpoints; GPS/GCP fit residual is not validation truth"
                ),
            },
            "coverage": {
                "target": "Full visible-scene coverage",
                "registered_frames": len(reconstruction["poses"]),
                "selected_frames": len(info["frames"]),
                "registered_frames_pct": round(100 * len(reconstruction["poses"]) / len(info["frames"]), 2),
                "surface_coverage_pct": None,
                "passed": None,
            },
        },
        "metric_state": geo.get("metric_state", "RELATIVE"),
        "reprojection_rmse_px": reconstruction["reprojection_rmse_px"],
        "alignment": clean(geo),
        "preprocessing": {k: v for k, v in info.items() if k != "frames"},
        "sfm": sfm_report,
        "dense": dense_report,
        "mesh": mesh_report,
        "semantics": semantic_report,
        "exports": export_report,
        "stages": stages,
        "sub_stages": sub_stages,
        "warnings": warnings,
        "confidence": {
            "kind": "evidence indicators, not a calibrated probability",
            "registered_fraction": len(reconstruction["poses"]) / max(1, len(info["frames"])),
            "independent_accuracy_validated": bool(acc_report and acc_report.get("status") in ("PASSED", "FAILED")),
        },
        **({"fast_preview": fast_preview_report} if fast_preview_report else {}),
        **({"imu_fusion": imu_fusion_report} if imu_fusion_report else {}),
        **({"accuracy_validation": acc_report} if acc_report else {}),
    }
    reports_dir = out / "reports"
    reports_dir.mkdir(exist_ok=True)

    # Move other reports into reports_dir (optional cleanup)
    for rep in ["cv_quality_report.json", "cv_quality_report.txt", "sfm_report.json", "sfm_report.txt"]:
        if (out / rep).exists():
            shutil.move(str(out / rep), str(reports_dir / rep))

    (out / "mission_report.json").write_text(json.dumps(clean(report), indent=2, allow_nan=False))
    try:
        from .heatmap_engine import generate_mission_heatmaps

        generate_mission_heatmaps(work.parent.name, str(work.parent.parent))
    except Exception as _hm_err:
        import warnings as _warnings

        _warnings.warn(f"Heatmap generation failed (non-fatal): {_hm_err}")
    lines = [
        "AAKAR SCENE REPORT",
        str(meta["mission_name"]),
        f"Processing: {elapsed:.2f} s",
        f"Metric state: {report['metric_state']}",
        f"Registered cameras: {len(reconstruction['poses'])}/{len(info['frames'])}",
        f"GPS alignment residual: {geo.get('rmse_m', 'N/A')} m (NOT independent accuracy)",
        "",
        *warnings,
    ]
    (out / "mission_report.txt").write_text("\n".join(lines))
    progress(99, "Packaging model, texture dependencies and reports")
    deliverables_dir = work / f"mission_{meta.get('mission_name', 'unknown')}_deliverables"
    deliverables_dir.mkdir(exist_ok=True)
    for folder in ["mesh", "pointcloud", "geospatial", "reports"]:
        if (out / folder).exists():
            shutil.copytree(out / folder, deliverables_dir / folder, dirs_exist_ok=True)
    for file in ["manifest.json", "mission_report.json", "mission_report.txt"]:
        if (out / file).exists():
            shutil.copy2(out / file, deliverables_dir / file)

    with timed("zip_packaging"):
        shutil.make_archive(str(work / "artifacts"), "zip", deliverables_dir)
    progress(100, "Completed with reported limitations")
    return clean(report)
