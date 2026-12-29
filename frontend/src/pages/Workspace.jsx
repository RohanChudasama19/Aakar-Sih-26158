import React, { useState, useEffect, useCallback } from 'react';
import { useParams } from 'react-router-dom';
import { 
  Ruler, Navigation, SplitSquareVertical, Navigation2, Square, X,
  MapPin, Layers, Share2, Expand, Shrink, LocateFixed, PersonStanding, 
  Plane, ChevronUp, ChevronDown, ChevronLeft, ChevronRight,
  Gauge, Orbit, Crosshair, Box, BoxSelect, Tag, Compass, Trash2, Route, TrendingUp, Cuboid
} from 'lucide-react';
import { AAKARViewer } from '../components/viewer/AAKARViewer';
import FlightPathHUD from '../components/viewer/FlightPathHUD';
import TrajectoryMinimap from '../components/viewer/TrajectoryMinimap';
import WorkspaceToolsPanel from '../components/viewer/WorkspaceToolsPanel';
import { computeMeasurement } from '../utils/measurements';
import { computeStructureHeightAndVolume } from '../utils/elevationProfile';
import styles from './Workspace.module.css';
import { fetchJob } from '../api/jobs';

const ANALYSIS_TOOLS = new Set(['distance', 'horizontal', 'vertical', 'angle', 'xyz', 'area', 'profile', 'volume']);

