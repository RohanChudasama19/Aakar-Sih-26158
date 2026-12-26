"""Unit tests for sky masking, +Z-up auto-leveling, and UV-welded floater cleanup."""

from pathlib import Path

import cv2
import numpy as np
import pytest
import trimesh
from PIL import Image
from scipy.spatial.transform import Rotation

from app.pipeline.mesh_cleanup import prune_floater_components
from app.pipeline.orientation import (
    compute_leveling_rotation,
    level_reconstruction,
    transform_colmap_txt,
)
from app.pipeline.sky_mask import (
    apply_sky_neutralization,
    detect_sky_mask,
    generate_sky_masks,
)


def _make_camera_pose(cam_pos: np.ndarray, look_at: np.ndarray, world_up: np.ndarray) -> np.ndarray:
    """Build a COLMAP world-to-camera 3x4 pose [R | t] (+Z forward, -Y up)."""
    fwd = look_at - cam_pos
    fwd = fwd / np.linalg.norm(fwd)
    right = np.cross(fwd, world_up)
    right = right / np.linalg.norm(right)
    down = np.cross(fwd, right)
    r_cam = np.vstack([right, down, fwd])
    t_cam = -r_cam @ cam_pos
    return np.c_[r_cam, t_cam]


def _make_tilted_orbit_poses(world_up: np.ndarray, count: int = 8) -> dict[int, np.ndarray]:
    up = world_up / np.linalg.norm(world_up)
    ref = np.array([1.0, 0.0, 0.0]) if abs(up[0]) < 0.8 else np.array([0.0, 0.0, 1.0])
    u_axis = np.cross(up, ref)
    u_axis /= np.linalg.norm(u_axis)
    v_axis = np.cross(up, u_axis)
    poses: dict[int, np.ndarray] = {}
    for i in range(count):
        ang = 2.0 * np.pi * i / count
        pos = 10.0 * (np.cos(ang) * u_axis + np.sin(ang) * v_axis) + 2.0 * up
        poses[i] = _make_camera_pose(pos, np.zeros(3), up)
    return poses


def test_detect_sky_mask_masks_top_overcast_and_preserves_centered_stone():
    img = np.zeros((240, 320, 3), dtype=np.uint8)
    # Dark green-brown ground
    img[90:, :] = (45, 75, 55)
    # Bright overcast sky connected to top edge
    img[:90, :] = (232, 230, 228)
    # Bright smooth stone block centered in lower half (not connected to top)
    img[140:205, 115:205] = (232, 230, 228)

    mask = detect_sky_mask(img)
    assert mask.shape == (240, 320)
    assert mask.dtype == np.uint8
    # Top sky region is masked (0)
    assert np.mean(mask[:70, :] == 0) > 0.95
    # Centered bright stone block stays unmasked (255)
    assert np.mean(mask[150:195, 125:195] == 255) == 1.0

    neutral = apply_sky_neutralization(img, mask, fill_bgr=(106, 102, 98))
    assert tuple(int(c) for c in neutral[20, 160]) == (106, 102, 98)
    assert tuple(int(c) for c in neutral[170, 160]) == (232, 230, 228)


def test_generate_sky_masks_skips_nadir_and_preserves_dynamic_mask(tmp_path: Path):
    frames_dir = tmp_path / "frames"
    masks_dir = tmp_path / "masks"
    frames_dir.mkdir()
    masks_dir.mkdir()

    sky_img = np.full((180, 240, 3), (45, 75, 55), dtype=np.uint8)
    sky_img[:70, :] = (235, 235, 235)
    cv2.imwrite(str(frames_dir / "oblique.jpg"), sky_img)
    cv2.imwrite(str(frames_dir / "nadir.jpg"), sky_img)

    # Pre-existing dynamic mask masking out bottom-right corner on oblique frame
    dyn = np.full((180, 240), 255, dtype=np.uint8)
    dyn[140:, 180:] = 0
    cv2.imwrite(str(masks_dir / "oblique.jpg.png"), dyn)

    stats = generate_sky_masks(
        frames_dir,
        masks_dir,
        frames_meta=[
            {"name": "oblique.jpg", "gimbal_pitch": -20.0},
            {"name": "nadir.jpg", "gimbal_pitch": -88.0},
        ],
    )
    assert stats["frames_processed"] == 2
    assert stats["nadir_frames_skipped"] == 1
    assert stats["frames_with_sky_masked"] == 1

    oblique_mask = cv2.imread(str(masks_dir / "oblique.jpg.png"), cv2.IMREAD_GRAYSCALE)
    nadir_mask = cv2.imread(str(masks_dir / "nadir.jpg.png"), cv2.IMREAD_GRAYSCALE)
    assert np.mean(oblique_mask[:55, :] == 0) > 0.95
    assert np.all(oblique_mask[140:, 180:] == 0)
    assert np.all(nadir_mask == 255)


