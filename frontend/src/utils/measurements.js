/**
 * measurements.js — Pure 3D measurement helpers for Z-up viewer coordinates.
 *
 * Viewer world coordinates use camera.up = (0, 0, 1):
 *   X/Y = horizontal plane (local ENU East/North when georeferenced)
 *   Z   = vertical elevation
 */

const RAD_TO_DEG = 180 / Math.PI;

function clamp(v, min, max) {
  return Math.max(min, Math.min(max, v));
}

function toVec(p) {
  return { x: Number(p.x) || 0, y: Number(p.y) || 0, z: Number(p.z) || 0 };
}

export function computeSegment(aRaw, bRaw) {
  const a = toVec(aRaw);
  const b = toVec(bRaw);
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const dz = b.z - a.z;
  const distance3d = Math.hypot(dx, dy, dz);
  const horizontal = Math.hypot(dx, dy);
  const absVertical = Math.abs(dz);
  const slopeDeg = distance3d > 1e-9 ? Math.atan2(absVertical, horizontal) * RAD_TO_DEG : 0;
  const signedSlopeDeg = distance3d > 1e-9 ? Math.atan2(dz, horizontal) * RAD_TO_DEG : 0;
  const gradePct = horizontal > 1e-6 ? (absVertical / horizontal) * 100 : null;
  const azimuthDeg = horizontal > 1e-6 ? ((Math.atan2(dx, dy) * RAD_TO_DEG) + 360) % 360 : null;

  return {
    dx,
    dy,
    dz,
    distance3d,
    horizontal,
    vertical: dz,
    absVertical,
    slopeDeg,
    signedSlopeDeg,
    gradePct,
    azimuthDeg,
  };
}

export function computeIncludedAngleDeg(aRaw, vertexRaw, cRaw) {
  const a = toVec(aRaw);
  const v = toVec(vertexRaw);
  const c = toVec(cRaw);
  const ux = a.x - v.x;
  const uy = a.y - v.y;
  const uz = a.z - v.z;
  const wx = c.x - v.x;
  const wy = c.y - v.y;
  const wz = c.z - v.z;
  const lu = Math.hypot(ux, uy, uz);
  const lw = Math.hypot(wx, wy, wz);
  if (lu < 1e-9 || lw < 1e-9) return null;
  const dot = (ux * wx + uy * wy + uz * wz) / (lu * lw);
  return Math.acos(clamp(dot, -1, 1)) * RAD_TO_DEG;
}

export function computePolygonArea3d(points) {
  if (!points || points.length < 3) return 0;
  const p0 = toVec(points[0]);
  let sx = 0;
  let sy = 0;
  let sz = 0;
  for (let i = 1; i < points.length - 1; i++) {
    const p1 = toVec(points[i]);
    const p2 = toVec(points[i + 1]);
    const ax = p1.x - p0.x;
    const ay = p1.y - p0.y;
    const az = p1.z - p0.z;
    const bx = p2.x - p0.x;
    const by = p2.y - p0.y;
    const bz = p2.z - p0.z;
    sx += ay * bz - az * by;
    sy += az * bx - ax * bz;
    sz += ax * by - ay * bx;
  }
  return 0.5 * Math.hypot(sx, sy, sz);
}

export function computeMeasurement(rawPoints, mode, isMetric = true) {
  const unit = isMetric ? 'm' : 'units';
  const areaUnit = isMetric ? 'm²' : 'units²';
  const points = Array.isArray(rawPoints) ? rawPoints.map(toVec) : [];

  if (mode === 'surface_area') {
    let area = 0;
    for (const tri of rawPoints || []) {
      if (Array.isArray(tri) && tri.length === 3) {
        area += computePolygonArea3d(tri);
      }
    }
    return {
      mode,
      unit,
      areaUnit,
      count: (rawPoints || []).length,
      points: [],
      segments: [],
      lastSegment: null,
      totalDistance3d: 0,
      totalHorizontal: 0,
      perimeter: 0,
      area,
      vertexAngleDeg: null,
    };
  }

  const segments = [];
  let totalDistance3d = 0;
  let totalHorizontal = 0;
  for (let i = 1; i < points.length; i++) {
    const seg = computeSegment(points[i - 1], points[i]);
    segments.push(seg);
    totalDistance3d += seg.distance3d;
    totalHorizontal += seg.horizontal;
  }

  const lastSegment = segments.length > 0 ? segments[segments.length - 1] : null;
  let vertexAngleDeg = null;
  if (points.length >= 3) {
    const n = points.length;
    vertexAngleDeg = computeIncludedAngleDeg(points[n - 3], points[n - 2], points[n - 1]);
  }

  let perimeter = totalDistance3d;
  let area = 0;
  if (mode === 'area' && points.length >= 3) {
    perimeter += computeSegment(points[points.length - 1], points[0]).distance3d;
    area = computePolygonArea3d(points);
  }

  return {
    mode,
    unit,
    areaUnit,
    count: points.length,
    points,
    segments,
    lastSegment,
    totalDistance3d,
    totalHorizontal,
    perimeter,
    area,
    vertexAngleDeg,
  };
}

