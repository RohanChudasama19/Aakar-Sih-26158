import React, { useRef, useEffect, useState } from 'react';
import { createViewer } from '../../viewer/viewer.js';
import { HeatmapPanel } from './HeatmapPanel.jsx';

export const AAKARViewer = ({
  mission,
  activeLayer,
  activeTool,
  onMeasureUpdate,
  measureCard,
  onFlightUpdate,
  onPinPick,
  onViewerReady,
  minimapOverlay,
  toolsPanel,
}) => {
  const containerRef = useRef(null);
  const viewerRef = useRef(null);
  const labelRef = useRef(null);
  const onMeasureUpdateRef = useRef(onMeasureUpdate);
  onMeasureUpdateRef.current = onMeasureUpdate;
  const onFlightUpdateRef = useRef(onFlightUpdate);
  onFlightUpdateRef.current = onFlightUpdate;
  const onPinPickRef = useRef(onPinPick);
  onPinPickRef.current = onPinPick;
  const onViewerReadyRef = useRef(onViewerReady);
  onViewerReadyRef.current = onViewerReady;

  const [clickedFaceIndex, setClickedFaceIndex] = useState(null);
  const [viewerState, setViewerState] = useState(null);

  useEffect(() => {
    if (!containerRef.current || !mission) return;

    let isDisposed = false;

    const initViewer = async () => {
      const representations = mission.representations || {};
      const metric = (mission.report?.metric_state || 'RELATIVE') !== 'RELATIVE';

      try {
        const viewer = await createViewer(containerRef.current, mission.id, representations, metric, {
          onMeasureUpdate: (points, mode, result) => {
            if (onMeasureUpdateRef.current) {
              onMeasureUpdateRef.current(points, mode, result);
            }
          },
          onFlightUpdate: (state) => {
            if (onFlightUpdateRef.current) {
              onFlightUpdateRef.current(state);
            }
          },
          onPinPick: (pt) => {
            if (onPinPickRef.current) {
              onPinPickRef.current(pt);
            }
          },
          measureLabel: labelRef.current,
          onCanvasClick: (hit) => {
            if (hit && hit.faceIndex !== undefined) {
              setClickedFaceIndex(hit.faceIndex);
            }
          }
        });
        if (isDisposed) {
          viewer.dispose();
        } else {
          viewerRef.current = viewer;
          setViewerState(viewer);
          if (onViewerReadyRef.current) onViewerReadyRef.current(viewer);
          window.setWireframe = (s) => viewer.wireframe(s);
          window.resetView = () => viewer.resetView();
          window.viewerZoom = (dir) => viewer.zoom(dir);
          window.clearViewerMeasure = () => viewer.clear();
          window.toggleFlightPath = (v) => viewer.toggleFlightPath(v);
          window.setFlightPathPlaying = (p) => viewer.setFlightPathPlaying(p);
          window.resetFlightPath = () => viewer.resetFlightPath();
          window.setFlightPathProgress = (t) => viewer.setFlightPathProgress(t);
          window.setFlightPathSpeed = (s) => viewer.setFlightPathSpeed(s);
          window.setFlightPathOptions = (opts) => viewer.setFlightPathOptions(opts);
          window.getFlightPathState = () => viewer.getFlightPathState();
          window.getElevationProfile = (p1, p2, steps) => viewer.getElevationProfile(p1, p2, steps);
          viewer.loadMode(activeLayer);
          viewer.setMode(activeTool);
        }
      } catch (err) {
        console.error("Viewer initialization error:", err);
      }
    };

    initViewer();

    return () => {
      isDisposed = true;
      delete window.setWireframe;
      delete window.resetView;
      delete window.viewerZoom;
      delete window.clearViewerMeasure;
      delete window.toggleFlightPath;
      delete window.setFlightPathPlaying;
      delete window.resetFlightPath;
      delete window.setFlightPathProgress;
      delete window.setFlightPathSpeed;
      delete window.setFlightPathOptions;
      delete window.getFlightPathState;
      delete window.getElevationProfile;
      delete window.setViewerJoystick;
      delete window.setViewerSpeed;
      if (viewerRef.current) {
        viewerRef.current.dispose();
        viewerRef.current = null;
      }
      if (onViewerReadyRef.current) onViewerReadyRef.current(null);
    };
  }, [mission.id]);

  useEffect(() => {
    if (viewerRef.current) {
      viewerRef.current.loadMode(activeLayer);
    }
  }, [activeLayer]);

  useEffect(() => {
    if (viewerRef.current) {
      viewerRef.current.setMode(activeTool);
    }
  }, [activeTool]);

  return (
    <div style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'row', position: 'relative' }}>
      <div style={{ flex: 1, position: 'relative', minWidth: 0, minHeight: 0, height: '100%' }}>
        <div ref={containerRef} style={{ width: '100%', height: '100%' }}></div>
        <div
          ref={labelRef}
          style={{
            position: 'absolute',
            bottom: '16px',
            left: '16px',
            color: 'white',
            backgroundColor: 'rgba(0,0,0,0.5)',
            padding: '4px 8px',
            borderRadius: '4px',
            fontSize: '12px',
            pointerEvents: 'none'
          }}
        ></div>
        {minimapOverlay}
      </div>
      <HeatmapPanel
        missionId={mission.id}
        viewer={viewerState}
        clickedFaceIndex={clickedFaceIndex}
        measureCard={measureCard}
        toolsPanel={toolsPanel}
      />
    </div>
  );
};
