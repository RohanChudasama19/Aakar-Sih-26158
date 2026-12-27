/**
 * flightPath.js — Pure helpers for single-pass drone trajectory interpolation and stats.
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

export function interpolateAlongPath(table, t01) {
  const { points, lengths, totalLength } = table || { points: [], lengths: [], totalLength: 0 };
  if (points.length === 0) return null;
  if (points.length === 1 || totalLength <= 1e-9) {
    return { position: [...points[0]], index: 0, progress: 0 };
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
  return {
    position: [
      a[0] + (b[0] - a[0]) * alpha,
      a[1] + (b[1] - a[1]) * alpha,
      a[2] + (b[2] - a[2]) * alpha,
    ],
    index: lo,
    progress: clamped,
  };
}
