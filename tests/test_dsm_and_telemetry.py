"""Unit tests for DSM_2.5D single-sheet meshing, point deduplication, and DJI SRT/CSV importers."""

from pathlib import Path

import numpy as np

from app.pipeline.dsm_surface import build_dsm_surface_mesh, deduplicate_overlapping_points
from app.pipeline.telemetry_import import normalize_gps_csv, parse_dji_srt, write_gps_csv
from app.schemas import telemetry


def test_deduplicate_overlapping_points_collapses_stacked_points():
    base = np.array([[0.0, 0.0, 0.0], [10.0, 10.0, 2.0]], dtype=np.float64)
    stacked = np.vstack([base, base + np.array([0.001, 0.001, 0.001])] * 5)
    cols = np.full((len(stacked), 3), 120, dtype=np.uint8)

    out_pts, out_cols, stats = deduplicate_overlapping_points(stacked, cols, voxel_size=0.05)
    assert stats["applied"] is True
    assert len(out_pts) == 2
    assert stats["points_removed"] == len(stacked) - 2
    assert out_cols.shape == (2, 3)


def test_build_dsm_surface_mesh_produces_zero_inverted_faces_and_preserves_building():
    rng = np.random.default_rng(123)
    # Dense flat ground over [0, 10] x [0, 10]
    gx, gy = np.meshgrid(np.linspace(0.0, 10.0, 60), np.linspace(0.0, 10.0, 60))
    ground = np.column_stack([gx.ravel(), gy.ravel(), rng.normal(0.0, 0.01, gx.size)])
    # Raised flat rectangular building roof in the middle
    bx, by = np.meshgrid(np.linspace(3.5, 6.5, 25), np.linspace(3.5, 6.5, 25))
    roof = np.column_stack([bx.ravel(), by.ravel(), rng.normal(2.0, 0.01, bx.size)])
    # Duplicate every point slightly offset to simulate photometric overlap
    pts = np.vstack([ground, ground + 0.02, roof, roof + 0.02])
    cols = np.full((len(pts), 3), [100, 160, 90], dtype=np.uint8)

    mesh, report = build_dsm_surface_mesh(pts, cols, grid_res=48, min_island_cells=10, min_points_per_cell=1)
    assert report["mesh_backend"] == "DSM_2.5D"
    assert report["down_normals_pct"] == 0.0
    assert report["up_normals_pct"] > 50.0
    assert len(mesh.faces) > 500
    # Confirm raised roof height is preserved (far above ground)
    assert float(np.percentile(mesh.vertices[:, 2], 95)) > 1.5


def test_parse_dji_srt_bracket_format_passes_schema(tmp_path: Path):
    srt = tmp_path / "flight.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\n"
        "[latitude: 18.5204] [longitude: 73.8567] [rel_alt: 30.0 abs_alt: 580.5]\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\n"
        "[latitude: 18.5206] [longitude: 73.8569] [rel_alt: 30.5 abs_alt: 581.0]\n\n"
        "3\n00:00:02,000 --> 00:00:03,000\n"
        "[latitude: 18.5208] [longitude: 73.8571] [rel_alt: 31.0 abs_alt: 581.5]\n",
        encoding="utf-8",
    )
    rows = parse_dji_srt(srt, fps=30.0)
    assert len(rows) == 3
    out_csv = write_gps_csv(rows, tmp_path / "gps.csv")
    parsed = telemetry(out_csv)
    assert len(parsed) == 3
    assert parsed[0]["altitude_m"] == 580.5


def test_parse_dji_srt_classic_gps_tuple_and_normalize_csv(tmp_path: Path):
    srt = tmp_path / "classic.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nGPS(73.8567, 18.5204, 42.0)\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\nGPS(73.8569, 18.5206, 43.0)\n\n"
        "3\n00:00:02,000 --> 00:00:03,000\nGPS(73.8571, 18.5208, 44.0)\n",
        encoding="utf-8",
    )
    rows = parse_dji_srt(srt, fps=25.0)
    assert rows[0]["latitude"] == 18.5204
    assert rows[0]["longitude"] == 73.8567

    raw_csv = tmp_path / "raw_gps.csv"
    raw_csv.write_text(
        "ts,lat,lng,alt_m,frame_idx\n"
        "2026-01-01T00:00:00Z,18.5204,73.8567,500.0,0\n"
        "2026-01-01T00:00:01Z,18.5206,73.8569,500.5,30\n"
        "2026-01-01T00:00:02Z,18.5208,73.8571,501.0,60\n",
        encoding="utf-8",
    )
    dst_csv = tmp_path / "normalized.csv"
    stats = normalize_gps_csv(raw_csv, dst_csv)
    assert stats["rows_written"] == 3
    parsed = telemetry(dst_csv)
    assert len(parsed) == 3
