import React, { useState, useEffect } from 'react';
import { useParams } from 'react-router-dom';
import { Download, CheckCircle, XCircle, AlertCircle, FileArchive, Check, X } from 'lucide-react';
import styles from './Dashboard.module.css'; // Reuse dashboard styles for cards
import { fetchJob } from '../api/jobs';

const Exports = () => {
  const { jobId } = useParams();
  const [mission, setMission] = useState(null);
  const [files, setFiles] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const loadData = async () => {
      if (!jobId || jobId === 'undefined' || jobId === 'null') { setLoading(false); return; }
      try {
        const j = await fetchJob(jobId);
        setMission(j);
        
        if (j.status === 'completed' || j.status === 'completed_with_limitations' || j.status === 'degraded') {
           const res = await fetch('/api/jobs/' + jobId + '/files');
           if (res.ok) {
              const fileList = await res.json();
              setFiles(fileList);
           }
        }
      } catch (error) {
        console.error("Error fetching exports:", error);
      } finally {
        setLoading(false);
      }
    };
    loadData();
  }, [jobId]);

  if (loading) return <div style={{ color: 'var(--text-primary)', padding: '24px' }}>Loading Export Center...</div>;

  if (!mission) {
    return (
      <div style={{ color: 'var(--text-primary)', padding: '24px' }}>
        <h2>Mission Not Found</h2>
        <p>Please select a valid mission to view exports.</p>
      </div>
    );
  }

  const exportFormats = [
    { name: 'Dense Point Cloud (PLY)', key: 'dense', paths: ['pointcloud/cloud_metric.ply', 'pointcloud/cloud_relative.ply', 'dense_filtered.ply'] },
    { name: 'Textured Mesh (GLB)', key: 'textured', paths: ['mesh/model.glb'] },
    { name: 'Interchange Mesh (GLTF)', key: 'gltf', paths: ['mesh/model.gltf'] },
    { name: 'Wavefront Mesh (OBJ)', key: 'obj', paths: ['mesh/model.obj'] },
    { name: 'Semantic Mesh (PLY)', key: 'semantic', paths: ['semantic/semantic_mesh.ply', 'semantic_mesh.ply'] },
    { name: 'Cameras (JSON)', key: 'cameras', paths: ['sparse/cameras.json'] },
    { name: 'Deliverables Matrix (JSON)', key: 'matrix', paths: ['reports/deliverables_matrix.json'] },
    { name: 'Mission Report (JSON)', key: 'report', paths: ['mission_report.json'] },
    { name: 'FBX Model', key: 'fbx', paths: ['mesh/model.fbx'] },
    { name: 'LAS Point Cloud', key: 'las', paths: ['pointcloud/cloud.las'] },
    { name: 'Digital Surface Model (GeoTIFF)', key: 'dsm', paths: ['geospatial/dsm.tif'] },
    { name: 'Orthomosaic (GeoTIFF)', key: 'ortho', paths: ['geospatial/ortho.tif'] },
  ];

  const metricState = mission.report?.metric_state || 'RELATIVE';
  const isRelative = metricState === 'RELATIVE';

  const getFile = (paths) => {
    for (const candidate of paths) {
      const match = files.find(f => f.name === candidate || f.name.replace(/\\/g, '/') === candidate);
      if (match) return match;
    }
    return null;
  };

  const getUnavailableInfo = (fmt) => {
    if (isRelative && (fmt.key === 'las' || fmt.key === 'dsm' || fmt.key === 'ortho')) {
      return {
        badge: 'REQUIRES GPS',
        button: 'Needs GPS Telemetry',
        reason: 'Disabled on RELATIVE missions without GPS',
        optional: true,
      };
    }
    if (fmt.key === 'fbx') {
      return {
        badge: 'NEEDS BLENDER',
        button: 'Blender Not Installed',
        reason: 'Optional export via local Blender CLI',
        optional: true,
      };
    }
    return {
      badge: 'UNAVAILABLE',
      button: 'Not Generated',
      reason: 'Artifact not emitted for this run',
      optional: false,
    };
  };

  const availableCount = exportFormats.filter(fmt => {
    const fileData = getFile(fmt.paths);
    return !!fileData && fileData.bytes > 0;
  }).length;

  const formatBytes = (bytes) => {
    if (!bytes) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
  };

  return (
    <div className={styles.container}>
      <header style={{ marginBottom: '24px', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '16px', flexWrap: 'wrap' }}>
        <div>
          <h1 style={{ color: 'var(--text-primary)', display: 'flex', alignItems: 'center', gap: '8px', margin: 0 }}>
            <FileArchive size={24} color="var(--accent-primary)" />
            Export Center
          </h1>
          <p style={{ color: 'var(--text-secondary)', margin: '6px 0 0 0' }}>
            Download reconstruction deliverables and scientific assets.
          </p>
          <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', marginTop: '10px', fontSize: '12px' }}>
            <span style={{ padding: '4px 10px', borderRadius: '999px', backgroundColor: 'var(--bg-card)', color: 'var(--text-primary)', border: '1px solid var(--border-subtle, rgba(255,255,255,0.1))' }}>
              {availableCount} / {exportFormats.length} Available
            </span>
            <span style={{ padding: '4px 10px', borderRadius: '999px', backgroundColor: 'var(--bg-card)', color: isRelative ? '#f59e0b' : 'var(--color-success)', border: '1px solid var(--border-subtle, rgba(255,255,255,0.1))' }}>
              Coordinates: {metricState}
            </span>
            {isRelative && (
              <span style={{ color: 'var(--text-secondary)', alignSelf: 'center' }}>
                GPS-based GIS exports (LAS, DSM, Orthomosaic) stay disabled without GPS telemetry.
              </span>
            )}
          </div>
        </div>
        <a
          href={`/api/jobs/${jobId}/report/printable`}
          target="_blank"
          rel="noopener noreferrer"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '8px',
            padding: '10px 16px',
            borderRadius: '8px',
            backgroundColor: 'var(--accent-primary)',
            color: 'white',
            textDecoration: 'none',
            fontWeight: 600,
            fontSize: '13px',
          }}
        >
          <Download size={15} /> Printable Report (PDF)
        </a>
      </header>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))', gap: '16px' }}>
        {exportFormats.map(fmt => {
          const fileData = getFile(fmt.paths);
          const isAvailable = !!fileData && fileData.bytes > 0;
          const displayName = (fileData?.name || fmt.paths[0]).split('/').pop();
          const missingInfo = isAvailable ? null : getUnavailableInfo(fmt);
          const statusColor = missingInfo?.optional ? '#f59e0b' : 'var(--color-danger)';
          
          return (
            <div key={fmt.key} className={styles.missionCard} style={{ padding: '24px', backgroundColor: 'var(--bg-card)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
                <h3 style={{ fontSize: '16px', color: 'var(--text-primary)' }}>{fmt.name}</h3>
                {isAvailable ? <CheckCircle size={18} color="var(--color-success)" /> : missingInfo.optional ? <AlertCircle size={18} color="#f59e0b" /> : <XCircle size={18} color="var(--color-danger)" />}
              </div>
              
              <ul style={{ listStyle: 'none', padding: 0, margin: '0 0 16px 0', fontSize: '13px', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '8px' }}>
                <li style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <span>Filename</span> <span style={{ color: 'var(--text-primary)' }}>{displayName}</span>
                </li>
                <li style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <span>Size</span> <span style={{ color: 'var(--text-primary)' }}>{isAvailable ? formatBytes(fileData.bytes) : 'N/A'}</span>
                </li>
                <li style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <span>Availability</span> 
                  {isAvailable ? (
                    <span style={{ color: 'var(--color-success)', display: 'flex', alignItems: 'center', gap: '4px' }}><Check size={12}/> VERIFIED</span>
                  ) : (
                    <span style={{ color: statusColor, display: 'flex', alignItems: 'center', gap: '4px' }}><X size={12}/> {missingInfo.badge}</span>
                  )}
                </li>
                <li style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <span>{isAvailable ? 'Coordinates' : 'Reason'}</span>
                  <span style={{ color: isAvailable ? 'var(--text-primary)' : 'var(--text-secondary)', textAlign: 'right', maxWidth: '65%' }}>
                    {isAvailable ? metricState : missingInfo.reason}
                  </span>
                </li>
              </ul>

              <a 
                href={isAvailable ? fileData.url : '#'} 
                download
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: '8px',
                  padding: '8px 16px',
                  backgroundColor: isAvailable ? 'var(--accent-primary)' : 'var(--bg-secondary)',
                  color: isAvailable ? 'white' : 'var(--text-secondary)',
                  textDecoration: 'none',
                  borderRadius: '4px',
                  pointerEvents: isAvailable ? 'auto' : 'none',
                  opacity: isAvailable ? 1 : 0.65
                }}
              >
                <Download size={16} /> {isAvailable ? 'Download Asset' : missingInfo.button}
              </a>
            </div>
          );
        })}
      </div>
    </div>
  );
};

export default Exports;
