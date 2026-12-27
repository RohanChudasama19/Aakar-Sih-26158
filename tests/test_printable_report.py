"""Unit tests for XSS-safe printable mission intelligence HTML report."""

from pathlib import Path

from fastapi.testclient import TestClient

import app.main as main_mod
from app.pipeline.mission_report_html import render_printable_report_html


def test_render_printable_report_html_escapes_xss_and_renders_metrics():
    job_data = {
        "name": '<script>alert("xss")</script> Test',
        "status": "completed_with_limitations",
        "report": {
            "metric_state": "RELATIVE",
            "processing_time_sec": 123.4,
            "sfm": {
                "registered_cameras": 138,
                "input_frames": 138,
                "sparse_point_count": 43271,
                "median_reprojection_error_px": 0.444,
            },
            "dense": {"backend": "COLMAP_PATCHMATCH", "dense_points": 5377123},
            "mesh": {
                "method": "DSM_2.5D",
                "face_count": 888038,
                "atlas_resolution": "8192x3902",
                "surface_quality": "CONNECTED_SURFACE_ESTIMATE",
            },
            "alignment": {"leveled_z_up": True, "rmse_m": None},
            "warnings": ["<b>Test warning</b>"],
        },
    }
    html_out = render_printable_report_html(
        "test-id",
        job_data,
        manifest={"validation_results": {"GLB": "VERIFIED"}},
        coverage={"supported_face_ratio": 0.911, "weak_face_ratio": 0.087, "unobserved_face_ratio": 0.002},
    )
    assert "<script>" not in html_out
    assert "&lt;script&gt;" in html_out
    assert "&lt;b&gt;Test warning&lt;/b&gt;" in html_out
    assert "138/138" in html_out
    assert "5,377,123" in html_out
    assert "888,038" in html_out
    assert "Supported 91.1%" in html_out
    assert "SIH 2026 Team Aakar" in html_out


def test_printable_report_endpoint_returns_html(tmp_path: Path, monkeypatch):
    jid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    monkeypatch.setattr(main_mod, "DATA", tmp_path)
    monkeypatch.setattr(
        main_mod,
        "get_job",
        lambda job_id, include_reps=True: {"id": job_id, "name": "Demo Mission", "status": "completed", "report": {}},
    )
    client = TestClient(main_mod.app)
    resp = client.get(f"/api/jobs/{jid}/report/printable")
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")
    assert "Demo Mission" in resp.text
