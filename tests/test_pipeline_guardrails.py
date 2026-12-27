"""Unit tests for permanent anti-overlap, seam-bleed, and depth-map integrity guardrails."""

from pathlib import Path

import numpy as np
import trimesh

from app.pipeline.dense_backend import _is_valid_bin_map
from app.pipeline.dsm_surface import measure_mesh_overlap_and_normals
from app.pipeline.texture import polish_texture_atlas


def test_is_valid_bin_map_rejects_empty_and_truncated(tmp_path: Path):
    missing = tmp_path / "missing.bin"
    assert _is_valid_bin_map(missing) is False

    tiny = tmp_path / "tiny.bin"
    tiny.write_bytes(b"\x00" * 1024)
    assert _is_valid_bin_map(tiny) is False

    valid = tmp_path / "valid.bin"
    valid.write_bytes(b"\x01" * 120_000)
    assert _is_valid_bin_map(valid) is True


def test_polish_texture_atlas_prevents_grass_bleed_and_caps_size():
    # Bright green lawn chart in top-left corner, huge empty black space elsewhere
    atlas = np.zeros((200, 300, 3), dtype=np.uint8)
    atlas[0:40, 0:40] = (40, 180, 40)

    polished, stats = polish_texture_atlas(
        atlas,
        max_seam_pad_px=6,
        neutral_rgb=(132, 132, 136),
        sharpen_amount=0.0,
        max_dim=150,
    )
    assert polished.shape == (100, 150, 3)
    assert stats["final_resolution"] == "150x100"
    # Far corner (originally black, >6px away from green chart) MUST be neutral gray, NOT stretched green!
    far_px = tuple(int(c) for c in polished[80, 120])
    assert far_px == (132, 132, 136)
    # Near border (within 6px of chart) gets padded with green (scaled to 150x100 -> x=21, y=10)
    assert polished[10, 21, 1] > 140


def test_measure_mesh_overlap_and_normals_distinguishes_clean_vs_double_sheet():
    # Single flat upward sheet
    verts_a = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=np.float64)
    faces_a = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int64)
    clean_sheet = trimesh.Trimesh(vertices=verts_a, faces=faces_a, process=False)
    m_clean = measure_mesh_overlap_and_normals(clean_sheet)
    assert m_clean["overlap_pct"] == 0.0
    assert m_clean["down_normals_pct"] == 0.0
    assert m_clean["up_normals_pct"] == 100.0

    # Double-layered sheet (upper + inverted lower) with many triangles per cell
    gx, gy = np.meshgrid(np.linspace(0.0, 1.0, 10), np.linspace(0.0, 1.0, 10))
    pts_top = np.column_stack([gx.ravel(), gy.ravel(), np.ones(gx.size)])
    pts_bot = np.column_stack([gx.ravel(), gy.ravel(), np.zeros(gx.size)])
    faces_grid = []
    for r in range(9):
        for c in range(9):
            i0 = r * 10 + c
            faces_grid.append([i0, i0 + 1, i0 + 11])
            faces_grid.append([i0, i0 + 11, i0 + 10])
    f_top = np.asarray(faces_grid, dtype=np.int64)
    f_bot = f_top[:, [0, 2, 1]] + len(pts_top)  # inverted winding!
    all_verts = np.vstack([pts_top, pts_bot])
    all_faces = np.vstack([f_top, f_bot])
    double_mesh = trimesh.Trimesh(vertices=all_verts, faces=all_faces, process=False)
    m_double = measure_mesh_overlap_and_normals(double_mesh, cell_fraction=0.2, z_spread_ratio=0.1)
    assert m_double["overlap_pct"] > 50.0
    assert m_double["down_normals_pct"] == 50.0