export function formatMeasureSummary(result) {
  if (!result) return '';
  const { mode, unit, areaUnit, count, lastSegment, totalDistance3d, area, vertexAngleDeg, points } = result;
  if (mode === 'surface_area') {
    return count > 0
      ? `Selected ${count} faces · Surface Area: ${area.toFixed(2)} ${areaUnit}`
      : 'Click and drag across mesh triangles to measure surface area';
  }
  if (count === 0) {
    if (mode === 'angle') return 'Click 2 points for slope/bearing angle, or 3 points for included corner angle';
    if (mode === 'area') return 'Select 3+ polygon corners on one plane';
    if (mode === 'xyz') return 'Click points to inspect X/Y/Z coordinates, distance & slope angle';
    return 'Click 2 points to measure distance & angle';
  }
  if (count === 1) {
    const p = points[0];
    if (mode === 'xyz') {
      return `P1 (${p.x.toFixed(2)}, ${p.y.toFixed(2)}, ${p.z.toFixed(2)}) ${unit} · click P2`;
    }
    return `P1 set (${p.x.toFixed(2)}, ${p.y.toFixed(2)}, ${p.z.toFixed(2)}) · click P2`;
  }
  if (mode === 'area' && count >= 3) {
    return `Area: ${area.toFixed(2)} ${areaUnit} · Perimeter: ${result.perimeter.toFixed(2)} ${unit}`;
  }
  if (mode === 'angle' && vertexAngleDeg !== null) {
    return `Included Angle (P${count - 1}): ${vertexAngleDeg.toFixed(1)}° · Last Segment: ${lastSegment.distance3d.toFixed(2)} ${unit}`;
  }
  if (mode === 'horizontal' && lastSegment) {
    return `Horizontal: ${lastSegment.horizontal.toFixed(2)} ${unit} · Azimuth: ${lastSegment.azimuthDeg !== null ? lastSegment.azimuthDeg.toFixed(1) + '°' : '—'} · 3D: ${lastSegment.distance3d.toFixed(2)} ${unit}`;
  }
  if (mode === 'vertical' && lastSegment) {
    const sign = lastSegment.vertical >= 0 ? '+' : '';
    return `Vertical ΔZ: ${sign}${lastSegment.vertical.toFixed(2)} ${unit} · Slope: ${lastSegment.signedSlopeDeg.toFixed(1)}° · 3D: ${lastSegment.distance3d.toFixed(2)} ${unit}`;
  }
  if (lastSegment) {
    const parts = [
      `3D: ${lastSegment.distance3d.toFixed(2)} ${unit}`,
      `H: ${lastSegment.horizontal.toFixed(2)} ${unit}`,
      `ΔZ: ${lastSegment.vertical >= 0 ? '+' : ''}${lastSegment.vertical.toFixed(2)} ${unit}`,
      `Slope: ${lastSegment.slopeDeg.toFixed(1)}°`,
    ];
    if (vertexAngleDeg !== null) parts.push(`Angle: ${vertexAngleDeg.toFixed(1)}°`);
    else if (count > 2) parts.push(`Path: ${totalDistance3d.toFixed(2)} ${unit}`);
    return parts.join(' · ');
  }
  return '';
}

export function formatSegmentBadge(seg, mode, unit) {
  if (!seg) return '';
  if (mode === 'horizontal') {
    return `${seg.horizontal.toFixed(2)} ${unit} H`;
  }
  if (mode === 'vertical') {
    return `ΔZ ${seg.vertical >= 0 ? '+' : ''}${seg.vertical.toFixed(2)} ${unit} (${seg.signedSlopeDeg.toFixed(1)}°)`;
  }
  return `${seg.distance3d.toFixed(2)} ${unit} · ${seg.slopeDeg.toFixed(1)}°`;
}