function ElevationProfileChart({ profile, unit }) {
  if (!profile || !profile.samples || profile.samples.length < 2) {
    return <div style={{ fontSize: '12px', color: '#94a3b8' }}>No surface elevation hits along segment.</div>;
  }
  const W = 260;
  const H = 96;
  const pad = 8;
  const dSpan = Math.max(1e-6, profile.totalHorizontal);
  const zSpan = Math.max(1e-6, profile.relief);
  const pts = profile.samples.map(s => {
    const x = pad + (s.d / dSpan) * (W - pad * 2);
    const y = H - pad - ((s.z - profile.minZ) / zSpan) * (H - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const areaPts = `${pad},${H - pad} ${pts.join(' ')} ${W - pad},${H - pad}`;
  return (
    <div style={{ marginTop: '8px' }}>
      <svg width="100%" viewBox={`0 0 ${W} ${H}`} style={{ background: 'rgba(15,23,30,0.65)', borderRadius: '6px', border: '1px solid rgba(148,163,184,0.2)' }}>
        <polygon points={areaPts} fill="rgba(34,211,238,0.18)" />
        <polyline points={pts.join(' ')} fill="none" stroke="#22d3ee" strokeWidth="2" />
      </svg>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', color: '#94a3b8', marginTop: '4px' }}>
        <span>Min: {profile.minZ.toFixed(2)} {unit}</span>
        <span>Relief: {profile.relief.toFixed(2)} {unit}</span>
        <span>Max: {profile.maxZ.toFixed(2)} {unit}</span>
      </div>
    </div>
  );
}

const Workspace = () => {
  const { jobId } = useParams();
  const [activeTool, setActiveTool] = useState('ORBIT');
  const [activeLayer, setActiveLayer] = useState('textured');
  const [mission, setMission] = useState(null);
  const [loading, setLoading] = useState(true);
  const [speed, setSpeed] = useState(1.0);
  const [showNav, setShowNav] = useState(false);
  const [wireframe, setWireframe] = useState(false);
  const [measureResult, setMeasureResult] = useState(null);
  const [flightState, setFlightState] = useState(null);
  const [elevationProfile, setElevationProfile] = useState(null);
  const [volumeEstimate, setVolumeEstimate] = useState(null);
  const [viewerInstance, setViewerInstance] = useState(null);
  const [pins, setPins] = useState([]);
  const [pendingPin, setPendingPin] = useState(null);
  const [depthStatus, setDepthStatus] = useState(null);
  const [depthVisible, setDepthVisible] = useState(false);

  const metric = mission?.report?.metric_state || 'RELATIVE';
  const metricSafe = metric !== 'RELATIVE';

  const handleMeasureUpdate = useCallback((points, mode, result) => {
    if (!mode || mode === 'orbit') {
      setMeasureResult(null);
      setElevationProfile(null);
      setVolumeEstimate(null);
      return;
    }
    const computed = result || computeMeasurement(points, mode, metricSafe);
    setMeasureResult(computed);
    if (mode === 'profile' && computed.count >= 2 && window.getElevationProfile) {
      const n = computed.points.length;
      setElevationProfile(window.getElevationProfile(computed.points[n - 2], computed.points[n - 1], 48));
    } else if (mode !== 'profile') {
      setElevationProfile(null);
    }
    if (mode === 'volume' && computed.count >= 2) {
      setVolumeEstimate(computeStructureHeightAndVolume(computed.points));
    } else if (mode !== 'volume') {
      setVolumeEstimate(null);
    }
  }, [metricSafe]);

  const handleClearMeasure = () => {
    if (window.clearViewerMeasure) window.clearViewerMeasure();
    setMeasureResult(null);
    setElevationProfile(null);
    setVolumeEstimate(null);
  };

  useEffect(() => {
    const loadMission = async () => {
      if (!jobId || jobId === 'undefined' || jobId === 'null') { setLoading(false); return; }
      try {
        const data = await fetchJob(jobId);
        setMission(data);
      } catch (error) {
        console.error("Error fetching workspace data:", error);
      } finally {
        setLoading(false);
      }
    };

    loadMission();
  }, [jobId]);

  const handleToggleFlightPath = useCallback(async () => {
    if (!window.toggleFlightPath) return;
    try {
      const next = await window.toggleFlightPath();
      setFlightState(next);
    } catch (err) {
      console.error('Flight path overlay error:', err);
    }
  }, []);

  const handleFlightPlayPause = useCallback(() => {
    if (!window.setFlightPathPlaying) return;
    setFlightState((prev) => (prev ? window.setFlightPathPlaying(!prev.playing) : prev));
  }, []);

  const handleFlightReset = useCallback(() => {
    if (!window.resetFlightPath) return;
    setFlightState(window.resetFlightPath());
  }, []);

  const handleFlightScrub = useCallback((t01) => {
    if (!window.setFlightPathProgress) return;
    setFlightState(window.setFlightPathProgress(t01));
  }, []);

  const handleFlightSpeed = useCallback((mult) => {
    if (!window.setFlightPathSpeed) return;
    setFlightState(window.setFlightPathSpeed(mult));
  }, []);

  const handleFlightOptions = useCallback((opts) => {
    if (!window.setFlightPathOptions) return;
    setFlightState(window.setFlightPathOptions(opts));
  }, []);

  const handleFlightUpdate = useCallback((next) => {
    setFlightState(next);
  }, []);

  const handlePinPick = useCallback((pt) => {
    setPendingPin(pt);
    setActiveTool('ORBIT');
  }, []);

  const handleCreatePin = useCallback(async (payload) => {
    if (!jobId) return;
    const res = await fetch(`/api/jobs/${jobId}/annotations`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      const created = await res.json();
      setPins((prev) => [...prev, created]);
      setPendingPin(null);
    }
  }, [jobId]);

  const handleDeletePin = useCallback(async (annId) => {
    if (!jobId) return;
    const res = await fetch(`/api/jobs/${jobId}/annotations/${annId}`, { method: 'DELETE' });
    if (res.ok) {
      setPins((prev) => prev.filter((p) => p.id !== annId));
    }
  }, [jobId]);

  const handleToggleDepth = useCallback(async () => {
    if (!viewerInstance?.toggleInferredDepth || !depthStatus?.file_url) return;
    const res = await viewerInstance.toggleInferredDepth(undefined, depthStatus.file_url);
    setDepthVisible(!!res?.visible);
  }, [viewerInstance, depthStatus]);

  useEffect(() => {
    if (!jobId || jobId === 'undefined' || jobId === 'null') return;
    fetch(`/api/jobs/${jobId}/annotations`)
      .then((r) => (r.ok ? r.json() : []))
      .then((list) => setPins(Array.isArray(list) ? list : []))
      .catch(() => setPins([]));
    fetch(`/api/jobs/${jobId}/depth-preview/status`)
      .then((r) => (r.ok ? r.json() : null))
      .then(setDepthStatus)
      .catch(() => setDepthStatus(null));
  }, [jobId]);

  useEffect(() => {
    if (viewerInstance?.setAnnotations) {
      viewerInstance.setAnnotations(pins);
    }
  }, [viewerInstance, pins]);

  if (loading) return <div className={styles.container} style={{ padding: "24px" }}>Loading...</div>;

  if (!mission) {
    return (
      <div className={styles.container} style={{ padding: "24px", color: "var(--text-primary)" }}>
        <h2>Mission Not Found</h2>
      </div>
    );
  }

  const handleNavPress = (f, r, u) => {
    if (window.setViewerJoystick) window.setViewerJoystick(f, r, u);
  };
  
  const setCamSpeed = (s) => {
    setSpeed(s);
    if (window.setViewerSpeed) window.setViewerSpeed(s);
  };
  
  const resetCam = () => {
    setActiveTool('ORBIT');
    if (window.resetView) window.resetView(); 
  };

  const measureCard = ANALYSIS_TOOLS.has(activeTool) ? (
    <div className={styles.measureOverlay}>
      <div className={styles.measureHeader}>
        <span>
          {activeTool === 'distance' && 'Distance & Angle'}
          {activeTool === 'horizontal' && 'Horizontal & Azimuth'}
          {activeTool === 'vertical' && 'Vertical Difference'}
          {activeTool === 'angle' && 'Angle Measurement'}
          {activeTool === 'xyz' && 'XYZ Coordinates'}
          {activeTool === 'area' && 'Polygon Area'}
          {activeTool === 'profile' && 'Elevation Profile'}
          {activeTool === 'volume' && 'Height & Volume'}
        </span>
        <button onClick={handleClearMeasure} title="Clear">Clear</button>
      </div>
      {!measureResult || measureResult.count === 0 ? (
        <div className={styles.measureHint}>
          {activeTool === 'angle'
            ? 'Click 2 points for slope & bearing, or 3 points for included corner angle.'
            : activeTool === 'area'
              ? 'Click 3+ corners around a surface polygon.'
              : activeTool === 'profile'
                ? 'Click 2 points (A → B) to plot the elevation cross-section profile.'
                : activeTool === 'volume'
                  ? 'Click 2 points for height (ΔZ), or 3+ footprint corners for area & volume.'
                  : 'Click 2 points on the model to measure distance and angle.'}
        </div>
      ) : measureResult.count === 1 ? (
        <div className={styles.measureRows}>
          <div className={styles.measureRow}>
            <span>P1 ({measureResult.unit})</span>
            <strong>
              {measureResult.points[0].x.toFixed(2)}, {measureResult.points[0].y.toFixed(2)}, {measureResult.points[0].z.toFixed(2)}
            </strong>
          </div>
          <div className={styles.measureHint}>Click a second point to compute distance & angle.</div>
        </div>
      ) : (
        <div className={styles.measureRows}>
          {measureResult.lastSegment && (
            <>
              <div className={styles.measureRow}>
                <span>3D Distance</span>
                <strong>{measureResult.lastSegment.distance3d.toFixed(2)} {measureResult.unit}</strong>
              </div>
              <div className={styles.measureRow}>
                <span>Horizontal</span>
                <strong>{measureResult.lastSegment.horizontal.toFixed(2)} {measureResult.unit}</strong>
              </div>
              <div className={styles.measureRow}>
                <span>Vertical ΔZ</span>
                <strong>
                  {measureResult.lastSegment.vertical >= 0 ? '+' : ''}
                  {measureResult.lastSegment.vertical.toFixed(2)} {measureResult.unit}
                </strong>
              </div>
              <div className={styles.measureRow}>
                <span>Slope Angle</span>
                <strong>
                  {measureResult.lastSegment.slopeDeg.toFixed(1)}°
                  {measureResult.lastSegment.gradePct !== null
                    ? ` (${measureResult.lastSegment.gradePct.toFixed(1)}%)`
                    : ''}
                </strong>
              </div>
              {measureResult.lastSegment.azimuthDeg !== null && (
                <div className={styles.measureRow}>
                  <span>Bearing / Azimuth</span>
                  <strong>{measureResult.lastSegment.azimuthDeg.toFixed(1)}°</strong>
                </div>
              )}
              <div className={styles.measureRow}>
                <span>ΔX / ΔY / ΔZ</span>
                <strong>
                  {measureResult.lastSegment.dx.toFixed(2)}, {measureResult.lastSegment.dy.toFixed(2)}, {measureResult.lastSegment.dz.toFixed(2)}
                </strong>
              </div>
            </>
          )}
          {measureResult.vertexAngleDeg !== null && (
            <div className={styles.measureRow}>
              <span>3-Point Angle (P{measureResult.count - 1})</span>
              <strong>{measureResult.vertexAngleDeg.toFixed(1)}°</strong>
            </div>
          )}
          {measureResult.count > 2 && activeTool !== 'area' && (
            <div className={styles.measureRow}>
              <span>Total Path (3D)</span>
              <strong>{measureResult.totalDistance3d.toFixed(2)} {measureResult.unit}</strong>
            </div>
          )}
          {activeTool === 'area' && measureResult.count >= 3 && (
            <>
              <div className={styles.measureRow}>
                <span>Area</span>
                <strong>{measureResult.area.toFixed(2)} {measureResult.areaUnit}</strong>
              </div>
              <div className={styles.measureRow}>
                <span>Perimeter</span>
                <strong>{measureResult.perimeter.toFixed(2)} {measureResult.unit}</strong>
              </div>
            </>
          )}
          {activeTool === 'profile' && elevationProfile && (
            <ElevationProfileChart profile={elevationProfile} unit={measureResult.unit} />
          )}
          {activeTool === 'volume' && volumeEstimate?.valid && (
            <>
              <div className={styles.measureRow}>
                <span>Height (ΔZ)</span>
                <strong>{volumeEstimate.height.toFixed(2)} {measureResult.unit}</strong>
              </div>
              {volumeEstimate.footprintArea > 0 && (
                <>
                  <div className={styles.measureRow}>
                    <span>Footprint Area</span>
                    <strong>{volumeEstimate.footprintArea.toFixed(2)} {measureResult.areaUnit}</strong>
                  </div>
                  <div className={styles.measureRow}>
                    <span>Est. Volume</span>
                    <strong>{volumeEstimate.volume.toFixed(2)} {metricSafe ? 'm³' : 'units³'}</strong>
                  </div>
                </>
              )}
            </>
          )}
        </div>
      )}
    </div>
  ) : null;

  return (
    <div className={styles.container}>
      <div className={styles.topBar}>
        <div className={styles.missionInfo}>
          <span className={styles.crumbMuted}>Projects</span>
          <span className={styles.crumbSeparator}>/</span>
          <span className={styles.crumbActive}>{mission.name}</span>
        </div>
        <span className={`${styles.metricPill} ${metricSafe ? styles.metricPillSafe : ''}`}>
          {metricSafe ? 'METRIC (m)' : 'RELATIVE (no GPS)'}
        </span>
      </div>

      <div className={styles.workspaceArea}>
        
        {/* Left Toolbar */}
        <div className={styles.leftToolbar}>
           <div className={styles.toolGroup}>
             <span className={styles.toolGroupLabel}>CAM</span>
             <button className={`${styles.toolBtn} ${activeTool === 'ORBIT' ? styles.active : ''}`} onClick={() => setActiveTool('ORBIT')} title="Orbit"><Orbit size={16} /></button>
             <button className={`${styles.toolBtn} ${activeTool === 'FOCUS' ? styles.active : ''}`} onClick={() => setActiveTool('FOCUS')} title="Focus"><Crosshair size={16} /></button>
             <button className={`${styles.toolBtn} ${activeTool === 'WALK' ? styles.active : ''}`} onClick={() => {setActiveTool('WALK'); setShowNav(true);}} title="Walk"><PersonStanding size={16} /></button>
             <button className={`${styles.toolBtn} ${activeTool === 'FLY' ? styles.active : ''}`} onClick={() => {setActiveTool('FLY'); setShowNav(true);}} title="Fly"><Plane size={16} /></button>
           </div>
           
           <div className={styles.toolGroup}>
             <span className={styles.toolGroupLabel}>TOOLS</span>
             <button className={`${styles.toolBtn} ${activeTool === 'distance' ? styles.active : ''}`} onClick={() => setActiveTool('distance')} title="Distance & Slope Angle"><Ruler size={16} /></button>
             <button className={`${styles.toolBtn} ${activeTool === 'horizontal' ? styles.active : ''}`} onClick={() => setActiveTool('horizontal')} title="Horizontal Distance & Azimuth"><Navigation size={16} /></button>
             <button className={`${styles.toolBtn} ${activeTool === 'vertical' ? styles.active : ''}`} onClick={() => setActiveTool('vertical')} title="Vertical Difference"><SplitSquareVertical size={16} /></button>
             <button className={`${styles.toolBtn} ${activeTool === 'angle' ? styles.active : ''}`} onClick={() => setActiveTool('angle')} title="Angle (2-pt Slope / 3-pt Corner)"><Compass size={16} /></button>
             <button className={`${styles.toolBtn} ${activeTool === 'xyz' ? styles.active : ''}`} onClick={() => setActiveTool('xyz')} title="XYZ Coordinates"><Navigation2 size={16} /></button>
             <button className={`${styles.toolBtn} ${activeTool === 'area' ? styles.active : ''}`} onClick={() => setActiveTool('area')} title="Surface Area"><Square size={16} /></button>
             <button className={`${styles.toolBtn} ${activeTool === 'profile' ? styles.active : ''}`} onClick={() => setActiveTool('profile')} title="Elevation Cross-Section Profile (A→B)"><TrendingUp size={16} /></button>
             <button className={`${styles.toolBtn} ${activeTool === 'volume' ? styles.active : ''}`} onClick={() => setActiveTool('volume')} title="Building Height & Volume Estimate"><Cuboid size={16} /></button>
             {ANALYSIS_TOOLS.has(activeTool) && (
               <button className={styles.toolBtn} onClick={handleClearMeasure} title="Clear Measurements"><Trash2 size={16} /></button>
             )}
           </div>

           <div className={styles.toolGroup}>
             <span className={styles.toolGroupLabel}>SCENE</span>
             <button className={`${styles.toolBtn} ${activeLayer === 'textured' && !wireframe ? styles.active : ''}`} onClick={() => {setActiveLayer('textured'); setWireframe(false); if(window.setWireframe)window.setWireframe(false);}} title="Textured"><Box size={16} /></button>
             <button className={`${styles.toolBtn} ${activeLayer === 'mesh' && !wireframe ? styles.active : ''}`} onClick={() => {setActiveLayer('mesh'); setWireframe(false); if(window.setWireframe)window.setWireframe(false);}} title="Solid Mesh"><Layers size={16} /></button>
             <button className={`${styles.toolBtn} ${wireframe ? styles.active : ''}`} onClick={() => {setWireframe(true); if(window.setWireframe)window.setWireframe(true);}} title="Wireframe"><BoxSelect size={16} /></button>
             <button className={`${styles.toolBtn} ${activeLayer === 'dense' && !wireframe ? styles.active : ''}`} onClick={() => {setActiveLayer('dense'); setWireframe(false); if(window.setWireframe)window.setWireframe(false);}} title="Point Cloud"><MapPin size={16} /></button>
             <button className={`${styles.toolBtn} ${activeLayer === 'sparse' && !wireframe ? styles.active : ''}`} onClick={() => {setActiveLayer('sparse'); setWireframe(false); if(window.setWireframe)window.setWireframe(false);}} title="Sparse Cloud"><Share2 size={16} /></button>
             <button className={`${styles.toolBtn} ${activeLayer === 'semantic' && !wireframe ? styles.active : ''}`} onClick={() => {setActiveLayer('semantic'); setWireframe(false); if(window.setWireframe)window.setWireframe(false);}} title="Semantic"><Tag size={16} /></button>
             <button className={`${styles.toolBtn} ${activeLayer === 'confidence' && !wireframe ? styles.active : ''}`} onClick={() => {setActiveLayer('confidence'); setWireframe(false); if(window.setWireframe)window.setWireframe(false);}} title="Confidence"><Gauge size={16} /></button>
           </div>

           <div className={styles.toolGroup}>
             <span className={styles.toolGroupLabel}>VIEW</span>
             <button className={styles.toolBtn} onClick={() => { if(window.viewerZoom) window.viewerZoom(1); }} title="Zoom In"><Expand size={16} /></button>
             <button className={styles.toolBtn} onClick={() => { if(window.viewerZoom) window.viewerZoom(-1); }} title="Zoom Out"><Shrink size={16} /></button>
             <button className={`${styles.toolBtn} ${flightState?.visible ? styles.active : ''}`} onClick={handleToggleFlightPath} title="Drone Flight Path"><Route size={16} /></button>
             <button className={styles.toolBtn} onClick={() => { resetCam(); }} title="Reset / Fit Model"><LocateFixed size={16} /></button>
           </div>
        </div>

        <div className={styles.viewport}>
          {['completed', 'degraded', 'completed_with_limitations'].includes(mission.status) ? (
            <AAKARViewer 
              mission={mission}
              activeLayer={activeLayer}
              activeTool={activeTool}
              onMeasureUpdate={handleMeasureUpdate}
              measureCard={measureCard}
              onFlightUpdate={handleFlightUpdate}
              onPinPick={handlePinPick}
              onViewerReady={setViewerInstance}
              minimapOverlay={
                <TrajectoryMinimap
                  flightState={flightState}
                  onScrub={handleFlightScrub}
                />
              }
              toolsPanel={
                <WorkspaceToolsPanel
                  mission={mission}
                  viewer={viewerInstance}
                  activeTool={activeTool}
                  onSelectTool={setActiveTool}
                  metricLabel={metricSafe ? 'METRIC (m)' : 'RELATIVE (no GPS)'}
                  pins={pins}
                  pendingPin={pendingPin}
                  onCreatePin={handleCreatePin}
                  onDeletePin={handleDeletePin}
                  onCancelPendingPin={() => setPendingPin(null)}
                  depthStatus={depthStatus}
                  depthVisible={depthVisible}
                  onToggleDepth={handleToggleDepth}
                />
              }
            />
          ) : (
             <div className={styles.viewportMockup}>Processing...</div>
          )}

          {/* Nav Overlay */}
          {showNav && (
            <div className={styles.navOverlay}>
               <div className={styles.navHeader}>
                 <span>Navigation</span>
                 <button onClick={() => {setShowNav(false); setActiveTool('ORBIT');}}><X size={14}/></button>
               </div>
               
               <div className={styles.navSpeed}>
                  <button onClick={() => setCamSpeed(0.5)} className={speed === 0.5 ? styles.active : ''}>Slow</button>
                  <button onClick={() => setCamSpeed(1.0)} className={speed === 1.0 ? styles.active : ''}>Norm</button>
                  <button onClick={() => setCamSpeed(3.0)} className={speed === 3.0 ? styles.active : ''}>Fast</button>
               </div>

               <div className={styles.dpadGroup}>
                 <div className={styles.dpadRow}>
                   <button onPointerDown={()=>handleNavPress(0,0,1)} onPointerUp={()=>handleNavPress(0,0,0)} onPointerLeave={()=>handleNavPress(0,0,0)} title="Ascend">U</button>
                   <button onPointerDown={()=>handleNavPress(1,0,0)} onPointerUp={()=>handleNavPress(0,0,0)} onPointerLeave={()=>handleNavPress(0,0,0)} title="Forward"><ChevronUp/></button>
                   <button onPointerDown={()=>handleNavPress(0,0,-1)} onPointerUp={()=>handleNavPress(0,0,0)} onPointerLeave={()=>handleNavPress(0,0,0)} title="Descend">D</button>
                 </div>
                 <div className={styles.dpadRow}>
                   <button onPointerDown={()=>handleNavPress(0,-1,0)} onPointerUp={()=>handleNavPress(0,0,0)} onPointerLeave={()=>handleNavPress(0,0,0)} title="Left"><ChevronLeft/></button>
                   <button onPointerDown={()=>handleNavPress(-1,0,0)} onPointerUp={()=>handleNavPress(0,0,0)} onPointerLeave={()=>handleNavPress(0,0,0)} title="Backward"><ChevronDown/></button>
                   <button onPointerDown={()=>handleNavPress(0,1,0)} onPointerUp={()=>handleNavPress(0,0,0)} onPointerLeave={()=>handleNavPress(0,0,0)} title="Right"><ChevronRight/></button>
                 </div>
               </div>
            </div>
          )}
        </div>
      </div>

      <FlightPathHUD
        flightState={flightState}
        metricSafe={metricSafe}
        onPlayPause={handleFlightPlayPause}
        onReset={handleFlightReset}
        onScrub={handleFlightScrub}
        onSpeedChange={handleFlightSpeed}
        onOptionsChange={handleFlightOptions}
        onClose={handleToggleFlightPath}
      />
    </div>
  );
};

export default Workspace;
