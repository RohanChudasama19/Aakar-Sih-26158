from pathlib import Path

import cv2
import numpy as np
import trimesh

from app.pipeline import preprocess
from app.pipeline.semantic import CLASS_TO_ID, ModelSemanticBackend, classify
from app.pipeline.semantic_model import SemanticBackendState, SemanticPipeline, UAVidClass


def test_semantic_pipeline_accepts_str_and_path():
    p_str = SemanticPipeline("models/semantic/model.onnx")
    p_path = SemanticPipeline(Path("models/semantic/model.onnx"))
    assert p_str.state == SemanticBackendState.MODEL_SEGMENTATION
    assert p_path.state == SemanticBackendState.MODEL_SEGMENTATION


def test_model_semantic_backend_multiview_projection_and_fusion(tmp_path, monkeypatch):
    backend = ModelSemanticBackend("models/semantic/model.onnx")
    assert backend.ai.state == SemanticBackendState.MODEL_SEGMENTATION

    # Two views looking down +Z at Z=5 in SfM space, georeferenced with scale=2.0 and translation=[10, 0, 0]
    geo = {
        "metric_state": "GEOREFERENCED_METRIC",
        "scale": 2.0,
        "rotation": np.eye(3).tolist(),
        "translation": [10.0, 0.0, 0.0],
    }
    # SfM points: (0,0,5) -> local (10,0,10); (0.5,0,5) -> local (11,0,10)
    points_sfm = np.array([[0.0, 0.0, 5.0], [0.5, 0.0, 5.0], [-0.5, 0.0, 5.0]], dtype=np.float64)
    colors = np.full((3, 3), 128, dtype=np.uint8)
    # Mesh vertices in local frame so triangle centroid maps back to SfM (0, 0, 5)
    mesh = trimesh.Trimesh(
        vertices=np.array([[9.8, -0.2, 10.0], [10.2, -0.2, 10.0], [10.0, 0.2, 10.0]], dtype=np.float64),
        faces=np.array([[0, 1, 2]]),
        process=False,
    )
    sfm = {
        "poses": {
            0: np.hstack([np.eye(3), np.zeros((3, 1))]),
            1: np.hstack([np.eye(3), np.array([[0.05], [0.0], [0.0]])]),
        }
    }
    k = np.array([[500.0, 0.0, 50.0], [0.0, 500.0, 50.0], [0.0, 0.0, 1.0]], dtype=np.float64)

    img_dir = tmp_path / "originals"
    img_dir.mkdir()
    out_dir = tmp_path / "outputs"
    out_dir.mkdir()
    for idx in (0, 1):
        cv2.imwrite(str(img_dir / f"{idx:06d}.png"), np.zeros((100, 100, 3), dtype=np.uint8))

    def fake_infer(rgb):
        mask = np.full((100, 100), UAVidClass.BUILDING.value, dtype=np.uint8)
        mask[:, 60:] = UAVidClass.MOVING_CAR.value
        conf = np.full((100, 100), 0.9, dtype=np.float32)
        dyn = mask == UAVidClass.MOVING_CAR.value
        return mask, conf, dyn

    monkeypatch.setattr(backend.ai, "infer_image", fake_infer)

    f_labels, f_confs, f_views, p_labels, p_confs, meta = backend.classify(
        points_sfm, colors, geo, mesh, sfm, k, img_dir, out_dir
    )

    assert meta["processed_images"] == 2
    assert f_labels[0] == CLASS_TO_ID["BUILDING"]
    assert f_views[0] == 2
    assert np.isclose(f_confs[0], 0.9, atol=1e-5)
    # Point 0 at u=50 -> BUILDING; Point 1 at u=100 -> out of bounds in view 0 (u=100) and view 1 (u=105) -> UNKNOWN
    # Point 2 at u=0 -> BUILDING
    assert p_labels[0] == CLASS_TO_ID["BUILDING"]
    assert p_labels[2] == CLASS_TO_ID["BUILDING"]

    # Check report creation via top-level classify()
    report = classify(points_sfm, colors, geo, mesh, out_dir, sfm=sfm, k=k, directory=img_dir)
    assert report["semantic_status"] == "SEMANTICS_COMPLETE"
    assert report["semantic_backend"] == "MODEL_SEGMENTATION"
    assert (out_dir / "semantic_labels.npz").exists()
    assert (out_dir / "semantic_mesh.ply").exists()
    assert (out_dir / "semantic_report.json").exists()


def test_classify_falls_back_cleanly_without_sfm(tmp_path):
    points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=np.float32)
    colors = np.array([[50, 200, 50], [50, 200, 50], [50, 200, 50]], dtype=np.uint8)
    mesh = trimesh.Trimesh(vertices=points, faces=[[0, 1, 2]], process=False)
    geo = {"metric_state": "RELATIVE"}
    out_dir = tmp_path / "outputs"
    out_dir.mkdir()

    report = classify(points, colors, geo, mesh, out_dir)
    assert report["semantic_status"] == "SEMANTICS_DEGRADED"
    assert report["semantic_backend"] == "HEURISTIC_FALLBACK"


