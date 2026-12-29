/**
 * coverageAdvisor.js — Computes honest azimuth (N/E/S/W) observation coverage
 * from real SfM camera positions and recommends a targeted follow-up pass.
 */

const SECTORS = [
  { id: 'N', label: 'North', minDeg: 315, maxDeg: 45 },
  { id: 'E', label: 'East', minDeg: 45, maxDeg: 135 },
  { id: 'S', label: 'South', minDeg: 135, maxDeg: 225 },
  { id: 'W', label: 'West', minDeg: 225, maxDeg: 315 },
];

export function computeAzimuthCoverage(rawCenters) {
  const pts = Array.isArray(rawCenters)
    ? rawCenters.filter(
        (c) => Array.isArray(c) && c.length >= 3 && Number.isFinite(c[0]) && Number.isFinite(c[1]) && Number.isFinite(c[2])
      )
    : [];

  if (pts.length < 2) {
    return {
      available: false,
      cameraCount: pts.length,
      sectors: SECTORS.map((s) => ({ ...s, count: 0, ratio: 0, level: 'weak' })),
      weakest: null,
      recommendation: 'Camera positions unavailable for azimuth coverage analysis.',
    };
  }

  let cx = 0;
  let cy = 0;
  for (const p of pts) {
    cx += p[0];
    cy += p[1];
  }
  cx /= pts.length;
  cy /= pts.length;

  const counts = { N: 0, E: 0, S: 0, W: 0 };
  for (const p of pts) {
    const dx = p[0] - cx;
    const dy = p[1] - cy;
    // Z-up azimuth: 0° = +Y (North), 90° = +X (East)
    const deg = ((Math.atan2(dx, dy) * 180) / Math.PI + 360) % 360;
    if (deg >= 315 || deg < 45) counts.N += 1;
    else if (deg < 135) counts.E += 1;
    else if (deg < 225) counts.S += 1;
    else counts.W += 1;
  }

  const maxCount = Math.max(1, ...Object.values(counts));
  const sectors = SECTORS.map((s) => {
    const count = counts[s.id];
    const pctOfTotal = Math.round((count / pts.length) * 100);
    const relative = count / maxCount;
    const level = relative >= 0.6 ? 'good' : relative >= 0.25 ? 'moderate' : 'weak';
    return {
      id: s.id,
      label: s.label,
      count,
      pctOfTotal,
      ratio: Number(relative.toFixed(3)),
      level,
    };
  });

  const weakest = [...sectors].sort((a, b) => a.count - b.count)[0];
  const recommendation =
    weakest.ratio >= 0.6
      ? 'Viewing angles are well balanced around the scene. No urgent extra pass needed.'
      : `${weakest.label} side has the fewest viewpoints (${weakest.count} of ${pts.length} cameras, ${weakest.pctOfTotal}%). Add one oblique return pass along the ${weakest.label.toLowerCase()} edge (~35° gimbal pitch) to reduce rear-wall occlusion.`;

  return {
    available: true,
    cameraCount: pts.length,
    sectors,
    weakest,
    recommendation,
  };
}
