"""Flexible telemetry importers for DJI .srt subtitles and aliased GPS CSV files."""

from __future__ import annotations

import csv
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_LAT_RE = re.compile(r"\[latitude\s*:\s*([-+]?\d+(?:\.\d+)?)\]", re.IGNORECASE)
_LON_RE = re.compile(r"\[longitude\s*:\s*([-+]?\d+(?:\.\d+)?)\]", re.IGNORECASE)
_REL_ALT_RE = re.compile(r"\[rel_alt\s*:\s*([-+]?\d+(?:\.\d+)?)", re.IGNORECASE)
_ABS_ALT_RE = re.compile(r"abs_alt\s*:\s*([-+]?\d+(?:\.\d+)?)", re.IGNORECASE)
_GPS_TUPLE_RE = re.compile(
    r"GPS\s*\(\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*\)",
    re.IGNORECASE,
)
_TIME_RE = re.compile(r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->")

_ALIAS_MAP: dict[str, str] = {
    "lat": "latitude",
    "latitude": "latitude",
    "lat_deg": "latitude",
    "lon": "longitude",
    "lng": "longitude",
    "long": "longitude",
    "longitude": "longitude",
    "lon_deg": "longitude",
    "alt": "altitude_m",
    "alt_m": "altitude_m",
    "altitude": "altitude_m",
    "altitude_m": "altitude_m",
    "elevation": "altitude_m",
    "ele": "altitude_m",
    "rel_alt": "altitude_m",
    "ts": "timestamp_utc",
    "time": "timestamp_utc",
    "timestamp": "timestamp_utc",
    "timestamp_utc": "timestamp_utc",
    "time_utc": "timestamp_utc",
    "datetime": "timestamp_utc",
    "frame": "frame",
    "frame_idx": "frame",
    "frame_index": "frame",
    "image_idx": "frame",
}


def _parse_srt_timestamp_sec(block: str) -> float | None:
    m = _TIME_RE.search(block)
    if not m:
        return None
    hh, mm, ss, ms = map(int, m.groups())
    return hh * 3600.0 + mm * 60.0 + ss + ms / 1000.0


def parse_dji_srt(
    srt_path: Path,
    *,
    fps: float = 30.0,
    base_time_utc: str = "2026-01-01T00:00:00Z",
) -> list[dict[str, Any]]:
    """Parse DJI `.srt` telemetry subtitles (bracket or `GPS(lon,lat,alt)` format)."""
    text = Path(srt_path).read_text(encoding="utf-8", errors="replace")
    base_dt = datetime.fromisoformat(base_time_utc.replace("Z", "+00:00"))
    if base_dt.tzinfo is None:
        base_dt = base_dt.replace(tzinfo=timezone.utc)

    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    rows: list[dict[str, Any]] = []
    last_time = -1.0
    last_frame = -1

    for idx, block in enumerate(blocks):
        lat = lon = alt = None
        m_lat = _LAT_RE.search(block)
        m_lon = _LON_RE.search(block)
        if m_lat and m_lon:
            lat = float(m_lat.group(1))
            lon = float(m_lon.group(1))
            m_abs = _ABS_ALT_RE.search(block)
            m_rel = _REL_ALT_RE.search(block)
            alt = float(m_abs.group(1)) if m_abs else (float(m_rel.group(1)) if m_rel else 0.0)
        else:
            m_gps = _GPS_TUPLE_RE.search(block)
            if m_gps:
                # DJI classic GPS(lon, lat, alt) ordering
                lon = float(m_gps.group(1))
                lat = float(m_gps.group(2))
                alt = float(m_gps.group(3))

        if lat is None or lon is None or alt is None:
            continue
        if abs(lat) > 90.0 or abs(lon) > 180.0:
            continue

        t_sec = _parse_srt_timestamp_sec(block)
        if t_sec is None:
            t_sec = float(idx)
        if t_sec <= last_time:
            continue
        frame_num = max(last_frame + 1, int(round(t_sec * fps)))
        last_time = t_sec
        last_frame = frame_num

        ts_iso = (base_dt + timedelta(seconds=t_sec)).isoformat().replace("+00:00", "Z")
        rows.append(
            {
                "timestamp_utc": ts_iso,
                "latitude": round(lat, 8),
                "longitude": round(lon, 8),
                "altitude_m": round(alt, 3),
                "frame": frame_num,
            }
        )

    if len(rows) < 3:
        raise ValueError(f"Found only {len(rows)} valid GPS samples in SRT (need >= 3).")
    return rows


def write_gps_csv(rows: list[dict[str, Any]], dst_path: Path) -> Path:
    """Write canonical AAKAR `gps.csv` rows."""
    dst = Path(dst_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["timestamp_utc", "latitude", "longitude", "altitude_m", "frame"]
    with dst.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row[k] for k in fieldnames})
    return dst


def normalize_gps_csv(
    src_path: Path,
    dst_path: Path,
    *,
    fps: float = 30.0,
    base_time_utc: str = "2026-01-01T00:00:00Z",
) -> dict[str, Any]:
    """Normalize an aliased GPS CSV file into AAKAR's canonical `gps.csv` schema."""
    src = Path(src_path)
    base_dt = datetime.fromisoformat(base_time_utc.replace("Z", "+00:00"))
    if base_dt.tzinfo is None:
        base_dt = base_dt.replace(tzinfo=timezone.utc)

    with src.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError("Input CSV has no header row.")
        col_map: dict[str, str] = {}
        for col in reader.fieldnames:
            canonical = _ALIAS_MAP.get(col.strip().lower())
            if canonical and canonical not in col_map.values():
                col_map[col] = canonical

        needed = {"latitude", "longitude", "altitude_m"}
        if not needed.issubset(set(col_map.values())):
            raise ValueError(f"CSV missing required coordinate columns; mapped={sorted(set(col_map.values()))}")

        inv = {v: k for k, v in col_map.items()}
        rows: list[dict[str, Any]] = []
        last_frame = -1
        for i, raw in enumerate(reader):
            lat = float(raw[inv["latitude"]])
            lon = float(raw[inv["longitude"]])
            alt = float(raw[inv["altitude_m"]])
            if "timestamp_utc" in inv and str(raw[inv["timestamp_utc"]]).strip():
                ts_raw = str(raw[inv["timestamp_utc"]]).strip().replace("Z", "+00:00")
                try:
                    dt = datetime.fromisoformat(ts_raw)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    ts_iso = dt.isoformat().replace("+00:00", "Z")
                except ValueError:
                    dt = datetime.fromtimestamp(float(ts_raw), tz=timezone.utc)
                    ts_iso = dt.isoformat().replace("+00:00", "Z")
            else:
                ts_iso = (base_dt + timedelta(seconds=float(i) / max(1.0, fps))).isoformat().replace("+00:00", "Z")

            if "frame" in inv and str(raw[inv["frame"]]).strip():
                frame_num = int(round(float(raw[inv["frame"]])))
            else:
                frame_num = i
            if frame_num <= last_frame:
                frame_num = last_frame + 1
            last_frame = frame_num

            rows.append(
                {
                    "timestamp_utc": ts_iso,
                    "latitude": round(lat, 8),
                    "longitude": round(lon, 8),
                    "altitude_m": round(alt, 3),
                    "frame": frame_num,
                }
            )

    if len(rows) < 3:
        raise ValueError(f"CSV contains only {len(rows)} rows (need >= 3).")
    write_gps_csv(rows, dst_path)
    return {"rows_written": len(rows), "mapped_columns": col_map, "output": str(dst_path)}
