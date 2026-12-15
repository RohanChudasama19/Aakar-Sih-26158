import cv2
import numpy as np
import onnxruntime as ort
import pytest

from app.pipeline.depth import infer


class _DummyInput:
    def __init__(self, name="input", shape=(1, 3, 64, 64)):
        self.name = name
        self.shape = list(shape)


class _DummySession:
    def __init__(self, depth_val: float):
        self.depth_val = depth_val

    def get_inputs(self):
        return [_DummyInput()]

    def run(self, _outputs, feed):
        x = next(iter(feed.values()))
        b, _, h, w = x.shape
        return [np.full((b, 1, h, w), self.depth_val, dtype=np.float32)]


def test_depth_infer_scale_aligns_without_mask(tmp_path, monkeypatch):
    monkeypatch.setattr(ort, "InferenceSession", lambda *a, **kw: _DummySession(depth_val=2.0))

    img_dir = tmp_path / "originals"
    img_dir.mkdir()
    out_dir = tmp_path / "outputs"
    out_dir.mkdir()

    cv2.imwrite(str(img_dir / "000000.png"), np.full((64, 64, 3), 120, dtype=np.uint8))

    rng = np.random.default_rng(0)
    xs = rng.uniform(-0.2, 0.2, 30)
    ys = rng.uniform(-0.2, 0.2, 30)
    pts = np.column_stack([xs * 10.0, ys * 10.0, np.full(30, 10.0)])
    sfm = {
        "poses": {0: np.hstack([np.eye(3), np.zeros((3, 1))])},
        "points": pts,
    }
    k = np.array([[100.0, 0.0, 32.0], [0.0, 100.0, 32.0], [0.0, 0.0, 1.0]], dtype=np.float64)

    res = infer(tmp_path / "depth.onnx", sfm, k, img_dir, out_dir, lambda p, m: None)
    assert res["frames_scale_aligned"] == 1
    assert res["inferred_points"] == 64
    assert res["fused_into_measured_mesh"] is False

    data = np.load(out_dir / "inferred_depth_regions.npz")
    assert len(data["points_sfm"]) == 64
    assert np.allclose(data["points_sfm"][:, 2], 10.0, atol=1e-4)


def test_depth_infer_rejects_nonpositive_depth(tmp_path, monkeypatch):
    monkeypatch.setattr(ort, "InferenceSession", lambda *a, **kw: _DummySession(depth_val=-1.0))

    img_dir = tmp_path / "originals"
    img_dir.mkdir()
    out_dir = tmp_path / "outputs"
    out_dir.mkdir()
    cv2.imwrite(str(img_dir / "000000.png"), np.full((64, 64, 3), 120, dtype=np.uint8))

    sfm = {"poses": {0: np.hstack([np.eye(3), np.zeros((3, 1))])}, "points": np.ones((25, 3))}
    k = np.array([[100.0, 0.0, 32.0], [0.0, 100.0, 32.0], [0.0, 0.0, 1.0]], dtype=np.float64)

    with pytest.raises(ValueError, match="positive Z-depth"):
        infer(tmp_path / "bad_depth.onnx", sfm, k, img_dir, out_dir, lambda p, m: None)