def test_level_reconstruction_aligns_colmap_y_down_to_z_up_and_preserves_projection():
    # Simulate monocular COLMAP where world up is -Y.
    source_up = np.array([0.0, -1.0, 0.0])
    poses = _make_tilted_orbit_poses(source_up, count=8)
    rng = np.random.default_rng(42)
    points = rng.normal(loc=[5.0, -3.0, 2.0], scale=[2.0, 1.0, 2.0], size=(200, 3))

    orig_proj = {idx: (pose[:3, :3] @ points.T).T + pose[:3, 3] for idx, pose in poses.items()}
    recon = {"poses": poses, "points": points.copy()}
    geo = {"metric_state": "RELATIVE", "valid": False}

    stats = level_reconstruction(recon, geo)
    assert stats["applied"] is True
    assert stats["tilt_angle_deg"] == pytest.approx(90.0, abs=0.5)
    assert geo["leveled_z_up"] is True

    ups = np.array([p[:3, :3].T @ np.array([0.0, -1.0, 0.0]) for p in recon["poses"].values()])
    mean_up = np.mean(ups, axis=0)
    mean_up /= np.linalg.norm(mean_up)
    np.testing.assert_allclose(mean_up, np.array([0.0, 0.0, 1.0]), atol=1e-5)

    # 5th percentile Z should be anchored at 0
    assert np.percentile(recon["points"][:, 2], 5.0) == pytest.approx(0.0, abs=1e-6)
    # Camera-frame 3D projections must be invariant
    for idx, pose in recon["poses"].items():
        new_proj = (pose[:3, :3] @ recon["points"].T).T + pose[:3, 3]
        np.testing.assert_allclose(new_proj, orig_proj[idx], atol=1e-5)


def test_level_reconstruction_skips_metric_and_too_few_non_nadir():
    poses = _make_tilted_orbit_poses(np.array([0.0, -1.0, 0.0]), count=6)
    recon_metric = {"poses": poses, "points": np.zeros((10, 3))}
    geo_metric = {"metric_state": "GEOREFERENCED_METRIC", "valid": True}
    res_metric = level_reconstruction(recon_metric, geo_metric)
    assert res_metric["applied"] is False
    assert "leveled_z_up" not in geo_metric

    # Only 2 non-nadir views -> skip
    small_poses = {0: poses[0], 1: poses[1]}
    r_lvl, _, _, count = compute_leveling_rotation(small_poses)
    assert count == 2
    np.testing.assert_allclose(r_lvl, np.eye(3))
    res_small = level_reconstruction({"poses": small_poses, "points": np.zeros((5, 3))}, {"metric_state": "RELATIVE"})
    assert res_small["applied"] is False


def test_transform_colmap_txt_preserves_projection(tmp_path: Path):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()

    r_cam = Rotation.from_euler("xyz", [15.0, -25.0, 10.0], degrees=True).as_matrix()
    t_cam = np.array([1.2, -0.5, 4.3])
    qx, qy, qz, qw = Rotation.from_matrix(r_cam).as_quat()
    pt = np.array([2.5, 1.0, 6.0])

    (src / "cameras.txt").write_text("# Camera list\n1 PINHOLE 100 100 100 100 50 50\n", encoding="utf-8")
    (src / "images.txt").write_text(
        f"# Image list\n1 {qw:.10f} {qx:.10f} {qy:.10f} {qz:.10f} "
        f"{t_cam[0]:.10f} {t_cam[1]:.10f} {t_cam[2]:.10f} 1 frame.jpg\n\n",
        encoding="utf-8",
    )
    (src / "points3D.txt").write_text(
        f"# 3D points\n1 {pt[0]:.10f} {pt[1]:.10f} {pt[2]:.10f} 120 130 140 0.5 1 0\n",
        encoding="utf-8",
    )

    r_lvl = Rotation.from_euler("x", 90.0, degrees=True).as_matrix()
    t_lvl = np.array([-1.0, 2.0, 3.0])
    transform_colmap_txt(src, dst, r_lvl, t_lvl)

    raw_imgs = (dst / "images.txt").read_text(encoding="utf-8").splitlines()
    raw_pts = (dst / "points3D.txt").read_text(encoding="utf-8").splitlines()
    img_vals = [ln for ln in raw_imgs if ln and not ln.startswith("#")][0].split()
    pt_vals = [ln for ln in raw_pts if ln and not ln.startswith("#")][0].split()
    nqw, nqx, nqy, nqz = map(float, img_vals[1:5])
    nt = np.array(list(map(float, img_vals[5:8])))
    nr = Rotation.from_quat([nqx, nqy, nqz, nqw]).as_matrix()
    npt = np.array(list(map(float, pt_vals[1:4])))

    np.testing.assert_allclose(nr @ npt + nt, r_cam @ pt + t_cam, atol=1e-5)


