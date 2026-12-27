/**
 * elevationProfile.js — Pure helpers for 2D terrain/building elevation cross-sections and volume estimates.
 */

export function buildProfileStats(rawSamples) {
  const samples = (Array.isArray(rawSamples) ? rawSamples : []).filter(
    s => s && Number.isFinite(Number(s.d)) && Number.isFinite(Number(s.z))
  ).map(s => ({ d: Number(s.d), z: Number(s.z) }));

  if (samples.length === 0) {
    return { samples: [], minZ: 0, maxZ: 0, relief: 0, totalHorizontal: 0 };
  }
  let minZ = samples[0].z;
  let maxZ = samples[0].z;
  for (const s of samples) {
    if (s.z < minZ) minZ = s.z;
    if (s.z > maxZ) maxZ = s.z;
  }
  return {
    samples,
    minZ,
    maxZ,
    relief: maxZ - minZ,
    totalHorizontal: samples[samples.length - 1].d - samples[0].d,
  };
}

export function sampleElevationAlongSegment(p1, p2, raycastZAtXY, steps = 40) {
  if (!p1 || !p2 || typeof raycastZAtXY !== 'function') {
    return buildProfileStats([]);
  }
  const dx = Number(p2.x) - Number(p1.x);
  const dy = Number(p2.y) - Number(p1.y);
  const horiz = Math.hypot(dx, dy);
  const count = Math.max(2, Math.floor(steps));
  const raw = [];
  for (let i = 0; i <= count; i++) {
    const t = i / count;
    const x = Number(p1.x) + dx * t;
    const y = Number(p1.y) + dy * t;
    const z = raycastZAtXY(x, y);
    if (Number.isFinite(z)) {
      raw.push({ d: horiz * t, z });
    }
  }
  return buildProfileStats(raw);
}

export function computeHorizontalArea2d(points) {
  if (!Array.isArray(points) || points.length < 3) return 0;
  let sum = 0;
  for (let i = 0; i < points.length; i++) {
    const a = points[i];
    const b = points[(i + 1) % points.length];
    sum += Number(a.x) * Number(b.y) - Number(b.x) * Number(a.y);
  }
  return Math.abs(sum) * 0.5;
}

export function computeStructureHeightAndVolume(points, explicitBaseZ = null) {
  if (!Array.isArray(points) || points.length < 2) {
    return { valid: false, footprintArea: 0, baseZ: 0, topZ: 0, height: 0, volume: 0 };
  }
  const zs = points.map(p => Number(p.z)).filter(Number.isFinite);
  if (zs.length < 2) {
    return { valid: false, footprintArea: 0, baseZ: 0, topZ: 0, height: 0, volume: 0 };
  }
  const minZ = Math.min(...zs);
  const maxZ = Math.max(...zs);
  const meanZ = zs.reduce((a, b) => a + b, 0) / zs.length;
  const baseZ = explicitBaseZ !== null && Number.isFinite(explicitBaseZ) ? explicitBaseZ : minZ;
  const height = Math.max(0, maxZ - baseZ);
  const footprintArea = points.length >= 3 ? computeHorizontalArea2d(points) : 0;
  // Use mean top height above base when 3+ footprint corners span elevated surface
  const avgHeight = Math.max(0, meanZ - baseZ);
  const volume = footprintArea * (avgHeight > 1e-6 ? avgHeight : height);
  return {
    valid: true,
    footprintArea,
    baseZ,
    topZ: maxZ,
    height,
    volume,
  };
}
