import tempfile
from pathlib import Path

import laspy
import numpy as np
import pytest
import rasterio
import trimesh

from app.pipeline.exports import ExportManager


@pytest.fixture
def dummy_data():
    points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float32)
    colors = np.array([[255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 255, 255]], dtype=np.uint8)
    labels = np.array([1, 2, 3, 6], dtype=np.uint8)
    mesh = trimesh.Trimesh(vertices=points, faces=[[0, 1, 2], [0, 2, 3]])
    geo = {
        "valid": True,
        "epsg": 32633,
        "origin": np.array([500000.0, 4600000.0, 100.0]),
        "scale": 1.0,
        "rotation": np.eye(3),
        "translation": np.zeros(3),
        "metric_state": "GEOREFERENCED",
    }
    return points, colors, labels, mesh, geo


def test_export_manager_validates_and_manifests(dummy_data):
    points, colors, labels, mesh, geo = dummy_data
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        manager = ExportManager(out, geo)

        manager.export_point_cloud(points, colors, point_labels=labels)
        manager.export_mesh(mesh)
        manager.export_geospatial(points, colors)

        manifest = manager.finalize()

        assert (out / "manifest.json").exists()

        # Verify sizes and checksums
        assert "cloud_metric.ply" in manifest["generated_files"]
        assert manifest["generated_files"]["cloud_metric.ply"]["size_bytes"] > 0
        assert len(manifest["generated_files"]["cloud_metric.ply"]["sha256"]) == 64

        # Verify validation states
        assert manifest["validation_results"]["PLY_METRIC"] == "VERIFIED"
        assert manifest["validation_results"]["GLB"] == "VERIFIED"
        assert manifest["validation_results"]["GLTF"] == "VERIFIED"
        assert manifest["validation_results"]["OBJ"] == "VERIFIED"
        assert manifest["validation_results"]["LAS"] == "VERIFIED"
        assert manifest["validation_results"]["GeoTIFF_DSM"] == "VERIFIED"

        # Verify deliverables_matrix has no duplicate formats (e.g. duplicate GLTF)
        import json

        matrix = json.loads((out / "reports/deliverables_matrix.json").read_text())
        formats = [row["Format"] for row in matrix]
        assert len(formats) == len(set(formats))
        assert set(formats) == {"GLB", "GLTF", "OBJ", "PLY", "LAS", "GeoTIFF", "FBX"}

        # Roundtrip LAS
        las_path = out / "pointcloud/cloud.las"
        assert las_path.exists()
        las_data = laspy.read(las_path)
        assert len(las_data.points) == 4
        # Verify CRS was preserved
        assert las_data.header.parse_crs().to_epsg() == geo["epsg"]

        # Verify DSM metadata
        dsm_path = out / "geospatial/dsm.tif"
        with rasterio.open(dsm_path) as src:
            assert src.crs.to_epsg() == geo["epsg"]
            assert src.count == 1
            assert src.width > 0
            assert src.height > 0

        # Verify GLB
        glb_path = out / "mesh/model.glb"
        reloaded_mesh = trimesh.load(glb_path)
        assert len(reloaded_mesh.geometry) > 0

        # Check that semantic labels mapped to LAS classification correctly
        # 1->2 (Ground), 2->11 (Road), 3->6 (Building), 6->1 (Infrastructure)
        expected_classes = [2, 11, 6, 1]
        np.testing.assert_array_equal(las_data.classification, expected_classes)


def test_files_endpoint_lists_exports_for_completed_with_limitations(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main_mod

    jid = "12345678-1234-1234-1234-1234567890ab"
    out_dir = tmp_path / jid / "work" / "outputs" / "mesh"
    out_dir.mkdir(parents=True)
    (out_dir / "model.glb").write_bytes(b"glTF-test")

    monkeypatch.setattr(main_mod, "DATA", tmp_path)
    monkeypatch.setattr(
        main_mod,
        "get_job",
        lambda job_id, include_reps=True: {"id": job_id, "status": "completed_with_limitations"},
    )
    client = TestClient(main_mod.app)
    resp = client.get(f"/api/jobs/{jid}/files")
    assert resp.status_code == 200
    items = resp.json()
    assert any(item["name"] == "mesh/model.glb" for item in items)


def test_export_mesh_handles_trimesh_and_scene_load(monkeypatch, dummy_data):
    _, _, _, mesh, geo = dummy_data
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        manager = ExportManager(out, geo)
        real_load = trimesh.load

        def load_as_trimesh(path, *args, **kwargs):
            loaded = real_load(path, *args, **kwargs)
            if isinstance(loaded, trimesh.Scene) and loaded.geometry:
                return next(iter(loaded.geometry.values()))
            return loaded

        monkeypatch.setattr(trimesh, "load", load_as_trimesh)
        manager.export_mesh(mesh)
        manifest = manager.finalize()

        assert manifest["validation_results"]["GLB"] == "VERIFIED"
        assert manifest["validation_results"]["GLTF"] == "VERIFIED"
        assert manifest["validation_results"]["OBJ"] == "VERIFIED"


def test_export_mesh_flags_empty_trimesh(monkeypatch, dummy_data):
    _, _, _, mesh, geo = dummy_data
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        manager = ExportManager(out, geo)
        monkeypatch.setattr(trimesh, "load", lambda *args, **kwargs: trimesh.Trimesh())
        manager.export_mesh(mesh)
        manifest = manager.finalize()

        assert manifest["validation_results"]["GLB"] == "FAILED_VALIDATION: Empty geometry"
        assert manifest["validation_results"]["GLTF"] == "FAILED_VALIDATION: Empty geometry"
        assert manifest["validation_results"]["OBJ"] == "FAILED_VALIDATION: Empty geometry"


def test_fbx_missing_and_env_override_discovery(monkeypatch, dummy_data):
    from app.pipeline import exports as exports_mod

    _, _, _, mesh, geo = dummy_data
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        monkeypatch.setattr(exports_mod, "_find_blender_executable", lambda: None)
        manager = ExportManager(out, geo)
        manager.export_mesh(mesh)
        manifest = manager.finalize()
        assert manifest["validation_results"]["FBX"] == "IMPLEMENTED_NOT_EXECUTED: Blender missing"

        fake_blender = out / "blender.exe"
        fake_blender.write_text("stub")
        monkeypatch.delenv("BLENDER_PATH", raising=False)
        monkeypatch.setenv("BLENDER_PATH", str(fake_blender))
        monkeypatch.undo()  # restore _find_blender_executable so BLENDER_PATH is tested directly
        monkeypatch.setenv("BLENDER_PATH", str(fake_blender))
        assert exports_mod._find_blender_executable() == str(fake_blender)
