import React, { useState, useEffect, useId } from 'react';
import {
  Route,
  Play,
  Pause,
  RotateCcw,
  SkipBack,
  SkipForward,
  Repeat,
  Video,
  MapPin,
  MoveVertical,
  ChevronDown,
  ChevronUp,
  X,
} from 'lucide-react';
import { headingToCardinal } from '../../utils/flightPath.js';
import styles from './FlightPathHUD.module.css';

const SPEEDS = [0.5, 1, 2, 4];

function AltitudeSparkline({ stats, progress, unit }) {
  const clipId = useId();
  const samples = stats?.elevationSamples || [];
  const W = 420;
  const H = 44;
  const padX = 2;
  const padY = 5;

  if (samples.length < 2) {
    return (
      <div className={styles.sparklineWrap}>
        <svg className={styles.sparklineSvg} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none">
          <line x1={padX} y1={H / 2} x2={W - padX} y2={H / 2} stroke="rgba(34,211,238,0.45)" strokeWidth="2" />
        </svg>
      </div>
    );
  }

  const minZ = stats.minZ;
  const span = Math.max(1e-4, stats.maxZ - stats.minZ);
  const flat = stats.maxZ - stats.minZ < 1e-3;
  const toX = (p) => padX + p * (W - padX * 2);
  const toY = (z) => (flat ? H / 2 : H - padY - ((z - minZ) / span) * (H - padY * 2));

  const linePts = samples.map((s) => `${toX(s.progress).toFixed(1)},${toY(s.z).toFixed(1)}`).join(' ');
  const areaPts = `${padX},${H} ${linePts} ${W - padX},${H}`;
  const clamped = Math.max(0, Math.min(1, progress || 0));
  const headX = toX(clamped);

  // Interpolate Y for playhead dot
  const fIdx = clamped * (samples.length - 1);
  const i0 = Math.floor(fIdx);
  const i1 = Math.min(samples.length - 1, i0 + 1);
  const frac = fIdx - i0;
  const headZ = samples[i0].z + (samples[i1].z - samples[i0].z) * frac;
  const headY = toY(headZ);

  return (
    <div className={styles.sparklineWrap} title={`Altitude profile (${unit}) — drag to scrub`}>
      <svg className={styles.sparklineSvg} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none">
        <defs>
          <clipPath id={clipId}>
            <rect x="0" y="0" width={headX} height={H} />
          </clipPath>
          <linearGradient id={`${clipId}-grad`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="rgba(45, 212, 191, 0.36)" />
            <stop offset="100%" stopColor="rgba(45, 212, 191, 0.02)" />
          </linearGradient>
        </defs>
        <line x1="0" y1={H * 0.5} x2={W} y2={H * 0.5} stroke="rgba(148,163,184,0.12)" strokeDasharray="3 4" strokeWidth="1" />
        <polygon points={areaPts} fill="rgba(14, 165, 233, 0.12)" />
        <polyline points={linePts} fill="none" stroke="rgba(56, 189, 248, 0.45)" strokeWidth="1.5" />
        <g clipPath={`url(#${clipId})`}>
          <polygon points={areaPts} fill={`url(#${clipId}-grad)`} />
          <polyline points={linePts} fill="none" stroke="#2dd4bf" strokeWidth="2.2" />
        </g>
        <line x1={headX} y1="0" x2={headX} y2={H} stroke="var(--text-primary)" strokeOpacity="0.55" strokeWidth="1" />
        <circle cx={headX} cy={headY} r="3.6" fill="#10b981" stroke="var(--bg-card)" strokeWidth="1.4" />
      </svg>
    </div>
  );
}

export default function FlightPathHUD({
  flightState,
  metricSafe,
  onPlayPause,
  onReset,
  onScrub,
  onSpeedChange,
  onOptionsChange,
  onClose,
}) {
  const [collapsed, setCollapsed] = useState(false);

  const visible = !!flightState?.visible;
  const playing = !!flightState?.playing;
  const progress = flightState?.progress || 0;
  const cameraCount = flightState?.cameraCount || 0;
  const cameraIndex = flightState?.cameraIndex || (cameraCount > 0 ? 1 : 0);
  const totalLength = flightState?.totalLength || 0;
  const traveledLength = flightState?.traveledLength || 0;
  const speed = flightState?.speed || 1;
  const loop = flightState?.loop !== false;
  const followCam = !!flightState?.followCam;
  const showWaypoints = flightState?.showWaypoints !== false;
  const showDropLines = flightState?.showDropLines !== false;
  const headingDeg = flightState?.headingDeg || 0;
  const pitchDeg = flightState?.pitchDeg || 0;
  const agl = flightState?.agl || 0;
  const posZ = flightState?.position ? flightState.position[2] : flightState?.stats?.avgZ || 0;
  const unit = metricSafe ? 'm' : 'units';
  const isComplete = !playing && progress >= 0.999 && !loop;
  const cardinal = headingToCardinal(headingDeg);

  useEffect(() => {
    if (!visible) return undefined;
    const onKeyDown = (e) => {
      const tag = e.target?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || tag === 'BUTTON') return;
      if (e.code === 'Space') {
        e.preventDefault();
        onPlayPause?.();
      } else if (e.code === 'ArrowRight' && cameraCount > 1) {
        e.preventDefault();
        onScrub?.(Math.min(1, progress + 1 / (cameraCount - 1)));
      } else if (e.code === 'ArrowLeft' && cameraCount > 1) {
        e.preventDefault();
        onScrub?.(Math.max(0, progress - 1 / (cameraCount - 1)));
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [visible, progress, cameraCount, onPlayPause, onScrub]);

  if (!visible) return null;

  const stepCamera = (dir) => {
    if (cameraCount < 2) return;
    const step = 1 / (cameraCount - 1);
    onScrub?.(Math.max(0, Math.min(1, progress + dir * step)));
  };

  return (
    <div className={`${styles.hud} ${collapsed ? styles.hudCollapsed : ''}`} role="region" aria-label="Drone Flight Path Telemetry">
      <div className={`${styles.header} ${collapsed ? styles.headerCollapsed : ''}`}>
        <div className={styles.titleGroup}>
          <span
            className={`${styles.statusDot} ${playing ? styles.statusDotLive : ''} ${isComplete ? styles.statusDotDone : ''}`}
          />
          <Route size={13} color="var(--accent-primary)" />
          <span className={styles.title}>Flight Telemetry</span>
          <span className={`${styles.stateTag} ${playing ? styles.stateTagLive : ''}`}>
            {playing ? 'REPLAYING' : isComplete ? 'COMPLETE' : 'STANDBY'}
          </span>
          <span
            className={`${styles.metricTag} ${metricSafe ? styles.metricTagSafe : ''}`}
            title={
              metricSafe
                ? 'GPS-georeferenced mission — values are in real-world meters.'
                : 'No GPS telemetry provided — values are in relative model units, not meters.'
            }
          >
            {metricSafe ? 'METRIC (m)' : 'RELATIVE (no GPS)'}
          </span>
        </div>
        <div className={styles.headerActions}>
          {!collapsed && (
            <div className={styles.legend}>
              <span className={styles.legendItem}><i className={styles.dotStart} /> Start</span>
              <span className={styles.legendItem}><i className={styles.dotDrone} /> Drone</span>
              <span className={styles.legendItem}><i className={styles.dotEnd} /> End</span>
            </div>
          )}
          {collapsed && (
            <button
              type="button"
              className={styles.iconBtn}
              onClick={onPlayPause}
              title={playing ? 'Pause' : 'Replay'}
            >
              {playing ? <Pause size={13} /> : <Play size={13} />}
            </button>
          )}
          <button
            type="button"
            className={styles.iconBtn}
            onClick={() => setCollapsed((c) => !c)}
            title={collapsed ? 'Expand HUD' : 'Collapse HUD'}
          >
            {collapsed ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </button>
          <button type="button" className={styles.iconBtn} onClick={onClose} title="Close Flight Path Overlay">
            <X size={14} />
          </button>
        </div>
      </div>

      {!collapsed && (
        <div className={styles.body}>
          <div className={styles.topDeckRow}>
            <div className={styles.metricsGrid}>
              <div className={styles.metricCell}>
                <span className={styles.metricLabel}>Camera</span>
                <span className={styles.metricValue}>
                  {String(cameraIndex).padStart(String(cameraCount).length, '0')} / {cameraCount}
                </span>
                <span className={styles.metricSub}>{(progress * 100).toFixed(1)}% flown</span>
              </div>

              <div className={styles.metricCell}>
                <span className={styles.metricLabel}>Distance</span>
                <span className={styles.metricValue}>
                  {traveledLength.toFixed(1)} {unit}
                </span>
                <span className={styles.metricSub}>of {totalLength.toFixed(1)} {unit}</span>
              </div>

              <div className={styles.metricCell}>
                <span className={styles.metricLabel}>Altitude</span>
                <span className={styles.metricValue}>
                  {posZ.toFixed(2)} {unit}
                </span>
                <span className={styles.metricSub}>AGL {agl.toFixed(2)} {unit}</span>
              </div>

              <div className={styles.metricCell}>
                <span className={styles.metricLabel}>Heading</span>
                <div className={styles.headingRow}>
                  <svg className={styles.compassSvg} viewBox="0 0 24 24">
                    <circle cx="12" cy="12" r="10" fill="none" stroke="rgba(148,163,184,0.32)" strokeWidth="1.2" />
                    <g transform={`rotate(${headingDeg} 12 12)`}>
                      <polygon points="12,3.5 15,12 12,10.5 9,12" fill="var(--accent-primary)" />
                      <polygon points="12,20.5 14.2,12.5 12,13.6 9.8,12.5" fill="var(--text-secondary)" opacity="0.55" />
                    </g>
                  </svg>
                  <span className={styles.metricValue}>
                    {Math.round(headingDeg)}° {cardinal}
                  </span>
                </div>
                <span className={styles.metricSub}>
                  Pitch {pitchDeg >= 0 ? '+' : ''}{pitchDeg.toFixed(1)}°
                </span>
              </div>
            </div>

            <div className={styles.timelineBox}>
              <div className={styles.timelineMeta}>
                <span>ALTITUDE PROFILE &amp; SCRUBBER</span>
                <span>
                  Min {flightState?.stats ? flightState.stats.minZ.toFixed(2) : '0.00'} • Max{' '}
                  {flightState?.stats ? flightState.stats.maxZ.toFixed(2) : '0.00'} {unit}
                </span>
              </div>
              <div style={{ position: 'relative' }}>
                <AltitudeSparkline stats={flightState?.stats} progress={progress} unit={unit} />
                <input
                  type="range"
                  min="0"
                  max="1000"
                  value={Math.round(progress * 1000)}
                  onChange={(e) => onScrub?.(Number(e.target.value) / 1000)}
                  className={styles.scrubber}
                  aria-label="Flight timeline scrubber"
                />
              </div>
            </div>
          </div>

          <div className={styles.deckFooter}>
            <div className={styles.controlsBar}>
              <div className={styles.transport}>
                <button type="button" className={styles.ctrlBtn} onClick={onReset} title="Restart trajectory">
                  <RotateCcw size={13} />
                </button>
                <button type="button" className={styles.ctrlBtn} onClick={() => stepCamera(-1)} title="Previous camera (←)">
                  <SkipBack size={13} />
                </button>
                <button type="button" className={styles.playBtn} onClick={onPlayPause} title={playing ? 'Pause (Space)' : 'Replay (Space)'}>
                  {playing ? <Pause size={13} /> : <Play size={13} />}
                  <span>{playing ? 'Pause' : isComplete ? 'Replay' : 'Play'}</span>
                </button>
                <button type="button" className={styles.ctrlBtn} onClick={() => stepCamera(1)} title="Next camera (→)">
                  <SkipForward size={13} />
                </button>
                <button
                  type="button"
                  className={`${styles.ctrlBtn} ${loop ? styles.ctrlBtnActive : ''}`}
                  onClick={() => onOptionsChange?.({ loop: !loop })}
                  title="Toggle Loop Replay"
                >
                  <Repeat size={13} />
                </button>
              </div>

              <div className={styles.speedGroup} role="group" aria-label="Replay speed">
                {SPEEDS.map((s) => (
                  <button
                    key={s}
                    type="button"
                    className={`${styles.speedBtn} ${Math.abs(speed - s) < 0.01 ? styles.speedBtnActive : ''}`}
                    onClick={() => onSpeedChange?.(s)}
                  >
                    {s}×
                  </button>
                ))}
              </div>
            </div>

            <div className={styles.chipGroup}>
              <button
                type="button"
                className={`${styles.chip} ${showWaypoints ? styles.chipActive : ''}`}
                onClick={() => onOptionsChange?.({ showWaypoints: !showWaypoints })}
              >
                <MapPin size={11} /> Waypoints
              </button>
              <button
                type="button"
                className={`${styles.chip} ${showDropLines ? styles.chipActive : ''}`}
                onClick={() => onOptionsChange?.({ showDropLines: !showDropLines })}
              >
                <MoveVertical size={11} /> Drop Lines
              </button>
              <button
                type="button"
                className={`${styles.chip} ${followCam ? styles.chipActive : ''}`}
                onClick={() => onOptionsChange?.({ followCam: !followCam })}
              >
                <Video size={11} /> Follow Drone
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
