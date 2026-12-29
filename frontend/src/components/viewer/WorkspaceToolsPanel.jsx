import React, { useState, useEffect } from 'react';
import { MapPin, Bookmark, Camera, Compass, Trash2, Layers } from 'lucide-react';
import { computeAzimuthCoverage } from '../../utils/coverageAdvisor.js';
import styles from './WorkspaceToolsPanel.module.css';

export default function WorkspaceToolsPanel({
  mission,
  viewer,
  activeTool,
  onSelectTool,
  metricLabel,
  pins,
  pendingPin,
  onCreatePin,
  onDeletePin,
  onCancelPendingPin,
  depthStatus,
  depthVisible,
  onToggleDepth,
}) {
  const [tab, setTab] = useState('pins');
  const [pinTitle, setPinTitle] = useState('');
  const [pinCategory, setPinCategory] = useState('Damage');
  const [pinSeverity, setPinSeverity] = useState('High');

  const storageKey = `aakar:bookmarks:${mission?.id || 'default'}`;
  const [bookmarks, setBookmarks] = useState([]);
  const [bmName, setBmName] = useState('');
  const [includeStamp, setIncludeStamp] = useState(true);

  const [advisor, setAdvisor] = useState(null);
  const [supportSummary, setSupportSummary] = useState(null);

  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey) || '[]');
      setBookmarks(Array.isArray(saved) ? saved : []);
    } catch {
      setBookmarks([]);
    }
  }, [storageKey]);

  useEffect(() => {
    if (pendingPin) setTab('pins');
  }, [pendingPin]);

  useEffect(() => {
    if (tab !== 'advisor' || !mission?.id) return;
    let cancelled = false;
    async function loadAdvisor() {
      try {
        const camUrl = mission.representations?.sparse?.cameras_url || `/api/jobs/${mission.id}/files/sparse/cameras.json`;
        const camRes = await fetch(camUrl);
        if (camRes.ok && !cancelled) {
          const parsed = await camRes.json();
          setAdvisor(computeAzimuthCoverage(parsed?.centers || []));
        }
      } catch {
        if (!cancelled) setAdvisor(computeAzimuthCoverage([]));
      }
      try {
        const supRes = await fetch(`/api/jobs/${mission.id}/files/mesh/surface_support_summary.json`);
        if (supRes.ok && !cancelled) setSupportSummary(await supRes.json());
      } catch {
        /* optional */
      }
    }
    loadAdvisor();
    return () => { cancelled = true; };
  }, [tab, mission?.id]);

  const handleSavePin = async (e) => {
    e.preventDefault();
    if (!pendingPin) return;
    const title = pinTitle.trim() || `${pinCategory} Spot #${pins.length + 1}`;
    await onCreatePin({
      title,
      category: pinCategory,
      severity: pinSeverity,
      x: pendingPin.x,
      y: pendingPin.y,
      z: pendingPin.z,
    });
    setPinTitle('');
  };

  const handleSaveBookmark = () => {
    if (!viewer?.getCameraPose) return;
    const pose = viewer.getCameraPose();
    const next = [
      ...bookmarks,
      {
        id: `${Date.now()}`,
        name: bmName.trim() || `View ${bookmarks.length + 1}`,
        position: pose.position,
        target: pose.target,
      },
    ];
    setBookmarks(next);
    setBmName('');
    try { localStorage.setItem(storageKey, JSON.stringify(next)); } catch { /* ignore */ }
  };

  const handleDeleteBookmark = (id) => {
    const next = bookmarks.filter((b) => b.id !== id);
    setBookmarks(next);
    try { localStorage.setItem(storageKey, JSON.stringify(next)); } catch { /* ignore */ }
  };

  const handleSnapshot = () => {
    if (!viewer?.captureSnapshot) return;
    viewer.captureSnapshot({
      missionName: mission?.name || mission?.id || 'AAKAR Mission',
      metricLabel,
      includeStamp,
    });
  };

  const sevClass = (sev) => (sev === 'High' ? styles.badgeHigh : sev === 'Low' ? styles.badgeLow : styles.badgeMedium);
  const sectorFill = (lvl) =>
    lvl === 'good'
      ? 'color-mix(in srgb, var(--color-success) 32%, transparent)'
      : lvl === 'moderate'
        ? 'color-mix(in srgb, var(--color-warning) 35%, transparent)'
        : 'color-mix(in srgb, var(--color-danger) 35%, transparent)';
  const sectorStroke = (lvl) =>
    lvl === 'good' ? 'var(--color-success)' : lvl === 'moderate' ? 'var(--color-warning)' : 'var(--color-danger)';

  const sectorPaths = {
    N: 'M105,85 L55,35 A70,70 0 0,1 155,35 Z',
    E: 'M105,85 L155,35 A70,70 0 0,1 155,135 Z',
    S: 'M105,85 L155,135 A70,70 0 0,1 55,135 Z',
    W: 'M105,85 L55,135 A70,70 0 0,1 55,35 Z',
  };

  const supPct = supportSummary?.supported_face_ratio != null ? supportSummary.supported_face_ratio * 100 : null;
  const wkPct = supportSummary?.weak_face_ratio != null ? supportSummary.weak_face_ratio * 100 : null;
  const unPct = supportSummary?.unobserved_face_ratio != null ? supportSummary.unobserved_face_ratio * 100 : null;

  return (
    <div className={styles.wrap}>
      <div className={styles.tabs} role="tablist">
        <button type="button" className={`${styles.tabBtn} ${tab === 'pins' ? styles.tabBtnActive : ''}`} onClick={() => setTab('pins')}>
          <MapPin size={12} /> Pins ({pins.length})
        </button>
        <button type="button" className={`${styles.tabBtn} ${tab === 'views' ? styles.tabBtnActive : ''}`} onClick={() => setTab('views')}>
          <Bookmark size={12} /> Views
        </button>
        <button type="button" className={`${styles.tabBtn} ${tab === 'advisor' ? styles.tabBtnActive : ''}`} onClick={() => setTab('advisor')}>
          <Compass size={12} /> Advisor
        </button>
      </div>

      {tab === 'pins' && (
        <div className={styles.card}>
          <button
            type="button"
            className={`${styles.btnGhost} ${activeTool === 'pin' ? styles.btnActive : ''}`}
            onClick={() => onSelectTool(activeTool === 'pin' ? 'ORBIT' : 'pin')}
          >
            <MapPin size={12} />
            {activeTool === 'pin' ? 'Click model to drop pin (Active)' : 'Add 3D Inspection Pin'}
          </button>

          {pendingPin && (
            <form onSubmit={handleSavePin} style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              <input
                className={styles.input}
                placeholder="Note (e.g. North facade crack)"
                value={pinTitle}
                onChange={(e) => setPinTitle(e.target.value)}
                autoFocus
              />
              <div className={styles.row}>
                <select className={styles.select} value={pinCategory} onChange={(e) => setPinCategory(e.target.value)}>
                  <option value="Damage">Damage</option>
                  <option value="Hazard">Hazard</option>
                  <option value="Landmark">Landmark</option>
                  <option value="Note">Note</option>
                </select>
                <select className={styles.select} value={pinSeverity} onChange={(e) => setPinSeverity(e.target.value)}>
                  <option value="High">High</option>
                  <option value="Medium">Medium</option>
                  <option value="Low">Low</option>
                </select>
              </div>
              <div className={styles.row}>
                <button type="submit" className={styles.btnPrimary}>Save Pin</button>
                <button type="button" className={styles.btnGhost} onClick={onCancelPendingPin}>Cancel</button>
              </div>
            </form>
          )}

          {pins.length === 0 ? (
            <div className={styles.hint}>No pins yet. Saved pins persist on the backend and appear inside the Printable Report (PDF).</div>
          ) : (
            <div className={styles.list}>
              {pins.map((p) => (
                <div key={p.id} className={styles.item}>
                  <button
                    type="button"
                    className={styles.itemBtn}
                    onClick={() => viewer?.focusAnnotation?.(p)}
                    title="Fly camera to pin"
                  >
                    <span className={styles.itemTitle}>{p.title}</span>
                    <span className={styles.itemMeta}>
                      {p.category} • <span className={sevClass(p.severity)}>{p.severity}</span> • ({Number(p.x).toFixed(1)}, {Number(p.y).toFixed(1)}, {Number(p.z).toFixed(1)})
                    </span>
                  </button>
                  <button type="button" className={styles.iconDel} onClick={() => onDeletePin(p.id)} title="Delete pin">
                    <Trash2 size={12} />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === 'views' && (
        <div className={styles.card}>
          <div className={styles.row}>
            <input
              className={styles.input}
              placeholder="Viewpoint name..."
              value={bmName}
              onChange={(e) => setBmName(e.target.value)}
            />
            <button type="button" className={styles.btnGhost} onClick={handleSaveBookmark}>Save</button>
          </div>
          {bookmarks.length === 0 ? (
            <div className={styles.hint}>Orbit to a good angle and save it for one-click smooth replay.</div>
          ) : (
            <div className={styles.list}>
              {bookmarks.map((b) => (
                <div key={b.id} className={styles.item}>
                  <button
                    type="button"
                    className={styles.itemBtn}
                    onClick={() => viewer?.setCameraPose?.(b.position, b.target, true)}
                  >
                    <span className={styles.itemTitle}>{b.name}</span>
                    <span className={styles.itemMeta}>Click to glide camera</span>
                  </button>
                  <button type="button" className={styles.iconDel} onClick={() => handleDeleteBookmark(b.id)} title="Delete bookmark">
                    <Trash2 size={12} />
                  </button>
                </div>
              ))}
            </div>
          )}
          <div style={{ borderTop: '1px solid var(--border-color)', paddingTop: '7px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '11px', cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={includeStamp}
                onChange={(e) => setIncludeStamp(e.target.checked)}
                style={{ accentColor: 'var(--accent-primary)' }}
              />
              Include mission metadata stamp
            </label>
            <button type="button" className={styles.btnPrimary} onClick={handleSnapshot}>
              <Camera size={12} /> Export PNG Snapshot
            </button>
          </div>
        </div>
      )}

      {tab === 'advisor' && (
        <div className={styles.card}>
          {advisor?.available ? (
            <>
              <svg viewBox="0 0 210 170" className={styles.radarSvg}>
                <circle cx="105" cy="85" r="70" fill="none" stroke="var(--border-color)" strokeDasharray="3 3" />
                <circle cx="105" cy="85" r="40" fill="none" stroke="var(--border-color)" strokeDasharray="3 3" />
                {advisor.sectors.map((s) => (
                  <path
                    key={s.id}
                    d={sectorPaths[s.id]}
                    fill={sectorFill(s.level)}
                    stroke={sectorStroke(s.level)}
                    strokeWidth="1.5"
                  />
                ))}
                <text x="105" y="12" textAnchor="middle" fontSize="11" fill="var(--text-primary)" fontWeight="700">N</text>
                <text x="191" y="89" textAnchor="middle" fontSize="11" fill="var(--text-primary)" fontWeight="700">E</text>
                <text x="105" y="166" textAnchor="middle" fontSize="11" fill="var(--text-primary)" fontWeight="700">S</text>
                <text x="19" y="89" textAnchor="middle" fontSize="11" fill="var(--text-primary)" fontWeight="700">W</text>
                <circle cx="105" cy="85" r="9" fill="var(--bg-card)" stroke="var(--accent-primary)" strokeWidth="2" />
              </svg>
              <div className={styles.hint} style={{ color: 'var(--text-primary)' }}>
                {advisor.recommendation}
              </div>
            </>
          ) : (
            <div className={styles.hint}>Camera trajectory unavailable for azimuth sector analysis.</div>
          )}

          {supPct != null && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '10px', color: 'var(--text-secondary)' }}>
                <span>Supported {supPct.toFixed(1)}%</span>
                <span>Weak {(wkPct || 0).toFixed(1)}%</span>
                <span>Unobs. {(unPct || 0).toFixed(1)}%</span>
              </div>
              <div className={styles.barTrack}>
                <div style={{ width: `${supPct}%`, background: 'var(--color-success)' }} />
                <div style={{ width: `${wkPct || 0}%`, background: 'var(--color-warning)' }} />
                <div style={{ width: `${unPct || 0}%`, background: 'var(--color-danger)' }} />
              </div>
            </div>
          )}

          <div style={{ borderTop: '1px solid var(--border-color)', paddingTop: '7px', display: 'flex', flexDirection: 'column', gap: '5px' }}>
            <button
              type="button"
              className={`${styles.btnGhost} ${depthVisible ? styles.btnActive : ''}`}
              disabled={!depthStatus?.available}
              onClick={onToggleDepth}
              style={{ opacity: depthStatus?.available ? 1 : 0.6, cursor: depthStatus?.available ? 'pointer' : 'not-allowed' }}
            >
              <Layers size={12} />
              {depthStatus?.available
                ? depthVisible ? 'Hide Inferred Depth Fill' : 'Show Inferred Depth Fill'
                : 'Depth Fill (Not Generated)'}
            </button>
            <div className={styles.hint}>
              {depthStatus?.available
                ? 'Separate preview cloud — INFERRED, never fused into measured mesh.'
                : depthStatus?.model_ready
                  ? 'ONNX ready. Run depth preview for this mission to populate blind spots.'
                  : 'Run scripts/download_depth_model.py to enable optional Depth Anything V2 preview.'}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
