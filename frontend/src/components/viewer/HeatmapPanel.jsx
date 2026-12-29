import React, { useState, useEffect } from 'react';
import { getColormapColor, getColorScaleForMetric } from '../../utils/colormaps';
import styles from './HeatmapPanel.module.css';

const METRICS = [
  { id: 'ORIGINAL', label: 'Original Texture' },
  { id: 'POINT_DENSITY', label: 'Point Density' },
  { id: 'SURFACE_SUPPORT', label: 'Surface Support' },
  { id: 'POTENTIAL_CAMERA_VISIBILITY', label: 'Potential Camera Visibility' },
  { id: 'RECONSTRUCTION_RISK', label: 'Reconstruction Risk' },
  { id: 'GEOMETRIC_ERROR', label: 'Geometric Error' }
];

export const HeatmapPanel = ({ missionId, viewer, onInspectModeChange, clickedFaceIndex, measureCard, toolsPanel }) => {
  const [activeMetric, setActiveMetric] = useState('ORIGINAL');
  const [opacity, setOpacity] = useState(0.8);
  const [splitEnabled, setSplitEnabled] = useState(false);
  const [splitPos, setSplitPos] = useState(0.5);
  const [loading, setLoading] = useState(false);
  const [metadata, setMetadata] = useState(null);
  const [errorMsg, setErrorMsg] = useState(null);
  const [inspectData, setInspectData] = useState(null);
  
  // Cache for loaded values
  const [cache, setCache] = useState({});
  const [allMetadata, setAllMetadata] = useState({});

  useEffect(() => {
    async function fetchAll() {
      const results = {};
      for (const m of METRICS) {
        if (m.id === 'ORIGINAL') continue;
        try {
          const res = await fetch(`/api/jobs/${missionId}/heatmaps/${m.id}/metadata`);
          if (res.ok) {
            results[m.id] = await res.json();
          }
        } catch(e) {}
      }
      setAllMetadata(results);
    }
    fetchAll();
  }, [missionId]);

  useEffect(() => {
    if (viewer) {
      viewer.setHeatmapOpacity(activeMetric === 'ORIGINAL' ? 0.0 : opacity);
    }
  }, [opacity, viewer, activeMetric]);

  useEffect(() => {
    if (viewer && viewer.setHeatmapSplit) {
      viewer.setHeatmapSplit(activeMetric !== 'ORIGINAL' && splitEnabled ? splitPos : -1.0);
    }
  }, [splitEnabled, splitPos, viewer, activeMetric]);

  useEffect(() => {
    async function loadHeatmap() {
      if (!viewer) return;
      setErrorMsg(null);
      
      if (activeMetric === 'ORIGINAL') {
        viewer.applyHeatmapColors(null); // Clear heatmap
        setMetadata(null);
        setInspectData(null);
        return;
      }

      setLoading(true);
      try {
        let meta = allMetadata[activeMetric];
        if (!meta) {
            const metaRes = await fetch(`/api/jobs/${missionId}/heatmaps/${activeMetric}/metadata`);
            if (!metaRes.ok) {
              throw new Error(metaRes.status === 404 ? 'Artifact not found' : 'Failed to fetch metadata');
            }
            meta = await metaRes.json();
        }
        
        if (meta.status === 'NOT_VERIFIED' || meta.status === 'UNAVAILABLE') {
          viewer.applyHeatmapColors(null);
          setMetadata(meta);
          setLoading(false);
          return;
        }
        setAllMetadata(prev => ({ ...prev, [activeMetric]: meta }));

        let values = cache[activeMetric];
        if (!values) {
          const binRes = await fetch(`/api/jobs/${missionId}/heatmaps/${activeMetric}`);
          if (!binRes.ok) throw new Error('Failed to fetch binary array');
          const buf = await binRes.arrayBuffer();
          values = new Float32Array(buf);
          setCache(prev => ({ ...prev, [activeMetric]: values }));
        }

        const scale = getColorScaleForMetric(activeMetric);
        const pmin = meta.min;
        const pmax = meta.max;
        
        // Generate vertex colors (3 vertices per face)
        const colors = new Float32Array(meta.num_faces * 3 * 3);
        for (let i = 0; i < meta.num_faces; i++) {
            const v = values[i];
            const rgb = getColormapColor(v, pmin, pmax, scale.invert);
            // v0
            colors[i*9 + 0] = rgb[0]; colors[i*9 + 1] = rgb[1]; colors[i*9 + 2] = rgb[2];
            // v1
            colors[i*9 + 3] = rgb[0]; colors[i*9 + 4] = rgb[1]; colors[i*9 + 5] = rgb[2];
            // v2
            colors[i*9 + 6] = rgb[0]; colors[i*9 + 7] = rgb[1]; colors[i*9 + 8] = rgb[2];
        }

        console.log("Calling applyHeatmapColors with colors:", !!colors);
        viewer.applyHeatmapColors(colors);
        viewer.setHeatmapOpacity(opacity);
        if (viewer.setHeatmapSplit) viewer.setHeatmapSplit(splitEnabled ? splitPos : -1.0);
        setMetadata(meta);
      } catch (err) {
        setErrorMsg(err.message);
        viewer.applyHeatmapColors(null);
        setMetadata(null);
      }
      setLoading(false);
    }
    
    loadHeatmap();
  }, [activeMetric, missionId, viewer]);
  
  useEffect(() => {
     if (clickedFaceIndex !== null && clickedFaceIndex !== undefined && metadata && cache[activeMetric]) {
         const val = cache[activeMetric][clickedFaceIndex];
         setInspectData({
             faceIndex: clickedFaceIndex,
             value: val,
             units: metadata.metric_units,
             status: isNaN(val) ? 'UNKNOWN' : 'VALID'
         });
     } else {
         setInspectData(null);
     }
  }, [clickedFaceIndex, metadata, cache, activeMetric]);

  const [isCollapsed, setIsCollapsed] = useState(false);
  return (
    <div className={`${styles.panel} ${isCollapsed ? styles.panelCollapsed : ''}`}>
      <div className={styles.header}>
        {!isCollapsed && <h3 className={styles.title}>Scientific Intelligence</h3>}
        <button
          onClick={() => setIsCollapsed(!isCollapsed)}
          className={styles.collapseBtn}
          title={isCollapsed ? 'Expand Panel' : 'Collapse Panel'}
        >
          {isCollapsed ? '<' : '>'}
        </button>
      </div>

      {!isCollapsed && (
        <div className={styles.content}>
          <div className={styles.metricList}>
            {METRICS.map(m => {
              const meta = allMetadata[m.id];
              const isInvalid = meta && (meta.status === 'NOT_VERIFIED' || meta.status === 'UNAVAILABLE');
              const cls = [
                styles.metricBtn,
                activeMetric === m.id ? styles.metricBtnActive : '',
                isInvalid ? styles.metricBtnDisabled : '',
              ].filter(Boolean).join(' ');
              return (
                <button
                  key={m.id}
                  onClick={() => { if (!isInvalid) setActiveMetric(m.id); }}
                  disabled={isInvalid}
                  className={cls}
                >
                  {m.label} {isInvalid && '(Unavailable)'}
                </button>
              );
            })}
          </div>

          {loading && <div className={styles.loadingText}>Loading artifact...</div>}

          {errorMsg && <div className={styles.errorBox}>{errorMsg}</div>}

          {metadata && !loading && (
            <div className={styles.metaCard}>
              {metadata.status === 'NOT_VERIFIED' || metadata.status === 'UNAVAILABLE' ? (
                <div style={{ color: 'var(--color-danger)' }}>
                  <strong>{metadata.status}</strong><br />
                  {metadata.scientific_limitations}
                </div>
              ) : (
                <>
                  <div className={styles.metaRow}><span>Units</span><strong>{metadata.metric_units}</strong></div>
                  <div className={styles.metaRow}><span>Scale</span><strong>{metadata.coordinate_state}</strong></div>
                  <div className={styles.metaRow}><span>Valid Faces</span><strong>{metadata.valid_count} / {metadata.num_faces}</strong></div>

                  <div className={styles.statsDivider}>
                    <span>Min: {metadata.min.toFixed(4)}</span>
                    <span>Med: {metadata.median.toFixed(4)}</span>
                    <span>Max: {metadata.max.toFixed(4)}</span>
                  </div>
                  <div className={styles.spectrumBar} />

                  <div className={styles.controlGroup}>
                    <label className={styles.controlLabel}>
                      <span>Opacity ({Math.round(opacity * 100)}%)</span>
                      <input
                        type="range" min="0" max="1" step="0.05"
                        value={opacity}
                        onChange={e => setOpacity(parseFloat(e.target.value))}
                        className={styles.rangeInput}
                        style={{ width: '56%' }}
                      />
                    </label>
                    <label className={styles.controlLabel}>
                      <span>
                        <input
                          type="checkbox"
                          checked={splitEnabled}
                          onChange={e => setSplitEnabled(e.target.checked)}
                          style={{ marginRight: 6, accentColor: 'var(--accent-primary)' }}
                        />
                        Compare Split
                      </span>
                      {splitEnabled && <span>{Math.round(splitPos * 100)}%</span>}
                    </label>
                    {splitEnabled && (
                      <input
                        type="range"
                        min="0.05"
                        max="0.95"
                        step="0.01"
                        value={splitPos}
                        onChange={e => setSplitPos(parseFloat(e.target.value))}
                        className={styles.rangeInput}
                        style={{ width: '100%' }}
                      />
                    )}
                  </div>

                  <div className={styles.downloadRow}>
                    <a href={`/api/jobs/${missionId}/heatmaps/${activeMetric}`} download className={styles.downloadLink}>↓ Data</a>
                    <a href={`/api/jobs/${missionId}/heatmaps/${activeMetric}/metadata`} download className={styles.downloadLink}>↓ Metadata</a>
                  </div>
                </>
              )}
            </div>
          )}

          {inspectData && activeMetric !== 'ORIGINAL' && (
            <div className={styles.inspectCard}>
              <strong>Face ID:</strong> {inspectData.faceIndex}<br />
              <strong>Value:</strong> {inspectData.value !== undefined ? inspectData.value.toFixed(6) : 'N/A'}<br />
              <strong>Status:</strong> {inspectData.status}
            </div>
          )}

          {measureCard && <div className={styles.measureWrap}>{measureCard}</div>}
          {toolsPanel}
        </div>
      )}
    </div>
  );
};