def test_preprocess_wires_dynamic_masking(tmp_path, monkeypatch):
    # Create tiny synthetic 4-frame video
    video_path = tmp_path / "video.mp4"
    writer = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
    for i in range(6):
        img = np.zeros((120, 160, 3), dtype=np.uint8)
        cv2.rectangle(img, (10 + i * 5, 10), (50 + i * 5, 50), (200, 200, 200), -1)
        cv2.circle(img, (120, 80), 15, (50, 180, 90), -1)
        writer.write(img)
    writer.release()

    # Force a deterministic dynamic mask on frame inference to verify masking integration end-to-end
    orig_infer = SemanticPipeline.infer_image

    def fake_infer(self, rgb):
        assert rgb.shape[:2] == (120, 160)
        h, w = rgb.shape[:2]
        cls = np.full((h, w), UAVidClass.ROAD.value, dtype=np.uint8)
        conf = np.ones((h, w), dtype=np.float32)
        dyn = np.zeros((h, w), dtype=bool)
        dyn[10:30, 10:30] = True
        return cls, conf, dyn

    monkeypatch.setattr(SemanticPipeline, "infer_image", fake_infer)

    frames_out = tmp_path / "work" / "frames"
    meta = {"video_fps": 10.0, "video_duration_sec": 0.6, "start_time_utc": "2026-01-01T00:00:00Z"}
    ready, result = preprocess.extract(
        video_path,
        frames_out,
        {"max_frames": 6, "blur_threshold": 0.0, "semantic_pipeline": True, "profile": "FAST_QUALITY"},
        [],
        meta,
        None,
        lambda p, m: None,
    )
    assert result is not None
    assert result["dynamic_masking"] is True
    assert result["masked_detections"] > 0
    masks = list((tmp_path / "work" / "masks").glob("*.png"))
    assert len(masks) > 0
    mask_img = cv2.imread(str(masks[0]), cv2.IMREAD_GRAYSCALE)
    assert np.all(mask_img[10:30, 10:30] == 0)
    assert np.all(mask_img[60:80, 60:80] == 255)

    # Also verify opting out disables dynamic masking
    monkeypatch.setattr(SemanticPipeline, "infer_image", orig_infer)
    frames_out2 = tmp_path / "work2" / "frames"
    _, result2 = preprocess.extract(
        video_path,
        frames_out2,
        {"max_frames": 6, "blur_threshold": 0.0, "dynamic_masking": False, "profile": "FAST_QUALITY"},
        [],
        meta,
        None,
        lambda p, m: None,
    )
    assert result2 is not None
    assert result2["dynamic_masking"] is False
    assert result2["masked_detections"] == 0


def test_geometric_refinement_separates_ground_road_veg_from_building():
    from app.pipeline.semantic import _refine_semantics_with_geometry

    # 12x12 grid of flat ground triangles at z=0 with gray road, brown soil, green grass bands,
    # plus a raised flat building roof at z=8.0m (6x6 patch = 36 samples) -> total 180 samples.
    gx, gy = np.meshgrid(np.linspace(-25.0, 25.0, 12), np.linspace(-25.0, 25.0, 12))
    coords_ground = np.column_stack([gx.ravel(), gy.ravel(), np.zeros(144)])
    rgb_ground = np.zeros((144, 3), dtype=np.float32)
    rgb_ground[:48] = [110.0, 112.0, 114.0]  # Neutral gray asphalt -> ROAD
    rgb_ground[48:96] = [145.0, 105.0, 70.0]  # Warm brown dirt -> GROUND
    rgb_ground[96:] = [60.0, 145.0, 55.0]  # Green lawn -> VEGETATION

    rx, ry = np.meshgrid(np.linspace(-6.0, 6.0, 6), np.linspace(-6.0, 6.0, 6))
    coords_roof = np.column_stack([rx.ravel(), ry.ravel(), np.full(36, 8.0)])
    rgb_roof = np.full((36, 3), [135.0, 138.0, 140.0], dtype=np.float32)

    coords = np.vstack([coords_ground, coords_roof])
    rgb = np.vstack([rgb_ground, rgb_roof])
    labels = np.full(len(coords), CLASS_TO_ID["BUILDING"], dtype=np.uint8)
    confs = np.full(len(coords), 0.75, dtype=np.float32)
    normals_up = np.ones(len(coords), dtype=np.float64)

    refined, refined_confs, changed = _refine_semantics_with_geometry(
        coords, rgb, labels, confs, np.eye(3), is_metric=True, normals_up=normals_up
    )

    assert changed == 144
    assert np.all(refined[:48] == CLASS_TO_ID["ROAD"])
    assert np.all(refined[48:96] == CLASS_TO_ID["GROUND"])
    assert np.all(refined[96:144] == CLASS_TO_ID["VEGETATION"])
    assert np.all(refined[144:] == CLASS_TO_ID["BUILDING"])
    assert np.all(refined_confs >= 0.65)


def test_preprocess_reports_exported_downscaled_resolution(tmp_path):
    """preprocess.extract() must return actual exported (width, height), not pre-resize source_size."""
    from app.pipeline import preprocess

    video_path = tmp_path / "src_4k_ratio.mp4"
    writer = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (640, 360))
    rng = np.random.default_rng(1)
    for _ in range(4):
        writer.write(rng.integers(0, 255, (360, 640, 3), dtype=np.uint8))
    writer.release()

    meta = {"video_fps": 10.0, "video_duration_sec": 0.4, "start_time_utc": "2026-01-01T00:00:00Z"}
    _, result = preprocess.extract(
        video_path,
        tmp_path / "work" / "frames",
        {"max_frames": 4, "max_width": 320, "blur_threshold": 0.0, "dynamic_masking": False, "profile": "FAST_QUALITY"},
        [],
        meta,
        None,
        lambda p, m: None,
    )
    assert result is not None
    assert result["source_resolution"] == [640, 360]
    assert result["width"] == 320
    assert result["height"] == 180
    sample_png = next((tmp_path / "work" / "frames").glob("*.png"))
    img = cv2.imread(str(sample_png))
    assert (img.shape[1], img.shape[0]) == (320, 180)
