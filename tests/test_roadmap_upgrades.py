"""Unit tests for fast preview, depth completion modes, and calibrated IMU fusion."""

import json
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from app.pipeline.depth import _fit_depth_scale, _resolve_model_hw
from app.pipeline.sensor_fusion import (
    FusionStatus,
    fuse_imu_orientation_priors,
    load_imu_camera_extrinsics,
)
from app.pipeline.viewer_artifacts import generate_fast_preview


def test_generate_fast_preview_writes_sparse_ply_and_status(tmp_path: Path):
    pts = np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 3.0], [2.0, -1.0, 0.5]], dtype=np.float32)
    cols = np.array([[255, 0, 0], [0, 255, 0], [0, 0, 255]], dtype=np.uint8)
    pose = np.c_[np.eye(3), np.array([1.0, 2.0, 3.0])]
    recon = {"points": pts, "colors": cols, "poses": {0: pose}}
    geo = {"metric_state": "RELATIVE", "leveled_z_up": True}

    status = generate_fast_preview(tmp_path, recon, geo, elapsed_sec=1.25)
    assert status["ready"] is True
    assert status["point_count"] == 3
    assert status["camera_count"] == 1
    assert status["leveled_z_up"] is True
    assert (tmp_path / "preview" / "sparse_preview.ply").exists()
    assert (tmp_path / "preview" / "cameras.json").exists()
    saved = json.loads((tmp_path / "preview" / "preview_status.json").read_text(encoding="utf-8"))
    assert saved["elapsed_sec"] == 1.25


def test_generate_fast_preview_handles_empty_points(tmp_path: Path):
    status = generate_fast_preview(tmp_path, {"points": np.empty((0, 3)), "poses": {}}, {}, elapsed_sec=0.5)
    assert status["ready"] is False
    assert (tmp_path / "preview" / "preview_status.json").exists()


def test_depth_resolve_hw_and_fit_modes():
    assert _resolve_model_hw([1, 3, 256, 384]) == (256, 384)
    assert _resolve_model_hw([1, 3, "h", "w"], default_size=518) == (518, 518)
    with pytest.raises(ValueError):
        _resolve_model_hw([1, 3, 16, 16])

    rng = np.random.default_rng(7)
    z_true = rng.uniform(5.0, 50.0, size=100)

    # Metric positive Z depth (up to scale)
    pred_metric = z_true / 2.5
    fit_m = _fit_depth_scale(pred_metric, z_true, "metric_depth")
    assert fit_m is not None
    assert fit_m[0] == pytest.approx(2.5, rel=1e-4)
    assert fit_m[2] < 1e-4

    # Affine-invariant inverse depth (Depth Anything V2 / MiDaS style)
    pred_inv = 0.8 * (1.0 / z_true) + 0.05
    fit_i = _fit_depth_scale(pred_inv, z_true, "relative_inverse")
    assert fit_i is not None
    assert fit_i[2] < 1e-3


def test_imu_extrinsics_validation_and_fusion(tmp_path: Path):
    ext_path = tmp_path / "imu_camera_extrinsics.json"
    imu_csv = tmp_path / "imu.csv"

    r_cam_from_imu = Rotation.from_euler("z", 90.0, degrees=True).as_matrix()
    ext_path.write_text(
        json.dumps(
            {
                "orientation_convention": "ENU",
                "rotation_cam_from_imu": r_cam_from_imu.tolist(),
                "time_offset_sec": 0.0,
            }
        ),
        encoding="utf-8",
    )
    loaded = load_imu_camera_extrinsics(ext_path)
    assert loaded["orientation_convention"] == "ENU"

    # Build synthetic IMU attitude and matching visual camera rotations
    r_imu_0 = Rotation.from_euler("xyz", [5.0, -3.0, 20.0], degrees=True).as_matrix()
    r_imu_1 = Rotation.from_euler("xyz", [7.0, -1.0, 30.0], degrees=True).as_matrix()
    qx0, qy0, qz0, qw0 = Rotation.from_matrix(r_imu_0).as_quat()
    qx1, qy1, qz1, qw1 = Rotation.from_matrix(r_imu_1).as_quat()
    imu_csv.write_text(
        "timestamp,qw,qx,qy,qz\n"
        f"100.0,{qw0:.10f},{qx0:.10f},{qy0:.10f},{qz0:.10f}\n"
        f"102.0,{qw1:.10f},{qx1:.10f},{qy1:.10f},{qz1:.10f}\n",
        encoding="utf-8",
    )

    # Blocked without extrinsics
    blocked = fuse_imu_orientation_priors({0: np.c_[np.eye(3), np.zeros(3)]}, imu_csv, None, {0: 100.0})
    assert blocked["status"] == FusionStatus.BLOCKED_EXTRINSIC_MISSING.value

    # Active with exact calibrated match -> ~0 deg residual
    poses = {
        0: np.c_[r_cam_from_imu @ r_imu_0, np.zeros(3)],
        1: np.c_[r_cam_from_imu @ r_imu_1, np.zeros(3)],
    }
    res = fuse_imu_orientation_priors(poses, imu_csv, ext_path, {0: 100.0, 1: 102.0})
    assert res["status"] == FusionStatus.ACTIVE.value
    assert res["matched_frames"] == 2
    assert res["median_residual_deg"] == pytest.approx(0.0, abs=0.05)


def test_imu_extrinsics_rejects_bad_matrix(tmp_path: Path):
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps(
            {
                "orientation_convention": "ENU",
                "rotation_cam_from_imu": [[2.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="orthogonal"):
        load_imu_camera_extrinsics(bad)


def test_preview_api_endpoints_and_depth_script_check(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main_mod
    from scripts.download_depth_model import check_model

    jid = "11111111-2222-3333-4444-555555555555"
    preview_dir = tmp_path / jid / "work" / "outputs" / "preview"
    preview_dir.mkdir(parents=True)
    (preview_dir / "sparse_preview.ply").write_bytes(b"ply\nend_header\n")
    (preview_dir / "preview_status.json").write_text(
        json.dumps({"ready": True, "point_count": 42, "camera_count": 5, "elapsed_sec": 3.1, "leveled_z_up": True}),
        encoding="utf-8",
    )

    monkeypatch.setattr(main_mod, "DATA", tmp_path)
    monkeypatch.setattr(
        main_mod,
        "get_job",
        lambda job_id, include_reps=True: {"id": job_id, "status": "running", "name": "Test"},
    )

    client = TestClient(main_mod.app)
    resp = client.get(f"/api/jobs/{jid}/preview")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ready"] is True
    assert body["point_count"] == 42
    assert body["sparse_preview_url"] == f"/api/jobs/{jid}/preview/sparse_preview.ply"

    dl = client.get(body["sparse_preview_url"])
    assert dl.status_code == 200
    assert dl.content.startswith(b"ply")

    assert client.get(f"/api/jobs/{jid}/preview/secret.txt").status_code == 404
    assert check_model(tmp_path / "missing_depth.onnx") is False
