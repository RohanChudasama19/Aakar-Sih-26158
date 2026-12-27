import React, { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Upload, ChevronRight, Activity, Cpu, CheckCircle, AlertTriangle } from 'lucide-react';
import styles from './NewMission.module.css'; // I will define this
import { fetchProjects } from '../api/projects';

export default function NewMission() {
  const [step, setStep] = useState(1);
  const [projects, setProjects] = useState([]);
  const [formData, setFormData] = useState({
    project_id: 'default-legacy-project',
    name: 'New Reconstruction',
    description: '',
    engine: 'fast_quality',
    max_frames: 250,
    enable_sky_masking: false,
    auto_level_relative: true,
    prune_floaters: true,
    fast_preview: true
  });
  const [files, setFiles] = useState({
    video: null,
    gps: null,
    flight: null,
    imu: null,
    imu_extrinsics: null,
    barometer: null,
    intrinsics: null,
    rtk: null,
    checkpoints: null
  });
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState('');
  
  const navigate = useNavigate();

  useEffect(() => {
    fetchProjects().then(data => {
      setProjects(data);
      if (data.length > 0 && !data.find(p => p.id === 'default-legacy-project')) {
        setFormData(prev => ({ ...prev, project_id: data[0].id }));
      }
    }).catch(err => console.error('Error fetching projects', err));
  }, []);

  const handleNext = () => {
    setError('');
    if (step === 1 && (!formData.name || !formData.project_id)) {
      setError('Project and Mission Name are required.');
      return;
    }
    if (step === 2 && !files.video) {
      setError('Drone video is required.');
      return;
    }
    setStep(s => s + 1);
  };

  const handlePrev = () => {
    setError('');
    setStep(s => s - 1);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!files.video) return;
    
    setIsSubmitting(true);
    setError('');
    const fd = new FormData();
    fd.append('video', files.video);
    if (files.gps) fd.append('gps', files.gps);
    if (files.flight) fd.append('flight', files.flight);

    // Optional files (API expects specific names or ignores them)
    if (files.imu) fd.append('imu', files.imu);
    if (files.imu_extrinsics) fd.append('imu_extrinsics', files.imu_extrinsics);
    if (files.barometer) fd.append('barometer', files.barometer);
    if (files.intrinsics) fd.append('intrinsics', files.intrinsics);
    if (files.rtk) fd.append('rtk', files.rtk);
    if (files.checkpoints) fd.append('checkpoints', files.checkpoints);

    fd.append('name', formData.name);
    fd.append('project_id', formData.project_id);
    const backendEngine = formData.engine === 'fast_c' ? 'cpu' : 'colmap';
    const profile = formData.engine === 'fast_quality' ? 'FAST_QUALITY' : (formData.engine === 'colmap' ? 'QUALITY' : 'FAST');
    fd.append('engine', backendEngine);
    fd.append('max_frames', String(formData.max_frames));
    fd.append(
      'options',
      JSON.stringify({
        engine: backendEngine,
        profile,
        description: formData.description,
        enable_sky_masking: formData.enable_sky_masking,
        auto_level_relative: formData.auto_level_relative,
        prune_floaters: formData.prune_floaters,
        fast_preview: formData.fast_preview
      })
    );

    try {
      const res = await fetch('/api/jobs', {
        method: 'POST',
        body: fd
      });
      if (res.ok) {
        const data = await res.json();
        navigate(`/missions/${data.id}`);
      } else {
        const err = await res.json();
        setError(err.error?.message || err.detail || 'Failed to submit mission');
        setIsSubmitting(false);
      }
    } catch (err) {
      setError(err.message || 'Error submitting mission');
      setIsSubmitting(false);
    }
  };

  return (
    <div className={styles.container}>
      <div className={styles.header}>
        <h1 className={styles.title}>New Reconstruction Wizard</h1>
        <p className={styles.subtitle}>Create a new mission and process telemetry.</p>
      </div>

      <div className={styles.wizard}>
        <div className={styles.progress}>
          <div className={`${styles.stepIndicator} ${step >= 1 ? styles.active : ''}`}>1. Details</div>
          <ChevronRight size={16} className={styles.separator} />
          <div className={`${styles.stepIndicator} ${step >= 2 ? styles.active : ''}`}>2. Upload</div>
          <ChevronRight size={16} className={styles.separator} />
          <div className={`${styles.stepIndicator} ${step >= 3 ? styles.active : ''}`}>3. Settings</div>
          <ChevronRight size={16} className={styles.separator} />
          <div className={`${styles.stepIndicator} ${step >= 4 ? styles.active : ''}`}>4. Review</div>
        </div>

        {error && <div className={styles.errorBanner}>{error}</div>}

        <div className={styles.formContainer}>
          {step === 1 && (
            <div className={styles.stage}>
              <h3>Project & Mission Details</h3>
              <div className={styles.field}>
                <label>Project *</label>
                <select value={formData.project_id} onChange={e => setFormData({...formData, project_id: e.target.value})} className={styles.input}>
                  {projects.map(p => (
                    <option key={p.id} value={p.id}>{p.name}</option>
                  ))}
                  {projects.length === 0 && <option value="default-legacy-project">Legacy Missions</option>}
                </select>
                <span className={styles.helpText}>Select the overarching project for this mission.</span>
              </div>

              <div className={styles.field}>
                <label>Mission Name *</label>
                <input 
                  type="text" 
                  className={styles.input}
                  value={formData.name}
                  onChange={e => setFormData({...formData, name: e.target.value})}
                  placeholder="Flight 42 - Sector B"
                />
              </div>

              <div className={styles.field}>
                <label>Description (Optional)</label>
                <textarea 
                  className={styles.input}
                  value={formData.description}
                  onChange={e => setFormData({...formData, description: e.target.value})}
                  rows={3}
                />
              </div>
            </div>
          )}

          {step === 2 && (
            <div className={styles.stage}>
              <h3>Required Inputs</h3>
              <div className={styles.uploadGrid}>
                <label className={`${styles.uploadArea} ${files.video ? styles.hasFile : ''}`}>
                  <h4>Drone Video *</h4>
                  <p>{files.video ? files.video.name : 'MP4, MOV, AVI, MKV (max 8GB)'}</p>
                  <input type="file" hidden accept="video/mp4,video/quicktime,.avi,.mkv" onChange={e => setFiles({...files, video: e.target.files[0]})} />
                </label>
                <label className={`${styles.uploadArea} ${files.gps ? styles.hasFile : ''}`}>
                  <h4>GPS Telemetry (Optional)</h4>
                  <p>{files.gps ? files.gps.name : 'CSV or DJI .SRT (needed for GeoTIFF/LAS)'}</p>
                  <input type="file" hidden accept=".csv,.srt" onChange={e => setFiles({...files, gps: e.target.files[0]})} />
                </label>
                <label className={`${styles.uploadArea} ${files.flight ? styles.hasFile : ''}`}>
                  <h4>Flight Metadata (Optional)</h4>
                  <p>{files.flight ? files.flight.name : 'JSON Format (auto-derived if omitted)'}</p>
                  <input type="file" hidden accept=".json" onChange={e => setFiles({...files, flight: e.target.files[0]})} />
                </label>
              </div>

              <h3 style={{ marginTop: '24px' }}>Optional Sensors</h3>
              <div className={styles.uploadGrid}>
                <label className={`${styles.uploadArea} ${files.imu ? styles.hasFile : ''}`}>
                  <h4>IMU Data</h4>
                  <p>{files.imu ? files.imu.name : 'CSV Quaternion Log'}</p>
                  <input type="file" hidden accept=".csv,.json" onChange={e => setFiles({...files, imu: e.target.files[0]})} />
                </label>
                <label className={`${styles.uploadArea} ${files.imu_extrinsics ? styles.hasFile : ''}`}>
                  <h4>IMU Extrinsics</h4>
                  <p>{files.imu_extrinsics ? files.imu_extrinsics.name : 'JSON Calibration (for IMU fusion)'}</p>
                  <input type="file" hidden accept=".json" onChange={e => setFiles({...files, imu_extrinsics: e.target.files[0]})} />
                </label>
                <label className={`${styles.uploadArea} ${files.barometer ? styles.hasFile : ''}`}>
                  <h4>Barometer</h4>
                  <p>{files.barometer ? files.barometer.name : 'CSV Altitude Log'}</p>
                  <input type="file" hidden accept=".csv,.json" onChange={e => setFiles({...files, barometer: e.target.files[0]})} />
                </label>
                <label className={`${styles.uploadArea} ${files.rtk ? styles.hasFile : ''}`}>
                  <h4>RTK Logs</h4>
                  <p>{files.rtk ? files.rtk.name : 'CSV Correction Log'}</p>
                  <input type="file" hidden accept=".csv,.obs,.nav" onChange={e => setFiles({...files, rtk: e.target.files[0]})} />
                </label>
                <label className={`${styles.uploadArea} ${files.checkpoints ? styles.hasFile : ''}`}>
                  <h4>GCP / Checkpoints</h4>
                  <p>{files.checkpoints ? files.checkpoints.name : 'CSV (for <= 1m accuracy)'}</p>
                  <input type="file" hidden accept=".csv" onChange={e => setFiles({...files, checkpoints: e.target.files[0]})} />
                </label>
              </div>
            </div>
          )}

          {step === 3 && (
            <div className={styles.stage}>
              <h3>Processing Settings</h3>
              <p className={styles.helpText}>Processing runtimes vary by hardware and frame count. Backend guarantees no specific timeline.</p>
              
              <div className={styles.engineOptions}>
                <div 
                  className={`${styles.engineCard} ${formData.engine === 'fast_quality' ? styles.activeCard : ''}`}
                  onClick={() => setFormData({...formData, engine: 'fast_quality', max_frames: 250})}
                >
                  <Cpu size={24} />
                  <div>
                    <h5>FAST_QUALITY (COLMAP GPU)</h5>
                    <p>Recommended for longer videos. Uses GPU COLMAP + PatchMatch with bounded frame budget.</p>
                  </div>
                </div>
                <div 
                  className={`${styles.engineCard} ${formData.engine === 'fast_c' ? styles.activeCard : ''}`}
                  onClick={() => setFormData({...formData, engine: 'fast_c', max_frames: 120})}
                >
                  <Activity size={24} />
                  <div>
                    <h5>CPU Fallback (Draft)</h5>
                    <p>No GPU/COLMAP required. Faster draft reconstruction on CPU.</p>
                  </div>
                </div>
                <div 
                  className={`${styles.engineCard} ${formData.engine === 'colmap' ? styles.activeCard : ''}`}
                  onClick={() => setFormData({...formData, engine: 'colmap', max_frames: 400})}
                >
                  <CheckCircle size={24} />
                  <div>
                    <h5>HIGH QUALITY (COLMAP GPU)</h5>
                    <p>Higher frame budget and dense resolution using CUDA GPU.</p>
                  </div>
                </div>
              </div>

              <div className={styles.field} style={{ marginTop: '20px' }}>
                <label>Max Frame Budget (Longer Videos: 150-400)</label>
                <input
                  type="number"
                  min={10}
                  max={1500}
                  className={styles.input}
                  value={formData.max_frames}
                  onChange={e => setFormData({...formData, max_frames: Math.max(10, Math.min(1500, Number(e.target.value) || 180))})}
                />
                <span className={styles.helpText}>Controls how many keyframes are sampled evenly across the video for SfM/dense reconstruction.</span>
              </div>

              <div className={styles.field} style={{ marginTop: '20px' }}>
                <label>Quality & Preview Options</label>
                <div className={styles.toggleGrid}>
                  <label className={styles.toggleRow}>
                    <input
                      type="checkbox"
                      checked={formData.auto_level_relative}
                      onChange={e => setFormData({...formData, auto_level_relative: e.target.checked})}
                    />
                    <span>
                      <strong>Auto-Level (+Z Up)</strong>
                      <small>Levels non-GPS relative models using camera horizon orientation.</small>
                    </span>
                  </label>
                  <label className={styles.toggleRow}>
                    <input
                      type="checkbox"
                      checked={formData.prune_floaters}
                      onChange={e => setFormData({...formData, prune_floaters: e.target.checked})}
                    />
                    <span>
                      <strong>Floater Mesh Cleanup</strong>
                      <small>Removes detached scrap islands while keeping UV seams intact.</small>
                    </span>
                  </label>
                  <label className={styles.toggleRow}>
                    <input
                      type="checkbox"
                      checked={formData.enable_sky_masking}
                      onChange={e => setFormData({...formData, enable_sky_masking: e.target.checked})}
                    />
                    <span>
                      <strong>Overcast Sky Masking</strong>
                      <small>Masks flat bright sky touching the top edge before SfM matching.</small>
                    </span>
                  </label>
                  <label className={styles.toggleRow}>
                    <input
                      type="checkbox"
                      checked={formData.fast_preview}
                      onChange={e => setFormData({...formData, fast_preview: e.target.checked})}
                    />
                    <span>
                      <strong>Fast Preview Stage</strong>
                      <small>Exports an early sparse point cloud preview before dense MVS finishes.</small>
                    </span>
                  </label>
                </div>
              </div>
            </div>
          )}

          {step === 4 && (
            <div className={styles.stage}>
              <h3>Review & Submit</h3>
              <div className={styles.reviewBlock}>
                <p><strong>Project:</strong> {projects.find(p => p.id === formData.project_id)?.name || 'Legacy'}</p>
                <p><strong>Mission Name:</strong> {formData.name}</p>
                <p><strong>Profile:</strong> {formData.engine.toUpperCase()}</p>
                <p>
                  <strong>Options:</strong>{' '}
                  {[
                    formData.auto_level_relative && '+Z Auto-Level',
                    formData.prune_floaters && 'Floater Cleanup',
                    formData.enable_sky_masking && 'Sky Masking',
                    formData.fast_preview && 'Fast Preview'
                  ].filter(Boolean).join(' • ') || 'Default'}
                </p>
                
                <h4 style={{ marginTop: '16px' }}>Attached Files:</h4>
                <ul className={styles.fileList}>
                  <li>Video: {files.video?.name}</li>
                  <li>GPS: {files.gps?.name || 'None (Relative 3D only)'}</li>
                  <li>Flight: {files.flight?.name || 'Auto-derived from video'}</li>
                  {files.imu && <li>IMU: {files.imu.name}</li>}
                  {files.imu_extrinsics && <li>IMU Extrinsics: {files.imu_extrinsics.name}</li>}
                  {files.barometer && <li>Barometer: {files.barometer.name}</li>}
                  {files.rtk && <li>RTK: {files.rtk.name}</li>}
                  {files.checkpoints && <li>Checkpoints/GCPs: {files.checkpoints.name}</li>}
                </ul>
              </div>
              <div className={styles.warningBox}>
                <AlertTriangle size={16} />
                <span>Submitting will queue the job on the background worker. Duplicate submissions are not recommended.</span>
              </div>
            </div>
          )}
        </div>

        <div className={styles.actions}>
          {step > 1 && (
            <button type="button" className={styles.secondaryBtn} onClick={handlePrev} disabled={isSubmitting}>
              Back
            </button>
          )}
          {step < 4 ? (
            <button type="button" className={styles.primaryBtn} onClick={handleNext}>
              Next Step
            </button>
          ) : (
            <button type="button" className={styles.primaryBtn} onClick={handleSubmit} disabled={isSubmitting}>
              {isSubmitting ? 'Starting...' : 'Submit Mission'}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
