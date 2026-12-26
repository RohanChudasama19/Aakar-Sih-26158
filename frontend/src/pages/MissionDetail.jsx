import React, { useState, useEffect } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { Activity, Box, Download, FileText, CheckCircle, AlertTriangle, XCircle, ArrowLeft, RotateCcw, Ban } from 'lucide-react';
import styles from './MissionDetail.module.css';
import { fetchJob, cancelJob, retryJob } from '../api/jobs';

function getStatusDetails(job) {
  if (job.status === 'completed' || job.status === 'completed_with_limitations') {
    if (job.status === 'completed_with_limitations' || job.report?.mesh?.surface_quality === 'FRAGMENTED_SURFACE' || job.report?.warnings?.length > 0) return { label: 'DEGRADED', icon: AlertTriangle, color: 'var(--color-warning)' };
    return { label: 'COMPLETE', icon: CheckCircle, color: 'var(--color-success)' };
  }
  if (job.status === 'failed') return { label: 'FAILED', icon: XCircle, color: 'var(--color-danger)' };
  if (job.status === 'RECONSTRUCTION_BLOCKED') return { label: 'BLOCKED', icon: XCircle, color: 'var(--color-danger)' };
  if (job.status === 'queued') {
    if (job.stage === 'validating') return { label: 'VALIDATING', icon: Activity, color: 'var(--text-secondary)' };
    if (job.stage) return { label: 'QUEUED', icon: Activity, color: 'var(--text-secondary)' };
    return { label: 'CREATED', icon: Activity, color: 'var(--text-secondary)' };
  }
  if (job.status === 'running') return { label: 'PROCESSING', icon: Activity, color: 'var(--accent-primary)' };
  return { label: job.status.toUpperCase(), icon: Activity, color: 'var(--text-secondary)' };
}

