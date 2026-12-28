/**
 * flightPath.js — Pure helpers for single-pass drone trajectory interpolation,
 * heading/pitch kinematics, elevation profile sparkline, and mission stats.
 */

export function sanitizeCameraCenters(rawCenters) {
  if (!Array.isArray(rawCenters)) return [];
  const valid = [];
  for (const c of rawCenters) {
    if (!Array.isArray(c) || c.length < 3) continue;
    const x = Number(c[0]);
    const y = Number(c[1]);
    const z = Number(c[2]);
    if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z)) {
      valid.push([x, y, z]);
    }
  }
  return valid;
}

export function buildArcLengthTable(centers) {
  const pts = sanitizeCameraCenters(centers);
  if (pts.length === 0) return { points: [], lengths: [], totalLength: 0 };
  const lengths = [0];
  let total = 0;
  for (let i = 1; i < pts.length; i++) {
    const dx = pts[i][0] - pts[i - 1][0];
    const dy = pts[i][1] - pts[i - 1][1];
    const dz = pts[i][2] - pts[i - 1][2];
    total += Math.hypot(dx, dy, dz);
    lengths.push(total);
  }
  return { points: pts, lengths, totalLength: total };
}

export function headingToCardinal(deg) {
  if (!Number.isFinite(deg)) return '—';
  const dirs = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
  const norm = ((deg % 360) + 360) % 360;
  return dirs[Math.round(norm / 45) % 8];
}

function _computeTangent(points, lo, hi) {
  const n = points.length;
  const a = points[Math.max(0, lo)];
  const b = points[Math.min(n - 1, hi)];
  let dx = b[0] - a[0];
  let dy = b[1] - a[1];
  let dz = b[2] - a[2];
  let mag = Math.hypot(dx, dy, dz);
  if (mag <= 1e-9 && n >= 2) {
    // Fallback to a neighbor segment when consecutive cameras share a position
    for (let s = 1; s < n; s++) {
      if (lo + s < n) {
        dx = points[lo + s][0] - points[lo][0];
        dy = points[lo + s][1] - points[lo][1];
        dz = points[lo + s][2] - points[lo][2];
        mag = Math.hypot(dx, dy, dz);
        if (mag > 1e-9) break;
      }
      if (lo - s >= 0) {
        dx = points[lo][0] - points[lo - s][0];
        dy = points[lo][1] - points[lo - s][1];
        dz = points[lo][2] - points[lo - s][2];
        mag = Math.hypot(dx, dy, dz);
        if (mag > 1e-9) break;
      }
    }
  }
  if (mag <= 1e-9) return [0, 1, 0];
  return [dx / mag, dy / mag, dz / mag];
}

export function interpolateAlongPath(table, t01) {
  const { points, lengths, totalLength } = table || { points: [], lengths: [], totalLength: 0 };
  if (points.length === 0) return null;
  if (points.length === 1 || totalLength <= 1e-9) {
    return {
      position: [...points[0]],
      index: 0,
      cameraIndex: 1,
      progress: 0,
      traveledLength: 0,
      tangent: [0, 1, 0],
      headingDeg: 0,
      pitchDeg: 0,
    };
  }
  const clamped = Math.max(0, Math.min(1, Number(t01) || 0));
  const target = clamped * totalLength;

  let lo = 0;
  let hi = lengths.length - 1;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (lengths[mid] <= target) lo = mid;
    else hi = mid;
  }

  const segLen = lengths[hi] - lengths[lo];
  const alpha = segLen > 1e-9 ? (target - lengths[lo]) / segLen : 0;
  const a = points[lo];
  const b = points[hi];
  const position = [
    a[0] + (b[0] - a[0]) * alpha,
    a[1] + (b[1] - a[1]) * alpha,
    a[2] + (b[2] - a[2]) * alpha,
  ];
  const tangent = _computeTangent(points, lo, hi);
  const horiz = Math.hypot(tangent[0], tangent[1]);
  // Z-up azimuth: 0° = +Y (North), 90° = +X (East)
  const headingDeg = horiz > 1e-6 ? ((Math.atan2(tangent[0], tangent[1]) * 180) / Math.PI + 360) % 360 : 0;
  const pitchDeg = (Math.atan2(tangent[2], Math.max(1e-6, horiz)) * 180) / Math.PI;
  const nearestIdx = alpha < 0.5 ? lo : hi;

  return {
    position,
    index: lo,
    cameraIndex: nearestIdx + 1,
    progress: clamped,
    traveledLength: target,
    tangent,
    headingDeg,
    pitchDeg,
  };
}

export function computeFlightStats(table, sampleCount = 64) {
  const { points, lengths, totalLength } = table || { points: [], lengths: [], totalLength: 0 };
  if (points.length === 0) {
    return {
      cameraCount: 0,
      totalLength: 0,
      minZ: 0,
      maxZ: 0,
      avgZ: 0,
      altitudeSpan: 0,
      meanStep: 0,
      maxStep: 0,
      elevationSamples: [],
    };
  }
  let minZ = Infinity;
  let maxZ = -Infinity;
  let sumZ = 0;
  for (const p of points) {
    if (p[2] < minZ) minZ = p[2];
    if (p[2] > maxZ) maxZ = p[2];
    sumZ += p[2];
  }
  let maxStep = 0;
  for (let i = 1; i < lengths.length; i++) {
    const step = lengths[i] - lengths[i - 1];
    if (step > maxStep) maxStep = step;
  }
  const nSamples = Math.max(2, Math.min(sampleCount, Math.max(2, points.length)));
  const elevationSamples = [];
  for (let i = 0; i < nSamples; i++) {
    const t = i / (nSamples - 1);
    const s = interpolateAlongPath(table, t);
    if (s) elevationSamples.push({ progress: t, z: s.position[2] });
  }
  return {
    cameraCount: points.length,
    totalLength,
    minZ,
    maxZ,
    avgZ: sumZ / points.length,
    altitudeSpan: maxZ - minZ,
    meanStep: points.length > 1 ? totalLength / (points.length - 1) : 0,
    maxStep,
    elevationSamples,
  };
}
