from pathlib import Path

from fastapi.testclient import TestClient

import app.main as main_mod


def test_annotations_crud_and_printable_report_xss(tmp_path: Path, monkeypatch):
    jid = "12345678-1234-1234-1234-1234567890ab"
    monkeypatch.setattr(main_mod, "DATA", tmp_path)
    monkeypatch.setattr(
        main_mod,
        "get_job",
        lambda job_id, include_reps=True: {
            "id": job_id,
            "name": "Test Mission",
            "status": "completed",
            "report": {"metric_state": "RELATIVE"},
        },
    )
    client = TestClient(main_mod.app)

    assert client.get(f"/api/jobs/{jid}/annotations").json() == []

    bad = client.post(f"/api/jobs/{jid}/annotations", json={"title": "", "x": 1, "y": 2, "z": 3})
    assert bad.status_code == 400

    bad_cat = client.post(
        f"/api/jobs/{jid}/annotations",
        json={"title": "A", "category": "Invalid", "x": 0, "y": 0, "z": 0},
    )
    assert bad_cat.status_code == 400

    created = client.post(
        f"/api/jobs/{jid}/annotations",
        json={
            "title": "<script>alert(1)</script> North Crack",
            "category": "Damage",
            "severity": "High",
            "x": 1.25,
            "y": -2.5,
            "z": 4.0,
        },
    )
    assert created.status_code == 200
    pin = created.json()
    assert pin["category"] == "Damage"
    assert pin["severity"] == "High"

    listed = client.get(f"/api/jobs/{jid}/annotations").json()
    assert len(listed) == 1
    assert listed[0]["id"] == pin["id"]

    html = client.get(f"/api/jobs/{jid}/report/printable")
    assert html.status_code == 200
    assert "Inspection Pins &amp; Field Notes" in html.text
    assert "<script>alert(1)</script>" not in html.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html.text

    deleted = client.delete(f"/api/jobs/{jid}/annotations/{pin['id']}")
    assert deleted.status_code == 200
    assert client.get(f"/api/jobs/{jid}/annotations").json() == []


def test_depth_preview_status_reports_honestly(tmp_path: Path, monkeypatch):
    jid = "12345678-1234-1234-1234-1234567890ac"
    monkeypatch.setattr(main_mod, "DATA", tmp_path)
    monkeypatch.setattr(
        main_mod,
        "get_job",
        lambda job_id, include_reps=True: {"id": job_id, "status": "completed"},
    )
    client = TestClient(main_mod.app)

    empty = client.get(f"/api/jobs/{jid}/depth-preview/status").json()
    assert empty["available"] is False
    assert empty["evidence"] == "INFERRED_NOT_MEASURED"

    out_dir = tmp_path / jid / "work" / "outputs"
    out_dir.mkdir(parents=True)
    (out_dir / "inferred_depth_preview.ply").write_bytes(b"ply-stub")

    found = client.get(f"/api/jobs/{jid}/depth-preview/status").json()
    assert found["available"] is True
    assert found["file_url"].endswith("/files/inferred_depth_preview.ply")
