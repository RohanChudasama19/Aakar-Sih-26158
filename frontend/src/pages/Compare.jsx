import React, { useEffect, useRef, useState } from 'react';
import { Columns2, Link2, RotateCcw } from 'lucide-react';
import { createViewer } from '../viewer/viewer.js';
import { fetchJobs, fetchJob } from '../api/jobs';
import styles from './Compare.module.css';

const COMPLETED = new Set(['completed', 'completed_with_limitations', 'degraded']);

export default function Compare() {
  const [jobs, setJobs] = useState([]);
  const [leftId, setLeftId] = useState('');
  const [rightId, setRightId] = useState('');
  const [leftJob, setLeftJob] = useState(null);
  const [rightJob, setRightJob] = useState(null);
  const [syncCam, setSyncCam] = useState(true);
  const [layer, setLayer] = useState('textured');

  const leftRef = useRef(null);
  const rightRef = useRef(null);
  const leftViewerRef = useRef(null);
  const rightViewerRef = useRef(null);
  const syncRef = useRef(true);
  syncRef.current = syncCam;

  useEffect(() => {
    fetchJobs()
      .then((list) => {
        const usable = (list || []).filter((j) => COMPLETED.has(j.status));
        setJobs(usable);
        const v1 = usable.find((j) => j.id === 'neighborhood-single-pass-1080p');
        const v3 = usable.find((j) => j.id === 'neighborhood-single-pass-v3-clean');
        if (v1 && v3) {
          setLeftId(v1.id);
          setRightId(v3.id);
        } else if (usable.length >= 2) {
          setLeftId(usable[0].id);
          setRightId(usable[1].id);
        } else if (usable.length === 1) {
          setLeftId(usable[0].id);
          setRightId(usable[0].id);
        }
      })
      .catch(console.error);
  }, []);

  useEffect(() => {
    if (!leftId || !leftRef.current) return;
    let dead = false;
    let unsub = null;
    fetchJob(leftId).then((job) => {
      if (dead || !leftRef.current) return;
      setLeftJob(job);
      const metric = (job.report?.metric_state || 'RELATIVE') !== 'RELATIVE';
      createViewer(leftRef.current, job.id, job.representations || {}, metric, {}).then((v) => {
        if (dead) { v.dispose(); return; }
        leftViewerRef.current = v;
        v.loadMode(layer);
        unsub = v.onCameraChange((pose) => {
          if (syncRef.current && rightViewerRef.current) {
            rightViewerRef.current.setCameraPose(pose.position, pose.target, false);
          }
        });
      }).catch(console.error);
    }).catch(console.error);
    return () => {
      dead = true;
      if (unsub) unsub();
      if (leftViewerRef.current) { leftViewerRef.current.dispose(); leftViewerRef.current = null; }
    };
  }, [leftId]);

  useEffect(() => {
    if (!rightId || !rightRef.current) return;
    let dead = false;
    let unsub = null;
    fetchJob(rightId).then((job) => {
      if (dead || !rightRef.current) return;
      setRightJob(job);
      const metric = (job.report?.metric_state || 'RELATIVE') !== 'RELATIVE';
      createViewer(rightRef.current, job.id, job.representations || {}, metric, {}).then((v) => {
        if (dead) { v.dispose(); return; }
        rightViewerRef.current = v;
        v.loadMode(layer);
        unsub = v.onCameraChange((pose) => {
          if (syncRef.current && leftViewerRef.current) {
            leftViewerRef.current.setCameraPose(pose.position, pose.target, false);
          }
        });
      }).catch(console.error);
    }).catch(console.error);
    return () => {
      dead = true;
      if (unsub) unsub();
      if (rightViewerRef.current) { rightViewerRef.current.dispose(); rightViewerRef.current = null; }
    };
  }, [rightId]);

  useEffect(() => {
    if (leftViewerRef.current) leftViewerRef.current.loadMode(layer);
    if (rightViewerRef.current) rightViewerRef.current.loadMode(layer);
  }, [layer]);

  const handleResetBoth = () => {
    leftViewerRef.current?.resetView?.();
    rightViewerRef.current?.resetView?.();
  };

  return (
    <div className={styles.page}>
      <div className={styles.toolbar}>
        <div className={styles.titleGroup}>
          <Columns2 size={18} color="var(--accent-primary)" />
          <span>Mission Compare</span>
        </div>
        <div className={styles.controls}>
          <select className={styles.select} value={layer} onChange={(e) => setLayer(e.target.value)} aria-label="Shared layer">
            <option value="textured">Textured Mesh</option>
            <option value="mesh">Solid Mesh</option>
            <option value="dense">Dense Cloud</option>
          </select>
          <button
            type="button"
            className={`${styles.btn} ${syncCam ? styles.btnActive : ''}`}
            onClick={() => setSyncCam((s) => !s)}
          >
            <Link2 size={14} /> {syncCam ? 'Sync Cameras: ON' : 'Sync Cameras: OFF'}
          </button>
          <button type="button" className={styles.btn} onClick={handleResetBoth}>
            <RotateCcw size={14} /> Reset Views
          </button>
        </div>
      </div>

      <div className={styles.grid}>
        <div className={styles.pane}>
          <div className={styles.paneHeader}>
            <select className={styles.select} value={leftId} onChange={(e) => setLeftId(e.target.value)} aria-label="Left mission">
              {jobs.map((j) => <option key={j.id} value={j.id}>{j.name}</option>)}
            </select>
            <span className={styles.paneBadge}>{leftJob?.report?.mesh?.method || leftJob?.report?.metric_state || 'LEFT'}</span>
          </div>
          <div ref={leftRef} className={styles.canvasHost} />
        </div>

        <div className={styles.pane}>
          <div className={styles.paneHeader}>
            <select className={styles.select} value={rightId} onChange={(e) => setRightId(e.target.value)} aria-label="Right mission">
              {jobs.map((j) => <option key={j.id} value={j.id}>{j.name}</option>)}
            </select>
            <span className={styles.paneBadge}>{rightJob?.report?.mesh?.method || rightJob?.report?.metric_state || 'RIGHT'}</span>
          </div>
          <div ref={rightRef} className={styles.canvasHost} />
        </div>
      </div>
    </div>
  );
}
