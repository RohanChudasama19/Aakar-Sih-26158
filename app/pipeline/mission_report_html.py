"""XSS-safe printable HTML mission intelligence report generator (browser Print -> PDF)."""

from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Any


def _esc(val: Any, fallback: str = "N/A") -> str:
    if val is None or val == "":
        return fallback
    return html.escape(str(val), quote=True)


def _fmt_num(val: Any, decimals: int = 0) -> str:
    if val is None:
        return "N/A"
    try:
        num = float(val)
    except (TypeError, ValueError):
        return _esc(val)
    if decimals == 0:
        return f"{int(round(num)):,}"
    return f"{num:,.{decimals}f}"


def render_printable_report_html(
    job_id: str,
    job_data: dict[str, Any],
    manifest: dict[str, Any] | None = None,
    coverage: dict[str, Any] | None = None,
    annotations: list[dict[str, Any]] | None = None,
) -> str:
    """Render a clean, self-contained, printable HTML report for a mission."""
    report = job_data.get("report") or {}
    sfm = report.get("sfm") or {}
    dense = report.get("dense") or {}
    mesh = report.get("mesh") or {}
    alignment = report.get("alignment") or {}
    warnings = report.get("warnings") or []
    validation = (manifest or {}).get("validation_results") or {}

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    mission_name = _esc(job_data.get("name") or report.get("mission"), "Untitled Mission")
    metric_state = _esc(report.get("metric_state") or alignment.get("metric_state"), "RELATIVE")
    status = _esc(job_data.get("status") or report.get("status"), "UNKNOWN")

    cams_reg = sfm.get("registered_cameras")
    cams_in = sfm.get("input_frames")
    cams_str = f"{cams_reg}/{cams_in}" if cams_reg is not None and cams_in is not None else "N/A"
    dense_pts = dense.get("dense_points") or dense.get("fused_points") or dense.get("raw_points")
    mesh_faces = mesh.get("face_count") or mesh.get("faces")

    cov_html = "N/A"
    if coverage and coverage.get("supported_face_ratio") is not None:
        sup = float(coverage.get("supported_face_ratio") or 0.0) * 100.0
        wk = float(coverage.get("weak_face_ratio") or 0.0) * 100.0
        un = float(coverage.get("unobserved_face_ratio") or 0.0) * 100.0
        cov_html = f"Supported {sup:.1f}% &bull; Weak {wk:.1f}% &bull; Unobserved {un:.1f}%"

    warnings_html = "".join(f"<li>{_esc(w)}</li>" for w in warnings) if warnings else "<li>No warnings recorded.</li>"
    row_items = [f"<tr><td>{_esc(k)}</td><td>{_esc(v)}</td></tr>" for k, v in sorted(validation.items())]
    deliverables_rows = "".join(row_items)
    if not deliverables_rows:
        deliverables_rows = '<tr><td colspan="2">No manifest verification entries recorded.</td></tr>'

    ann_rows_list = [
        (
            f"<tr><td>{_esc(a.get('title'))}</td>"
            f"<td>{_esc(a.get('category'))}</td>"
            f"<td>{_esc(a.get('severity'))}</td>"
            f"<td>{_fmt_num(a.get('x'), 2)}, {_fmt_num(a.get('y'), 2)}, {_fmt_num(a.get('z'), 2)}</td></tr>"
        )
        for a in (annotations or [])
    ]
    annotations_section = ""
    if ann_rows_list:
        ann_html = "".join(ann_rows_list)
        annotations_section = (
            "<h2>Inspection Pins &amp; Field Notes</h2>"
            "<table>"
            "<tr><th>Note</th><th>Category</th><th>Severity</th><th>Coordinates (X, Y, Z)</th></tr>"
            f"{ann_html}"
            "</table>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>AAKAR Mission Report — {mission_name}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; margin: 32px auto; max-width: 860px; line-height: 1.5; }}
    .hdr {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #0f172a; padding-bottom: 12px; margin-bottom: 20px; }}
    h1 {{ margin: 0 0 4px 0; font-size: 22px; }}
    .meta {{ color: #475569; font-size: 13px; }}
    .badge {{ display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: #e0f2fe; color: #0369a1; margin-right: 6px; }}
    h2 {{ font-size: 15px; margin: 22px 0 8px 0; text-transform: uppercase; letter-spacing: 0.04em; color: #334155; border-bottom: 1px solid #cbd5e1; padding-bottom: 4px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; margin-bottom: 12px; }}
    th, td {{ text-align: left; padding: 7px 10px; border-bottom: 1px solid #e2e8f0; }}
    th {{ background: #f8fafc; color: #334155; font-weight: 600; width: 38%; }}
    ul {{ margin: 6px 0 0 0; padding-left: 20px; font-size: 13px; }}
    .actions {{ margin-bottom: 16px; }}
    .print-btn {{ padding: 8px 16px; background: #0f172a; color: #fff; border: none; border-radius: 6px; cursor: pointer; font-weight: 600; }}
    .ftr {{ margin-top: 28px; padding-top: 10px; border-top: 1px solid #cbd5e1; font-size: 12px; color: #64748b; display: flex; justify-content: space-between; }}
    @media print {{ .actions {{ display: none; }} body {{ margin: 12px; }} }}
  </style>
</head>
<body>
  <div class="actions">
    <button class="print-btn" onclick="window.print()">Print / Save as PDF</button>
  </div>
  <div class="hdr">
    <div>
      <h1>AAKAR — Mission Intelligence Report</h1>
      <div class="meta"><strong>{mission_name}</strong> &bull; ID: <code>{_esc(job_id)}</code></div>
    </div>
    <div style="text-align:right">
      <span class="badge">{metric_state}</span>
      <span class="badge">{status}</span>
      <div class="meta" style="margin-top:4px">Generated: {_esc(generated_at)}</div>
    </div>
  </div>

  <h2>Reconstruction Metrics</h2>
  <table>
    <tr><th>Registered Cameras</th><td>{_esc(cams_str)}</td></tr>
    <tr><th>Sparse SfM Points</th><td>{_fmt_num(sfm.get("sparse_point_count"))}</td></tr>
    <tr><th>Median Reprojection Error</th><td>{_fmt_num(sfm.get("median_reprojection_error_px"), 3)} px</td></tr>
    <tr><th>Dense Point Cloud</th><td>{_fmt_num(dense_pts)} points ({_esc(dense.get("backend"), "N/A")})</td></tr>
    <tr><th>Mesh Faces</th><td>{_fmt_num(mesh_faces)} ({_esc(mesh.get("method"), "N/A")})</td></tr>
    <tr><th>Texture Atlas Resolution</th><td>{_esc(mesh.get("atlas_resolution"), "N/A")}</td></tr>
    <tr><th>Surface Quality Status</th><td>{_esc(mesh.get("surface_quality"), "N/A")}</td></tr>
    <tr><th>Surface Support Coverage</th><td>{cov_html}</td></tr>
    <tr><th>+Z Auto-Leveling Applied</th><td>{"Yes" if alignment.get("leveled_z_up") or sfm.get("leveled_z_up") else "No"}</td></tr>
    <tr><th>Processing Time</th><td>{_fmt_num(report.get("processing_time_sec"), 1)} s</td></tr>
    <tr><th>GPS / GCP Fit Residual (not validation truth)</th><td>{_fmt_num(alignment.get("rmse_m"), 3)} m</td></tr>
  </table>

  <h2>Verified Deliverables (Manifest)</h2>
  <table>
    <tr><th>Deliverable</th><th>Verification Status</th></tr>
    {deliverables_rows}
  </table>

  {annotations_section}

  <h2>Scientific Limitations &amp; Honest Disclosures</h2>
  <ul>{warnings_html}</ul>

  <div class="ftr">
    <span>SIH 2026 Team Aakar &bull; Problem Statement SIH26158</span>
    <span>Evidence-aware reconstruction (measured geometry separated from estimates)</span>
  </div>
</body>
</html>
"""