export default function MissionDetail() {
  const { jobId } = useParams();
  const navigate = useNavigate();
  const [job, setJob] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  
  // SSE Processing State
  const [liveStatus, setLiveStatus] = useState(null);
  const [liveStage, setLiveStage] = useState(null);
  const [liveProgress, setLiveProgress] = useState(0);
  const [liveMessage, setLiveMessage] = useState('');
  const [actionBusy, setActionBusy] = useState(false);
  const [previewInfo, setPreviewInfo] = useState(null);

  useEffect(() => {
    loadJob();
    // Setup SSE (backend endpoint is /api/jobs/{jid}/events)
    const es = new EventSource(`/api/jobs/${jobId}/events`);
    es.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data);
        if (data.status) setLiveStatus(data.status);
        if (data.stage) setLiveStage(data.stage);
        if (data.progress !== undefined) setLiveProgress(data.progress);
        if (data.message) setLiveMessage(data.message);
        
        if (['completed', 'failed', 'cancelled', 'RECONSTRUCTION_BLOCKED'].includes(data.status)) {
          es.close();
          loadJob(); // refresh final state
        }
      } catch (err) {}
    };
    es.onerror = () => {
      es.close();
    };

    return () => {
      es.close();
    };
  }, [jobId]);

  useEffect(() => {
    let active = true;
    const checkPreview = async () => {
      try {
        const res = await fetch(`/api/jobs/${jobId}/preview`);
        if (res.ok) {
          const data = await res.json();
          if (active && data?.ready) setPreviewInfo(data);
        }
      } catch (err) {}
    };
    const effectiveProgress = Number(liveProgress || job?.progress || 0);
    if (job && (effectiveProgress >= 40 || ['completed', 'completed_with_limitations'].includes(liveStatus || job.status))) {
      checkPreview();
    }
    return () => {
      active = false;
    };
  }, [jobId, job, liveProgress, liveStatus]);

  const loadJob = async () => {
    try {
      setLoading(true);
      const data = await fetchJob(jobId);
      setJob(data);
      setLiveStatus(data.status);
      setLiveStage(data.stage);
      setLiveProgress(data.progress || 0);
      setLiveMessage(data.message || '');
    } catch (err) {
      setError(err.message || 'Error loading mission');
    } finally {
      setLoading(false);
    }
  };

  if (loading) return <div className={styles.emptyState}>Loading mission details...</div>;
  if (error || !job) return <div className={styles.emptyState}>{error || 'Mission not found'}</div>;

  const currentJobState = {
    ...job, 
    status: liveStatus || job.status,
    stage: liveStage || job.stage,
    progress: liveProgress || job.progress,
    message: liveMessage || job.message
  };

  const statusInfo = getStatusDetails(currentJobState);
  const StatusIcon = statusInfo.icon;
  const isImported = job.report?._provenance === 'IMPORTED_FRAME_BASED_RECONSTRUCTION' || job.project_id === 'default-legacy-project';
  const rawProgress = Number(currentJobState.progress ?? 0);
  const progressPct = Math.min(100, Math.max(0, Math.round(rawProgress > 0 && rawProgress <= 1 && currentJobState.stage === null ? rawProgress * 100 : rawProgress)));

  const handleCancel = async () => {
    setActionBusy(true);
    try {
      const res = await cancelJob(job.id);
      setLiveStatus(res.status || 'cancelling');
      setLiveMessage(res.message || 'Cancellation requested...');
      await loadJob();
    } catch (err) {
      setError(err.message || 'Failed to cancel job');
    } finally {
      setActionBusy(false);
    }
  };

  const handleRetry = async () => {
    setActionBusy(true);
    try {
      await retryJob(job.id);
      await loadJob();
    } catch (err) {
      setError(err.message || 'Failed to retry job');
    } finally {
      setActionBusy(false);
    }
  };

  return (
    <div className={styles.container}>
      <button className={styles.backBtn} onClick={() => navigate(`/projects/${job.project_id || ''}`)}>
        <ArrowLeft size={16} /> Back to Project
      </button>

      <div className={styles.header}>
        <div className={styles.headerTitle}>
          <h1>{job.name}</h1>
          <span className={styles.statusBadge} style={{ color: statusInfo.color, borderColor: statusInfo.color }}>
            <StatusIcon size={14} /> {statusInfo.label}
          </span>
          {isImported && <span className={styles.badgeImported}>Imported Mission</span>}
        </div>
        <p className={styles.idLabel}>ID: {job.id}</p>
      </div>

      <div className={styles.grid}>
        <div className={styles.mainCol}>
          
          <div className={styles.card}>
            <h3>Overview</h3>
            <div className={styles.metaGrid}>
              <div>
                <label>Created</label>
                <div>{new Date(job.created * 1000).toLocaleString()}</div>
              </div>
              <div>
                <label>Processing Profile</label>
                <div>{job.options?.engine?.toUpperCase() || 'UNKNOWN'}</div>
              </div>
              <div>
                <label>System Message</label>
                <div style={{ color: 'var(--text-secondary)' }}>{currentJobState.message}</div>
              </div>
              <div>
                <label>Provenance</label>
                <div>{job.report?._provenance || 'AAKAR Worker pipeline'}</div>
              </div>
            </div>
          </div>

          {(statusInfo.label === 'PROCESSING' || statusInfo.label === 'QUEUED' || statusInfo.label === 'VALIDATING' || statusInfo.label === 'CREATED' || statusInfo.label === 'CANCELLING') && (
            <div className={styles.card}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' }}>
                <h3 style={{ margin: 0 }}>Processing Monitor</h3>
                {currentJobState.status !== 'cancelling' && (
                  <button
                    type="button"
                    onClick={handleCancel}
                    disabled={actionBusy}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '6px',
                      padding: '6px 12px',
                      borderRadius: '6px',
                      border: '1px solid rgba(239, 68, 68, 0.5)',
                      background: 'rgba(239, 68, 68, 0.12)',
                      color: '#ef4444',
                      cursor: actionBusy ? 'not-allowed' : 'pointer',
                      fontSize: '13px',
                      fontWeight: 600,
                    }}
                  >
                    <Ban size={14} /> {actionBusy ? 'Cancelling...' : 'Cancel Mission'}
                  </button>
                )}
              </div>
              <div className={styles.progressBar}>
                <div className={styles.progressFill} style={{ width: `${progressPct}%` }}></div>
              </div>
              <div className={styles.progressDetails}>
                <span>Stage: {currentJobState.stage || 'Waiting...'}</span>
                <span>{progressPct}%</span>
              </div>
              <p className={styles.logText}>&gt; {currentJobState.message}</p>
            </div>
          )}

          {previewInfo?.ready && (
            <div className={styles.card}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
                <div>
                  <h3 style={{ margin: '0 0 4px 0' }}>Fast Preview Ready</h3>
                  <p style={{ margin: 0, color: 'var(--text-secondary)', fontSize: '13px' }}>
                    {Number(previewInfo.point_count || 0).toLocaleString()} sparse pts • {previewInfo.camera_count || 0} cams •{' '}
                    {previewInfo.elapsed_sec}s
                    {previewInfo.leveled_z_up ? ' • +Z Up' : ''}
                  </p>
                </div>
                <a
                  href={previewInfo.sparse_preview_url}
                  download="sparse_preview.ply"
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '6px',
                    padding: '8px 14px',
                    borderRadius: '6px',
                    background: 'var(--accent-primary)',
                    color: 'white',
                    textDecoration: 'none',
                    fontSize: '13px',
                    fontWeight: 600,
                  }}
                >
                  <Download size={14} /> Download Sparse Preview (.PLY)
                </a>
              </div>
            </div>
          )}

          {(statusInfo.label === 'FAILED' || statusInfo.label === 'CANCELLED') && (
            <div className={`${styles.card} ${styles.errorCard}`}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' }}>
                <h3 style={{ margin: 0 }}>{statusInfo.label === 'CANCELLED' ? 'Mission Cancelled' : 'Mission Failed'}</h3>
                <button
                  type="button"
                  onClick={handleRetry}
                  disabled={actionBusy}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '6px',
                    padding: '6px 12px',
                    borderRadius: '6px',
                    border: '1px solid var(--border-color)',
                    background: 'var(--bg-secondary)',
                    color: 'var(--text-primary)',
                    cursor: actionBusy ? 'not-allowed' : 'pointer',
                    fontSize: '13px',
                    fontWeight: 600,
                  }}
                >
                  <RotateCcw size={14} /> {actionBusy ? 'Retrying...' : 'Retry Mission'}
                </button>
              </div>
              <p><strong>Stage:</strong> {currentJobState.stage || 'Unknown'}</p>
              <p><strong>Diagnostic:</strong> {currentJobState.message || 'No diagnostic message available.'}</p>
              <div className={styles.helpBox}>
                Check your input files for corruption or ensure the selected engine is supported by your hardware.
              </div>
            </div>
          )}

          {statusInfo.label === 'BLOCKED' && (
            <div className={`${styles.card} ${styles.errorCard}`}>
              <h3>Reconstruction Blocked</h3>
              <p><strong>Reason:</strong> {currentJobState.message}</p>
              <p><strong>Readiness Score:</strong> {job.readiness_score}</p>
            </div>
          )}

          {(statusInfo.label === 'COMPLETE' || statusInfo.label === 'DEGRADED') && (
            <div className={styles.card}>
              <h3>Artifacts & Tools</h3>
              <div className={styles.toolsGrid}>
                <button className={styles.toolBtn} onClick={() => navigate(`/workspace/${job.id}`)}>
                  <Box size={24} /> 3D Workspace
                </button>
                <button className={styles.toolBtn} onClick={() => navigate(`/quality/${job.id}`)}>
                  <Activity size={24} /> Quality Intel
                </button>
                <button className={styles.toolBtn} onClick={() => navigate(`/exports/${job.id}`)}>
                  <Download size={24} /> Exports
                </button>
              </div>
              {statusInfo.label === 'DEGRADED' && (
                <div className={styles.warningBox}>
                  <AlertTriangle size={16} />
                  <span>This mission completed with warnings. Artifacts may be degraded. Check Quality Intel.</span>
                </div>
              )}
            </div>
          )}

        </div>
        
        <div className={styles.sideCol}>
          <div className={styles.card}>
            <h3>Input Files</h3>
            <ul className={styles.fileList}>
              <li><FileText size={14}/> Original Video</li>
              <li><FileText size={14}/> GPS Telemetry</li>
              <li><FileText size={14}/> Flight Metadata</li>
            </ul>
          </div>
          
          {(statusInfo.label === 'COMPLETE' || statusInfo.label === 'DEGRADED') && job.report?.stages && (
            <div className={styles.card}>
              <h3>Execution Timings</h3>
              <ul className={styles.timingList}>
                {Object.entries(job.report.stages).map(([stage, info]) => (
                  <li key={stage}>
                    <span>Stage {stage}</span>
                    <span>{Math.round(info.elapsed_sec)}s</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
