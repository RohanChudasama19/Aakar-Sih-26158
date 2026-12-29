import React from 'react';
import styles from './TrajectoryMinimap.module.css';

export default function TrajectoryMinimap({ flightState, onScrub }) {
  const pts = flightState?.points;
  if (!flightState?.visible || !Array.isArray(pts) || pts.length < 2) return null;

  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const p of pts) {
    if (p[0] < minX) minX = p[0];
    if (p[0] > maxX) maxX = p[0];
    if (p[1] < minY) minY = p[1];
    if (p[1] > maxY) maxY = p[1];
  }
  const W = 148, H = 112, pad = 12;
  const spanX = Math.max(1e-4, maxX - minX);
  const spanY = Math.max(1e-4, maxY - minY);
  const scale = Math.min((W - pad * 2) / spanX, (H - pad * 2) / spanY);
  const offX = (W - spanX * scale) / 2;
  const offY = (H - spanY * scale) / 2;

  const toX = (x) => offX + (x - minX) * scale;
  const toY = (y) => H - (offY + (y - minY) * scale); // +Y = North (up)

  const polyPts = pts.map((p) => `${toX(p[0]).toFixed(1)},${toY(p[1]).toFixed(1)}`).join(' ');
  const progress = Math.max(0, Math.min(1, flightState.progress || 0));
  const doneIdx = Math.max(1, Math.min(pts.length - 1, Math.round(progress * (pts.length - 1))));
  const donePts = pts.slice(0, doneIdx + 1).map((p) => `${toX(p[0]).toFixed(1)},${toY(p[1]).toFixed(1)}`).join(' ');

  const pos = flightState.position || pts[0];
  const dx = toX(pos[0]);
  const dy = toY(pos[1]);
  const hdg = flightState.headingDeg || 0;

  // Click any point along radar to jump nearest waypoint
  const handleSvgClick = (e) => {
    if (!onScrub) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const sx = ((e.clientX - rect.left) / rect.width) * W;
    const sy = ((e.clientY - rect.top) / rect.height) * H;
    let best = 0;
    let bestD = Infinity;
    for (let i = 0; i < pts.length; i++) {
      const d = Math.hypot(toX(pts[i][0]) - sx, toY(pts[i][1]) - sy);
      if (d < bestD) { bestD = d; best = i; }
    }
    onScrub(best / Math.max(1, pts.length - 1));
  };

  return (
    <div className={styles.radar} title="2D trajectory radar — click path to jump drone">
      <div className={styles.header}>
        <span>Path Radar</span>
        <span>{Math.round(hdg)}°</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className={styles.svg} onClick={handleSvgClick}>
        <rect x="2" y="2" width={W - 4} height={H - 4} rx="6" fill="none" stroke="var(--border-color)" strokeDasharray="2 3" />
        <polyline points={polyPts} fill="none" stroke="var(--accent-primary)" strokeOpacity="0.4" strokeWidth="2" />
        <polyline points={donePts} fill="none" stroke="var(--color-success)" strokeWidth="2.4" />
        <g transform={`translate(${dx.toFixed(1)}, ${dy.toFixed(1)}) rotate(${hdg.toFixed(1)})`}>
          <polygon points="0,0 8,-18 -8,-18" fill="var(--accent-primary)" fillOpacity="0.22" />
        </g>
        <circle cx={toX(pts[0][0])} cy={toY(pts[0][1])} r="3" fill="#10b981" />
        <circle cx={toX(pts[pts.length - 1][0])} cy={toY(pts[pts.length - 1][1])} r="3" fill="#f43f5e" />
        <circle cx={dx} cy={dy} r="4.2" fill="var(--accent-primary)" stroke="var(--bg-card)" strokeWidth="1.5" />
      </svg>
    </div>
  );
}