def test_level_reconstruction_aborts_when_model_transform_fails(tmp_path: Path, monkeypatch):
    fake_model = tmp_path / "sparse_0"
    fake_model.mkdir()

    def _boom(*args, **kwargs):
        raise RuntimeError("colmap failed")

    monkeypatch.setattr("app.pipeline.orientation.transform_colmap_model", _boom)

    poses = _make_tilted_orbit_poses(np.array([0.0, -1.0, 0.0]), count=6)
    pts = np.ones((10, 3))
    pts_before = pts.copy()
    recon = {"poses": poses, "points": pts, "model_path": str(fake_model)}
    geo = {"metric_state": "RELATIVE"}

    res = level_reconstruction(recon, geo, work_dir=tmp_path)
    assert res["applied"] is False
    np.testing.assert_allclose(recon["points"], pts_before)
    assert "leveled_z_up" not in geo


def test_prune_floater_components_preserves_uvs_and_welds_seams():
    main = trimesh.creation.icosphere(subdivisions=4, radius=2.0)  # 5120 faces
    floater = trimesh.creation.icosphere(subdivisions=1, radius=0.1)  # 80 faces
    floater.apply_translation([10.0, 0.0, 0.0])

    # Split every face onto unique vertices to mimic UV-atlas chart seams.
    main_tris = main.vertices[main.faces]
    floater_tris = floater.vertices[floater.faces]
    all_tris = np.vstack([main_tris, floater_tris])
    verts = all_tris.reshape(-1, 3)
    faces = np.arange(len(verts), dtype=np.int64).reshape(-1, 3)
    uvs = np.column_stack(
        [
            np.linspace(0.0, 1.0, len(verts)),
            np.linspace(1.0, 0.0, len(verts)),
        ]
    )
    tex_img = Image.new("RGB", (8, 8), (120, 140, 160))
    mesh = trimesh.Trimesh(
        vertices=verts,
        faces=faces,
        visual=trimesh.visual.TextureVisuals(uv=uvs, image=tex_img),
        process=False,
    )
    mesh.metadata["colmap_mesh_sfm_path"] = "/tmp/sparse"

    cleaned, stats = prune_floater_components(mesh, min_fraction=0.015, min_faces=200, min_total_faces=5000)
    assert stats["applied"] is True
    assert stats["faces_before"] == len(main.faces) + len(floater.faces)
    assert stats["faces_after"] == len(main.faces)
    assert stats["components_before"] == 2
    assert stats["components_after"] == 1
    assert isinstance(cleaned.visual, trimesh.visual.TextureVisuals)
    assert cleaned.visual.uv is not None
    assert len(cleaned.visual.uv) == len(cleaned.vertices)
    assert cleaned.metadata["colmap_mesh_sfm_path"] == "/tmp/sparse"


def test_prune_floater_components_noop_below_threshold_and_keeps_largest():
    tiny = trimesh.creation.icosphere(subdivisions=1)
    same, stats = prune_floater_components(tiny, min_total_faces=5000)
    assert stats["applied"] is False
    assert same is tiny

    # Two small-ish components where even the largest is < min_faces -> largest MUST survive.
    a = trimesh.creation.icosphere(subdivisions=2)  # 320 faces
    b = trimesh.creation.icosphere(subdivisions=1)  # 80 faces
    b.apply_translation([5.0, 0.0, 0.0])
    combined = trimesh.util.concatenate([a, b])
    kept, stats2 = prune_floater_components(combined, min_fraction=0.95, min_faces=500, min_total_faces=100)
    assert stats2["applied"] is True
    assert len(kept.faces) == len(a.faces)
