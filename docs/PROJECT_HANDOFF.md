# AAKAR / AeroRecon (SIH26158) — Technical Project Handoff Report

**Project:** Single-Pass Drone Video to Accurate 3D Model Generation System  
**Application Name in Codebase:** AAKAR (`pyproject.toml`, `app/main.py`, `frontend/`) / AeroRecon (`README.md`, legacy scripts/docs)  
**Audit Date:** December 14–15, 2026  
**Audit Scope:** Strictly read-only inspection of source code, models, database state, datasets, test suites, and local runtime environment. No source code was modified during this audit.

---

## 1. PROJECT OVERVIEW

### Original Objective
Built for Smart India Hackathon (SIH Problem Statement **26158**), AAKAR aims to ingest a **single-pass drone video** (optionally paired with GPS telemetry, RTK/PPK corrections, barometer, IMU, camera intrinsics JSON, and survey checkpoints/GCPs) and automatically produce:
- **3D Mesh & Dense Point Cloud** covering the visible scene (`OBJ`, `GLB`, `GLTF`, `PLY`, `LAS`, `FBX` where Blender is installed)
- **Geospatial Products** (`GeoTIFF` DSM & Orthomosaic in UTM EPSG coordinates when telemetry/GCPs allow)
- **Semantic 3D Segmentation & Dynamic Object Filtering** (`UNKNOWN`, `GROUND`, `ROAD`, `BUILDING`, `VEGETATION`, `WATER`, `INFRASTRUCTURE`, `OBSTACLE`, plus dynamic object candidate/confirmed tracking)
- **Interactive Web 3D Workspace** with measurement tools, multi-layer toggling, mission quality intelligence, and honest accuracy/scientific-limitation reporting
- **Target Benchmarks** (tracked in `app/pipeline/runner.py` reports): `< 15 min` processing for a `10 min` video, `<= 1 m` 3D spatial accuracy (verified via independent checkpoints), and full visible-scene coverage.

### Current Application Functionality
The system currently operates as a full-stack local/containerized web application:
1. **Upload & Readiness Validation (`Stage A`):** Accepts MP4/MOV drone videos (and optional GPS CSV, flight JSON, IMU, barometer, RTK, camera intrinsics JSON, and checkpoint CSV). Performs video frame analysis (Laplacian blur sharpness, histogram clipping, SIFT/ORB feature spatial occupancy, pair inliers/angular parallax, connected components) and blocks degenerate captures (`RECONSTRUCTION_BLOCKED`) unless bypassable or valid.
2. **Feature Extraction & SfM (`Stage B`):** Extracts keyframes via a 2-pass sharp-frame selector, optionally applies CLAHE illumination normalization and ONNX dynamic-object masking, undistorts frames if intrinsics carry distortion, and runs **COLMAP** (`feature_extractor`, `sequential_matcher`, `mapper` / `global_mapper` / `hierarchical_mapper`) or an **OpenCV SIFT incremental fallback** (`app/pipeline/sfm.py`). Optionally computes Sim(3) `Umeyama` RANSAC alignment to UTM via GPS/RTK/Barometer or >=4 GCPs (`app/pipeline/georef.py`), falling back cleanly to `RELATIVE` coordinates if telemetry is absent or collinear.
3. **Dense Reconstruction (`Stage C`):** Runs COLMAP GPU `image_undistorter` + `patch_match_stereo` + `stereo_fusion` (with OOM profile fallback and Open3D Statistical Outlier Removal), or a CPU optical-flow + calibrated `StereoSGBM` fallback (`app/pipeline/dense.py`). Optional custom ONNX monocular depth inference (`app/pipeline/depth.py`) is supported separately without contaminating measured geometry.
4. **Surface Meshing & Texturing (`Stage D`):** Builds meshes via COLMAP `poisson_mesher` (with `delaunay_mesher` fallback) or Open3D Screened Poisson (`app/pipeline/surface.py`), applies distance-based unobserved-surface trimming, small-component removal, decimation (`<= 160k` faces), Taubin smoothing, and textures via `colmap mesh_texturer` or custom per-face raycast UV atlas projection (`app/pipeline/texture.py`).
5. **Semantic Layer (`Stage E`):** Runs ONNX **LRASPP MobileNetV3-Large** (`models/semantic/model.onnx`) multi-view 2D->3D projection & fusion (`app/pipeline/semantic.py`, `app/pipeline/semantic_model.py`), falling back to color/elevation heuristics if ONNX fails.
6. **Viewer Artifacts & Multi-Format Export Packaging (`Stage F`):** Generates browser-optimized PLY/JSON viewer layers (`app/pipeline/viewer_artifacts.py`), exports verified deliverables + SHA-256 `manifest.json` + `deliverables_matrix.json` + `mission_report.json` + `artifacts.zip`, and serves them through a React/Three.js UI.

### Technologies and Frameworks Used
- **Backend API & Worker:** Python 3.10–3.12, FastAPI, Uvicorn, SQLAlchemy 2.x, Pydantic, Structlog, Alembic, SQLite (local default) / PostgreSQL + psycopg (`docker-compose.yml`), Redis + RQ (optional distributed worker) / `ThreadPoolExecutor` (local mode), Boto3 (optional S3/MinIO upload).
- **Computer Vision & 3D Processing:** COLMAP 4.2.0 CUDA CLI, OpenCV (`cv2`), Open3D (`open3d==0.19.0`), Trimesh (`trimesh`), SciPy, NumPy, PyProj, Rasterio, Laspy, NetworkX (optional for building component clustering), Blender CLI (optional headless FBX conversion).
- **AI / ML Inference & Training:** PyTorch / Torchvision (`LRASPP MobileNetV3-Large`), ONNX Runtime (`onnxruntime`), optional Ultralytics (`yolov8s-seg.pt`).
- **Frontend:** React 19, React Router 7, Vite 5, Three.js (`three` 0.186), `@google/model-viewer`, Recharts, Lucide React, CSS Modules, Vitest + Happy-DOM + Testing Library.

### Current Development Stage
- **Declared Tier in Code (`app/pipeline/runner.py:387`):** `"build_tier": "reduced_fidelity_reference_implementation"`, job status `"completed_with_limitations"`.
- **State of Completion:** Functional end-to-end prototype capable of reconstructing house/building/campus scenes from video-only and video+GPS inputs, with an active React SPA and 29 FastAPI endpoints. However, multiple advanced modules (`heatmap_engine.py`, `dtm.py`, `doctor.py`, `/analytics`, `/models`) remain unwired/placeholder, CPU-only Python `torch`/`onnxruntime` wheels are installed locally alongside a GPU-enabled COLMAP binary, the bundled ONNX semantic model is undertrained (epoch 2, empty confusion matrix JSON), recent API/UI changes broke several existing unit tests (`test_readiness.py`, `test_representations_api.py`, `NewMission.test.jsx`, `HeatmapPanel.test.jsx`), and a critical bug in `frontend/src/api/projects.js` breaks single-project fetch/update/archive API calls.

---

## 2. COMPLETE FOLDER STRUCTURE

Excluded from detailed file-by-file expansion: dependency caches (`.venv*`, `node_modules/`, `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`, `.mypy_cache/`) and raw job/benchmark media under `data/`.

### Root Directory (`aerorecon/`)
| Path | Purpose |
| :--- | :--- |
| `README.md` | High-level AAKAR overview, repo map, and quickstart commands |
| `pyproject.toml` | Project metadata (`aakar 0.1.0`, Python `>=3.10,<3.13`), pytest/ruff/mypy config |
| `requirements.in`, `requirements.txt` | Core backend runtime deps (`pip-compile` for Python 3.11) |
| `requirements-dev.in`, `requirements-dev.txt` | Dev/test/lint deps (`pytest`, `ruff`, `mypy`, etc.) |
| `requirements-models.txt` | Optional Ultralytics (`yolov8s-seg`) + ONNX Runtime |
| `requirements-semantic.txt` | Isolated `.venv-semantic` requirements (`torch`, `scipy`, `pyproj`, `trimesh`, `numpy`) |
| `Dockerfile`, `Dockerfile.gpu` | Container images (CPU Debian Bookworm; GPU CUDA 12.2.2 + COLMAP 3.9.1 source build) |
| `docker-compose.yml`, `docker-compose.gpu.yml` | Full stack (`postgres`, `redis`, `minio`, `minio-init`, `api`, `worker`) + NVIDIA GPU overlay |
| `alembic.ini`, `alembic/` | Alembic DB migration config (`13027d2e6cf9_initial_baseline.py`, `586987a4bb10_add_readiness_columns.py`) |
| `.env`, `.env.example`, `.pre-commit-config.yaml`, `.dockerignore`, `.gitignore` | Environment config, pre-commit hooks, ignore rules |
| `.github/workflows/ci.yml` | GitHub Actions CI (`ruff`, `mypy`, `pytest --cov=app`, `scripts.smoke`, `alembic upgrade head`) |
| `CONTRIBUTORS.md`, `publication_audit_report.md` | Team attribution and Git release/history audit notes |

### Backend Core (`app/`)
| File | Purpose |
| :--- | :--- |
| `app/config.py` | Environment variables (`ROOT`, `DATA`, `DATABASE_URL`, `REDIS_URL`, `S3_*`, `MAX_UPLOAD_BYTES=8GiB`, `API_TOKEN`) |
| `app/db.py` | SQLAlchemy `Project` and `Job` ORM models, SQLite WAL pragmas, `init_db()` runtime column migration, serialization |
| `app/main.py` | FastAPI application (29 routes), Bearer/Basic auth middleware, uploads, SSE stream, validation/heatmap/file APIs, SPA mount |
| `app/worker.py` | RQ & local worker entrypoint (`process_job`), 3s heartbeat + `psutil` child process kill on cancel, S3 upload |
| `app/storage.py` | Optional `boto3` S3/MinIO artifact uploader (`upload_job`) |
| `app/schemas.py` | GPS telemetry CSV parser/validator, `flight.json` schema + video-derived metadata synthesis, camera intrinsics builder |
| `app/camera.py` | `CameraModel`, calibration states/sources, COLMAP/OpenCV parameter converters, `Undistorter` |

### Reconstruction & CV Pipeline (`app/pipeline/`)
| File | Purpose | Runner Status |
| :--- | :--- | :--- |
| `app/pipeline/runner.py` | Master Stage `A`–`F` orchestrator, timing, hardware detection, report & ZIP assembly | Active Core |
| `app/pipeline/readiness.py` | Stage `A` video blur/exposure/feature/parallax/connectivity & telemetry gate | Active Core |
| `app/pipeline/preprocess.py` | 2-pass keyframer, CLAHE enhancement, downscaled ONNX dynamic masking | Active Core |
| `app/pipeline/profiles.py` | `FAST_QUALITY_V1` preset dictionary (SfM/Dense/Mesh/Texture budgets) | Active Core |
| `app/pipeline/colmap.py` | COLMAP CLI resolver (`C:\Tools\COLMAP\...`, `PATH`), Qt offscreen env, subprocess streamer | Active Core |
| `app/pipeline/sfm_backend.py` | `COLMAPBackend` (`SMALL`/`MEDIUM`/`LARGE`/`VERY_LARGE`/`FAST_QUALITY`) + `CPUFallbackBackend` wrapper | Active Core |
| `app/pipeline/sfm.py` | Pure-OpenCV SIFT + EssentialMat + triangulation + PnP fallback SfM (`opencv_incremental_sfm`) | Active Fallback |
| `app/pipeline/georef.py` | Precedence georeferencing (`CONTROL` GCP >= 4 -> `RTK_FLOAT` -> `GNSS_SINGLE` / `BAROMETER`), `RELATIVE` fallback | Active Core |
| `app/pipeline/control_geometry.py` | GCP CRS conversion, vertical datum validation, collinearity/spread checks, RANSAC Sim(3) fit | Active (via `georef`) |
| `app/pipeline/sensor_fusion.py` | GNSS sigma weighting, IRLS Hubery position alignment, orientation fusion safety blocker | Active / Partial |
| `app/pipeline/time_sync.py` | WGS84/ECEF conversions, Quaternion SLERP, `SensorStream` interpolation utilities | Library / Unwired to `runner` (used in `sensor_fusion`/tests) |
| `app/pipeline/dense_backend.py` | `ColmapPatchMatchBackend` (CUDA PatchMatch + adaptive fusion + OOM retry) + Open3D SOR + `CPUFallbackDenseBackend` wrapper | Active Core |
| `app/pipeline/dense.py` | CPU optical flow + stereo rectification + OpenCV `StereoSGBM` dense fallback (`cpu_densify`) | Active Fallback |
| `app/pipeline/depth.py` | Optional external custom ONNX monocular depth estimator (`inferred_depth_regions.npz`, kept separate) | Active Optional |
| `app/pipeline/mesh.py` | Stage `D` surface reconstruction + texturing entry orchestrator (`build_mesh`) | Active Core |
| `app/pipeline/surface.py` | `ColmapDelaunayMeshBackend` (Poisson primary + Delaunay fallback + pruning/decimation/Taubin) & `Open3DPoissonMeshBackend` | Active Core |
| `app/pipeline/texture.py` | `ColmapMeshTexturerBackend` (+ Telea inpainting) & `aakarTextureBackend` (Open3D Raycasting + atlas) | Active Core |
| `app/pipeline/semantic.py` | `ModelSemanticBackend` & `HeuristicSemanticBackend`, building extraction, NPZ/PLY/JSON outputs | Active Core |
| `app/pipeline/semantic_model.py` | ONNX `SemanticPipeline` (`LRASPP MobileNetV3-Large`), 2D->3D projection & multi-view fusion | Active Core |
| `app/pipeline/viewer_artifacts.py` | Compact viewer outputs (`sparse.ply`, `cameras.json`, 200k `dense_display.ply`, `confidence_mesh.ply`) | Active Core |
| `app/pipeline/exports.py` | Multi-format `ExportManager` (`PLY`, `LAS`, `GLB`, `GLTF`, `OBJ`, `FBX`, `GeoTIFF` DSM/Ortho) + SHA-256 `manifest.json` & `deliverables_matrix.json` | Active Core |
| `app/pipeline/accuracy_validation.py` | Independent survey checkpoint RMSE validator (Explicit or Closest-Surface correspondence, datum checks) | Active via API/on-demand |
| `app/pipeline/surface_validation.py` | Point-cloud/mesh C2C/C2M RMSE validator against survey reference cloud | Library / CLI only (`app_refs=0`) |
| `app/pipeline/doctor.py` | System/GPU/COLMAP/OpenMVS/Open3D/PyTorch CLI readiness checker | Standalone (`app_refs=0`) |
| `app/pipeline/dtm.py` | Progressive Morphological Filter ground classifier + tiled GeoTIFF DTM/DSM rasterizer | Standalone (`app_refs=0`) |
| `app/pipeline/heatmap_engine.py` | Per-face metric bin/json exporter (`SURFACE_SUPPORT`, `POINT_DENSITY`, `RECONSTRUCTION_RISK`, mocked visibility) | Standalone (`app_refs=0`) |

### Frontend (`frontend/src/` & `web/`)
- **Routing & Layout:** `App.jsx`, `main.jsx`, `App.css`, `index.css`, `context/ThemeContext.jsx` (17 themes), `layouts/MainLayout.jsx`.
- **API Clients (`frontend/src/api/`):** `client.js`, `jobs.js`, `projects.js` (contains broken endpoint template literals), `exports.js`, `system.js`.
- **Pages (`frontend/src/pages/`):** `Dashboard.jsx`, `ProjectList.jsx`, `ProjectDetail.jsx`, `NewMission.jsx`, `MissionDetail.jsx`, `MissionSelector.jsx`, `Workspace.jsx`, `Quality.jsx`, `Exports.jsx`, `Settings.jsx` (+ CSS modules & 5 Vitest `.test.jsx` files).
- **3D Engine & UI (`frontend/src/viewer/`, `frontend/src/components/viewer/`, `frontend/src/utils/`):** `viewer.js` (Three.js scene, PLY/GLTF loaders, 5 measurement modes, heatmap shader hook), `CameraController.js` (ORBIT/FOCUS/WALK/FLY), `AAKARViewer.jsx`, `AeroReconViewer.jsx` (re-export shim), `HeatmapPanel.jsx`, `colormaps.js`.
- **Built Bundle (`web/`):** Compiled Vite static assets served directly by FastAPI `StaticFiles` at `/`.

### AI Models, Scripts, Data, Docs & Tests
- **Models (`models/`):** `best_model.pth`, `last_model.pth`, `semantic/best_model.pt`, `semantic/model.onnx` (+ `model.onnx.data`), `semantic_model.onnx`, `semantic/semantic_confusion_matrix.json`.
- **Scripts (`scripts/`):** Top-level launchers & utilities (`start-aerorecon.ps1`, `start-local.ps1`, `start-local.sh`, `stop-aerorecon.ps1`, `smoke.py`, `generate_sample.py`, `download_models.py`, `calibrate_camera.py`, `export_fbx.py`, `verify_fbx.py`), `benchmarks/` (38 scripts incl. `generate_10min_benchmark.py`, `download_shingle_roof_dataset.py`), `datasets/` (10 dataset adapters for H3D, MARS-LVIG, UAVid, UseGeo, Zurich MAV, PPPH-UAV, manifest/canonical validators), `semantic/` (`train.py`, `export_onnx.py`), `validation/` (43 diagnostic scripts).
- **Samples & Datasets (`samples/`, `data/`, `demo/`):** Synthetic sample bundle (`samples/sample.mp4`, `gps.csv`, `flight.json`, `ground_truth.json`), real datasets (`hampi_video.mp4`, `benchmark_10min/`, `shingle_roof_building/`, `istock/`), SQLite `data/jobs.db`, 12 job workspaces, and `demo/` evaluation bundles.
- **Tests (`tests/`):** 39 pytest files + `conftest.py` (183 collected items) + 7 Vitest files under `frontend/src/`.
- **Docs (`docs/`):** ~87 markdown/JSON reports and visual evidence folders (`screenshots/`, `viewer_verification/`, `measurement_verification/`, `heatmaps/`, `frontend-v2/`, etc.).

### Unused, Duplicate, Stale, or Experimental Files
| Item(s) | Classification & Observation |
| :--- | :--- |
| `.venv/`, `.venv-old/`, `.venv-semantic/` | Three virtual environments at repo root; active shell commands ran via system Python 3.10, while `start-aerorecon.ps1` points to `.venv` |
| `app/aerorecon.db`, `.bak_phase1_5`, `.cleanup.bak`, `.phase6.bak` | Stale `0 B` SQLite files inside `app/` (`db.py` writes to `data/jobs.db`) |
| `data/jobs.backup.db`, `.bak_failed_cleanup`, `.bak_phase1_5`, `.cleanup.bak` | Historical SQLite DB backup snapshots |
| `app/pipeline/dense_backend.py.bak` (`14,489 B`) | Leftover backup source file |
| `models/semantic_model.onnx` (`12,871,906 B`) | Byte-identical size duplicate of `models/semantic/model.onnx` (only `models/semantic/model.onnx` has external `.onnx.data` alongside it and is referenced by `semantic.py` & `main.py` healthcheck) |
| `temp.glb` (`51.87 MB`), `test.ini` (`84 B`), `test_sparse/`, `test_dense/`, `test_dense_full/`, `test_dense_list/` | Experimental COLMAP workspace & mesh artifacts left in repo root (outside `data/` and `tests/`) |
| `web_legacy_rc5/`, `imports/Final_frontend.zip` | Legacy pre-React frontend snapshot (`html/js/css`) and zipped frontend archive |
| `data_external/`, `colorado_dataset/` | External/legacy experiment dataset folders (`publication_audit_report.md` notes oversized blobs in Git history) |
| `scripts/archive/` | Hundreds of historical debugging, audit, and screenshot-capture scripts no longer used in production |
| `frontend/src/components/viewer/AeroReconViewer.jsx` (`81 B`) | Legacy compatibility alias re-exporting `AAKARViewer` |
| `frontend/update_pkg.js`, `frontend/update_pkg.py`, `frontend/prompt.md` | Temporary build/authoring helper artifacts inside `frontend/` |
| `app/pipeline/doctor.py`, `dtm.py`, `heatmap_engine.py`, `surface_validation.py` | Implemented modules with `app_refs=0` (not invoked by `runner.py` or FastAPI, except heatmap routes expect artifacts generated by `heatmap_engine.py`) |

---

## 3. IMPLEMENTED FEATURES

| Feature | Summary & Internal Mechanism | Key Files & Algorithms | Status |
| :--- | :--- | :--- | :--- |
| **Video & Telemetry Ingestion** | Validates uploads (`<= 8 GiB`), derives `flight.json` from video via OpenCV if omitted, parses GPS CSV (`timestamp_utc` / `lat` / `lon` / `altitude_m`) | `app/main.py`, `app/schemas.py`, `app/pipeline/runner.py` | **Fully Working** |
| **Capture Readiness Gate** | Samples temporal windows (`5s`, 3 frames/window, `960px` width); evaluates blur, exposure clipping, SIFT/ORB occupancy, Essential/Fundamental RANSAC inliers & angular parallax, connected components; blocks bad captures (`RECONSTRUCTION_BLOCKED`) | `app/pipeline/readiness.py` (OpenCV SIFT/ORB, EssentialMat, BFS connected components) | **Working** (1 stale unit test expects old GPS-blocking behavior) |
| **Adaptive Keyframe Preprocessing** | 2-pass sharpness & histogram-delta frame selection, optional CLAHE illumination balancing, optional ONNX dynamic masking (cars/humans) into `masks/` | `app/pipeline/preprocess.py` (OpenCV Laplacian/LAB-CLAHE, ONNX Runtime) | **Fully Working** |
| **SfM Sparse Reconstruction** | COLMAP CUDA SIFT extraction + sequential/quadratic matching + incremental/global/hierarchical mapper + BA refinement, or OpenCV SIFT fallback (`CPUFallbackBackend`) | `app/pipeline/sfm_backend.py`, `app/pipeline/colmap.py`, `app/pipeline/sfm.py` | **Working** (BA falls back to CPU Ceres inside COLMAP 4.2 binary) |
| **Dense Stereo Reconstruction** | COLMAP `image_undistorter` -> `patch_match_stereo` (baseline-filtered geometric pairs) -> `stereo_fusion` (adaptive min-pixels, OOM retry fallback) + Open3D SOR; or CPU LK optical-flow + `StereoSGBM` fallback | `app/pipeline/dense_backend.py`, `app/pipeline/dense.py` (COLMAP CUDA PatchMatch, Open3D, OpenCV SGBM) | **Working** |
| **Surface Meshing & Repair** | COLMAP `poisson_mesher` (primary, `depth=10`, `trim=7`) with `delaunay_mesher` fallback + Open3D Screened Poisson; removes unobserved faces (`> quantile`/`max_support_m`), filters tiny components, quadric decimation (`<= 160k`), Taubin smoothing | `app/pipeline/surface.py`, `app/pipeline/mesh.py` (COLMAP, Open3D, Trimesh) | **Working** |
| **UV Texture Mapping** | Primary `colmap mesh_texturer` with MRF view smoothing, photometric color adjustment & OpenCV Telea seam inpainting; fallback `aakarTextureBackend` using Open3D `RaycastingScene` occlusion + UV atlas packing | `app/pipeline/texture.py` (COLMAP MRF texturer, Open3D Raycasting, OpenCV Telea) | **Working** |
| **Georeferencing & GCP Alignment** | Precedence: `CONTROL` GCPs (`>= 4`) -> `RTK_FLOAT` -> `GNSS_SINGLE` + `BAROMETER`. Robust RANSAC Sim(3) (`Umeyama`) to UTM (`EPSG:326xx`/`327xx`). Rejects collinear trajectories into `RELATIVE` mode | `app/pipeline/georef.py`, `app/pipeline/control_geometry.py`, `app/pipeline/sensor_fusion.py` (`pyproj`, `scipy`, `numpy`) | **Working** (GNSS/RTK/Barometer & GCP); IMU orientation fusion **Blocked** |
| **3D Semantic Segmentation** | Multi-view 2D `LRASPP MobileNetV3-Large` ONNX inference on up to 50 views projected via SfM poses into 3D mesh faces & dense points; height/color heuristic fallback | `app/pipeline/semantic.py`, `app/pipeline/semantic_model.py` (ONNX Runtime, NumPy, SciPy `cKDTree`, NetworkX) | **Partially Working** (ONNX inference/projection works; epoch-2 weights low accuracy; `temporally_confirm_dynamics` & `smooth_boundaries` placeholders; `cloud.las` path bug) |
| **Multi-Format Exports** | Exports `cloud_relative.ply`, `cloud_metric.ply`, `cloud.las` (CRS + semantic class), `model.glb`, `model.gltf`, `model.obj`+MTL, `dsm.tif`, `ortho.tif`, optional `model.fbx` (via Blender), `manifest.json` (SHA-256), `deliverables_matrix.json`, `artifacts.zip` | `app/pipeline/exports.py` (`trimesh`, `laspy`, `rasterio`, `pyproj`) | **Working** (FBX implemented but not executed: Blender absent; `export_geojson` stub) |
| **Viewer Representation Packaging** | Generates browser-safe `sparse.ply`, `cameras.json`, voxel-downsampled `dense_display.ply` (`<= 200k`), `confidence_mesh.ply`, and `semantic_mesh.ply` | `app/pipeline/viewer_artifacts.py` | **Fully Working** |
| **Independent Spatial Validation** | Post-mission RMSE (3D, Horizontal, Vertical) against `CHECKPOINT` CSV rows (`EXPLICIT` or `CLOSEST_SURFACE`), checks vertical datum compatibility, SIH pass rule `RMSE_3D <= 1.0 m` (`>= 4` checkpoints) | `app/pipeline/accuracy_validation.py`, `app/main.py` (`/checkpoints`, `/run-validation`, `/validation`) | **Implemented & Unit-Tested** (No field dataset with external checkpoints yet validated) |
| **Web 3D Workspace & Dashboard** | Multi-project/mission management, 4-step upload wizard, SSE live progress + cancel/retry, Three.js multi-layer viewer, 5 measurements, 4 camera modes, Quality/Export pages, 17 UI themes | `frontend/src/*` (React 19, Three.js, Recharts) | **Partially Working** (`/analytics` & `/models` placeholder routes; `projects.js` template literal bug; heatmap artifacts not produced by `runner.py`) |
| **Terrain DTM & Surface Heatmaps** | Progressive Morphological Filter DTM rasterizer (`dtm.py`) & per-face heatmap exporter (`heatmap_engine.py`) | `app/pipeline/dtm.py`, `app/pipeline/heatmap_engine.py` | **Unwired / Partial** (Not called by `runner.py`; visibility heatmap is mocked all-1s; Geo Error is `NOT_VERIFIED`) |

---

## 4. COMPUTER VISION AND 3D RECONSTRUCTION

### Video Ingestion & Frame Extraction (`app/pipeline/preprocess.py`, `app/schemas.py`)
- Videos (`MP4`, `MOV`) are read frame-by-frame via OpenCV (`cv2.VideoCapture`). **`ffmpeg` is not used** in the extraction pipeline (and is not installed on the local Windows host).
- If `flight.json` is omitted, `schemas.derive_metadata_from_video()` reads resolution/FPS/frame-count via `VideoCapture` and constructs synthetic `flight.json` + approximate intrinsics.
- Two extraction passes run in `preprocess.py:extract()`:
  - **Pass 1 (Scoring):** Walks the video, decoding candidate frames every `sample_interval` (target ~600 samples for analysis, downscaled to `width=640`). Computes Laplacian variance (`sharpness`) and HSV/RGB histogram L1 difference vs the previous kept sample (`content_change`).
  - **Blur & Deduplication Gates:** Rejects frames below adaptive blur floor (`blur_floor`, skipping frames under `min_blur`), tracks `blur_rejections`, and skips near-duplicate static frames unless time/interval threshold passes.

### Keyframe Selection & Image Preprocessing (`app/pipeline/preprocess.py`, `app/pipeline/profiles.py`)
- **Pass 2 (Extraction):** Selects up to `max_frames` (clamped from UI/options, e.g., `FAST_QUALITY_V1` uses `sfm_budget = 250`, `max_width = 1600`, `jpg_quality = 92`) uniformly from sharp high-score keyframes across the video timeline.
- Writes full-resolution (or `originals_dir`) PNG/JPG frames into `work/originals/` and resized/preprocessed frames into `work/frames/`.
- **Illumination Normalization:** Applies **CLAHE** (`cv2.createCLAHE`) on the L channel in LAB color space on extracted SfM frames to stabilize SIFT keypoints under varying drone exposure.
- **Dynamic Object Masking:** If `models/semantic/model.onnx` loads, runs downscaled ONNX inference per selected keyframe (`width=512` for speed) and masks out `MOVING_CAR` and `HUMAN` pixels (`0` in single-channel PNG inside `work/masks/<frame>.png`, `255` static background), preserving full binary masks for COLMAP `--ImageReader.mask_path` and texturing.

### Camera Calibration & Undistortion (`app/camera.py`, `app/schemas.py`, `app/pipeline/runner.py`)
- `CameraModel` supports `PINHOLE`, `SIMPLE_RADIAL`, `RADIAL`, `OPENCV`, and `OPENCV_FISHEYE`, tracking `CalibrationSource` (`EXPLICIT`, `ESTIMATED`, `CALIBRATED`, `APPROXIMATED`) and `CalibrationState` (`CALIBRATED`, `ESTIMATED`, `UNKNOWN`).
- When explicit `intrinsics.json` or `flight.json["camera_intrinsics"]` is absent (e.g., video-only uploads), `schemas.intrinsics()` sets an `APPROXIMATED` `SIMPLE_RADIAL` / `PINHOLE` model using a `60 deg` horizontal FOV heuristic (`fx = fy = width / (2 * tan(30 deg))`, `cx = w/2`, `cy = h/2`) and `CalibrationState.ESTIMATED` — instructing COLMAP BA to refine focal length (`--Mapper.ba_refine_focal_length 1`) and radial params (`--Mapper.ba_refine_extra_params 1`).
- If `camera.distortion` is non-zero, `runner.py` uses `camera.Undistorter` (`cv2.initUndistortRectifyMap` or `cv2.fisheye`) prior to SfM and replaces `frames_dir` / `originals_dir` / `active_camera` with the undistorted `PINHOLE` equivalents.

### Feature Detection, Matching & Camera Pose Estimation (`app/pipeline/colmap.py`, `sfm_backend.py`, `sfm.py`)
- **Primary (`COLMAPBackend`):**
  1. `colmap feature_extractor` (`--ImageReader.single_camera 1`, `--FeatureExtraction.use_gpu 1` when CUDA detected, `--SiftExtraction.max_num_features 4096` for `FAST_QUALITY`, `--ImageReader.mask_path work/masks` if present).
  2. `colmap sequential_matcher` with profile overlap (`SMALL: 8`, `MEDIUM: 15`, `LARGE: 25`, `VERY_LARGE: 35`, `FAST_QUALITY: 12`), `--SequentialMatching.quadratic_overlap 1`, `--FeatureMatching.use_gpu 1`, and loop detection enabled (disabled on `FAST_QUALITY`).
  3. **Mapping Strategy:** `FAST_QUALITY` triggers `GLOBAL_FAST`: `colmap view_graph_calibrator` followed by `colmap global_mapper` (`ba_num_iterations=3`, `ba_ceres_max_num_iterations=60`, `--GlobalMapper.gp_use_gpu 1`, `--GlobalMapper.ba_ceres_use_gpu 1`). Larger standard profiles use `hierarchical_mapper` (`>=2000` frames) or incremental `mapper`. Note: Because `COLMAP 4.2.0` Windows build lacks CASPAR CUDA BA (`caspar_available == False` verified in logs/code path), bundle adjustment runs on CPU Ceres.
- **Fallback (`CPUFallbackBackend` -> `app/pipeline/sfm.py`):** OpenCV SIFT (`4000` features) + Lowe's ratio test (`0.72`) + `findEssentialMat` + `recoverPose` initialization on best baseline pair, followed by sequential `solvePnPRansac` and multi-view linear triangulation (with `0.8 deg` minimum triangulation angle filter). Note: `sfm.py` lacks global Bundle Adjustment.

### Dense Reconstruction (`app/pipeline/dense_backend.py`, `app/pipeline/dense.py`)
- **Primary (`ColmapPatchMatchBackend`):**
  1. `colmap image_undistorter` (`max_image_size`: `1600` Quality, `1200` Balanced/FastQuality, `960` Fast) into `work/dense/`.
  2. Builds custom baseline-filtered `work/dense/stereo/patch-match.cfg` selecting up to `6` top baseline-weighted source images per reference view (`min_b = 0.02 * median_baseline`, rejecting near-zero-parallax neighbors).
  3. Runs `colmap patch_match_stereo` (`window_radius=7`, `num_iterations=5`, `geom_consistency=true` on Quality/Balanced/FastQuality, `geom_consistency=false` on Fast, `filter_min_ncc=0.03`). Automatically steps down profiles (`QUALITY -> BALANCED -> FAST`) if COLMAP exits with an error (e.g. VRAM OOM).
  4. Runs `colmap stereo_fusion` (`max_reproj_error=3.5`, `max_depth_error=0.04`, `max_normal_error=25`, `min_num_pixels=3` — automatically retrying with `min_num_pixels=2` if fewer than `10,000` points fuse).
  5. Exports `dense_raw.ply` and applies Open3D `remove_statistical_outlier(nb_neighbors=20, std_ratio=2.0)`.
- **Fallback (`CPUFallbackDenseBackend` -> `app/pipeline/dense.py`):** Samples up to `12` pairs, tracks `8000` GFTT points via bidirectional PyrLK optical flow + computes OpenCV `StereoSGBM_create` (`SGBM_3WAY`) with left-right consistency check (`< 1.5 px`) and spherical radius filtering.

### Depth Estimation (`app/pipeline/depth.py`)
- PatchMatch generates `.bin` geometric depth & normal maps internally inside COLMAP (`work/dense/stereo/depth_maps`, `normal_maps`).
- `app/pipeline/depth.py` provides an *optional* learned depth path if a user supplies a custom ONNX model (`[1,3,H,W] -> [1,1,H,W]` positive Z-depth) on `CPUExecutionProvider`. Every 3rd pose is inferred, median-scale aligned against projected sparse SfM points, unprojected to 3D, and saved to `inferred_depth_regions.npz` with `fused_into_measured_mesh = False` so learned estimates are never mixed into measured photogrammetric geometry. **No depth ONNX model is bundled or downloaded in `models/`.**

### Point-Cloud Processing, Mesh Generation & Texturing (`surface.py`, `mesh.py`, `texture.py`, `viewer_artifacts.py`)
- **Poisson / Delaunay Meshing (`ColmapDelaunayMeshBackend`):** First attempts `colmap poisson_mesher` (`--PoissonMeshing.depth 10`, `--PoissonMeshing.trim 7`) on COLMAP's `fused.ply` (using estimated/fused normals); falls back to `colmap delaunay_mesher` if Poisson fails.
- **CPU Meshing (`Open3DPoissonMeshBackend`):** Open3D normal estimation (`max_nn=30`) + `create_from_point_cloud_poisson(depth=8..9)` + quantile density trim + `prune_unobserved_surface`.
- **Anti-Hallucination & Smoothing (`surface.py`):** Trims triangles whose centroids lie further than `max_support_m` (derived from NN dense cloud 75th–99th percentiles, minimum `0.15m`) or have extreme edge lengths (`> max(5*median, 2.5m)`), removes disconnected micro-components (`< 1%` or `< 30` faces), decimates via Open3D quadric decimation to `<= 160,000` triangles, and runs `3`-iteration Taubin smoothing. Labels quality `CONNECTED_SURFACE_ESTIMATE` vs `FRAGMENTED_SURFACE`.
- **Texture Mapping (`texture.py`):** Primary `ColmapMeshTexturerBackend` converts textured PLY/OBJ -> Trimesh, computes valid UV face fraction, and runs OpenCV Telea inpainting (`inpaint_radius=15`) over black seams (`RGB <= 15`) on texture maps. Fallback `aakarTextureBackend` scores each face against all registered poses (`dot(normal, ray) * cos / distance^2`, optional Open3D `RaycastingScene` occlusion check, dynamic mask rejection) and builds a grid-packed `texture.png` atlas.

### Georeferencing, GPS, IMU & 3D Model Export (`georef.py`, `sensor_fusion.py`, `exports.py`, `dtm.py`)
- **Georeferencing (`georef.py`):** Maps WGS84 lat/lon to local UTM (`EPSG:32600 + zone` N, `32700 + zone` S), translates to local ENU origin `absolute_coords[0]`, optionally applies linear-interpolated `rtk.csv` corrections and `barometer.csv` relative elevations, checks trajectory spread (`SVD eig[0] >= 0.5`, `eig[1]/eig[0] >= 0.015`), and solves RANSAC `Sim(3)` alignment (`scale, R, t`) via `sensor_fusion.robust_position_alignment`. If `checkpoints.csv` contains `>= 4` `CONTROL` rows with explicit `recon_x/y/z`, `CONTROL` alignment takes precedence.
- **IMU Processing (`sensor_fusion.py`):** `check_orientation_fusion_safety()` **explicitly blocks orientation fusion** (`ORIENTATION_FUSION_BLOCKED`) whenever time-offset/extrinsic calibration and observable trajectory conditions aren't satisfied; `runner.py` logs a warning that `imu.csv` is archived only and not fused.
- **DTM Generation (`dtm.py`):** Progressive Morphological Filter + linear grid interpolation + tiled raster writer exists (`app/pipeline/dtm.py`) and passes unit tests (`test_dtm.py`), **but is NOT called anywhere in `runner.py` or `exports.py`**.
- **Exports (`exports.py`):** Produces `pointcloud/cloud_relative.ply`, `pointcloud/cloud_metric.ply` (if georeferenced), `pointcloud/cloud.las` (LAS 1.2 format 3 with `CRS.from_epsg` and semantic classification), `mesh/model.glb`, `mesh/model.gltf`, `mesh/model.obj` (+ `.mtl` + textures verified portable in tempdir), `geospatial/dsm.tif` & `ortho.tif` (deflate GTiff), and `FBX` (status `"IMPLEMENTED_NOT_EXECUTED: Blender missing"` locally). GeoJSON structure export (`export_geojson`) is an empty `pass` stub.

---

## 5. AI MODELS

| Model File | Architecture & Task | Verified Training / Checkpoint Metadata | Input / Output Shape | Providers & Runtime Status |
| :--- | :--- | :--- | :--- | :--- |
| `models/best_model.pth` (`38,990,611 B`) | `LRASPP MobileNetV3-Large` (PyTorch training checkpoint for UAVid 8-class aerial semantic segmentation) | `epoch: 2`, `miou: 0.313895877`, classes: `['Clutter', 'Building', 'Road', 'Tree', 'Low Vegetation', 'Moving Car', 'Static Car', 'Human']`, `crop: 512`, `batch_size: 2`, timestamp `2026-09-18T21:39:30` | `NCHW` RGB float `[0,1]` ImageNet-normalized | PyTorch CPU (`torch==2.10.0+cpu` locally) — training checkpoint only |
| `models/last_model.pth` (`38,990,611 B`) | Identical snapshot (`epoch: 2`, `miou: 0.313895877`) | Same as above (`319` state dict tensors) | Same | Training checkpoint only |
| `models/semantic/best_model.pt` (`13,088,016 B`) | Inference-only `state_dict` (`319` tensors, `backbone.backbone.*`) | No embedded epoch/metric metadata | Same | Loaded on CPU if `.pt` exported; runtime uses `.onnx` |
| `models/semantic/model.onnx` (`12,871,906 B`) + `model.onnx.data` (`12,825,696 B`) | Exported ONNX graph of `LRASPP MobileNetV3-Large` (`scripts/semantic/export_onnx.py`) | Runtime loads `models/semantic/model.onnx` in `preprocess.py` & `semantic.py` | Input: `'input'` `['batch_size', 3, 'height', 'width']` float; Output: `'output'` `['batch_size', 'Resizeoutput_dim_1', 'height', 'width']` | Loaded actively via `onnxruntime==1.23.2` (`CPUExecutionProvider` on host; requests `['CUDAExecutionProvider', 'CPUExecutionProvider']`) |
| `models/semantic_model.onnx` (`12,871,906 B`) | Duplicate ONNX copy at `models/` root | Identical I/O schema; verified load OK via `onnxruntime` | Same | Unused duplicate of `models/semantic/model.onnx` |
| `weights/yolov8s-seg.pt` *(optional)* | Ultralytics YOLOv8s-Seg instance segmentation | Referenced in `scripts/download_models.py` & `requirements-models.txt` | N/A | **Not downloaded / not present**; requires `ALLOW_TRUSTED_PT=1` & manual install |
| Depth ONNX *(optional user-supplied)* | Any `NCHW` -> `1x1xHxW` positive depth ONNX | Configured via `options["depth_model"]` (`app/pipeline/depth.py`) | Fixed `32 <= H,W <= 2048` | **Not bundled / not present** |

- **Download Locations:** No automated model download occurs at startup except optional `scripts/download_models.py` (`YOLO("yolov8s-seg.pt")` from Ultralytics Hub). Training script `scripts/semantic/train.py` expects local UAVid dataset directory for training `LRASPP MobileNetV3-Large` (`weights="DEFAULT"` pretrained backbone downloaded by Torchvision during training).
- **CPU/GPU Usage & VRAM:** On the audit host, `torch==2.10.0+cpu` (`torch.cuda.is_available() == False`) and `onnxruntime==1.23.2` (`CUDAExecutionProvider` absent) run **all AI inference on CPU** (~22–40 s per mission for `<= 50` semantic views + preprocessing mask checks). GPU VRAM consumption of the neural models could **not** be measured under CUDA on this host due to CPU-only wheels; GPU memory pressure is instead driven by **COLMAP CUDA SIFT & PatchMatch Stereo** inside the 4 GB RTX 3050.
- **Model Limitations:**
  1. `best_model.pth` only completed **2 training epochs** (`mIoU = 0.314` on UAVid validation split), and `models/semantic/semantic_confusion_matrix.json` is empty (`{"mIoU": 0.0, "classes": {}}`).
  2. Drone scenes outside UAVid's urban street view (e.g., rural stone ruins, US suburban roofs) suffer domain shift without scene-specific ground-truth validation.
  3. `SemanticPipeline.temporally_confirm_dynamics()` currently implements a placeholder **logical OR** across observations (`np.logical_or.reduce`) rather than multi-view consistency filtering (`semantic_model.py` docstring explicitly flags it as a placeholder).
  4. `semantic.smooth_boundaries()` has an empty loop (`pass`) to save CPU.

---

## 6. BACKEND

### FastAPI Endpoints (`app/main.py` — 29 Routes Verified)
- **System & Health:**
  - `GET /favicon.ico` -> 204 empty
  - `GET /api/system/info` -> Disk usage, CPU/RAM %, Python version, `colmap` on PATH
  - `GET /api/health` -> Queue status (`local` vs `rq`), capabilities (`colmap`, `fbx`, `segmentation`, `custom_pt_allowed`), upload limit (`8 GiB`)
- **Projects:**
  - `GET /api/projects`, `POST /api/projects`, `GET /api/projects/{pid}`, `PATCH /api/projects/{pid}`, `DELETE /api/projects/{pid}` (soft archive via `archived_at`), `POST /api/projects/{pid}/restore`, `GET /api/projects/{pid}/missions`
- **Missions / Jobs Lifecycle:**
  - `POST /api/jobs` (multipart upload: `video` required; `gps`, `flight`, `imu`, `barometer`, `rtk`, `intrinsics`, `checkpoints` optional; creates DB row & dispatches to RQ or `ThreadPoolExecutor(1)`)
  - `GET /api/jobs` (latest 100 jobs + computed `representations` for completed jobs), `GET /api/jobs/{jid}`, `DELETE /api/jobs/{jid}`
  - `POST /api/jobs/{jid}/cancel`, `POST /api/jobs/{jid}/retry` (wipes `work/` & re-queues — *note: does not submit to `local_pool` when `REDIS_URL` is empty!*)
  - `GET /api/jobs/{jid}/events` (SSE stream tailing `work/events.jsonl` + 1s heartbeat)
- **Deliverables, Viewer & Spatial Analytics:**
  - `GET /api/jobs/{jid}/files`, `GET /api/jobs/{jid}/files/{filename:path}` (path-traversal guarded)
  - `GET /api/jobs/{jid}/representations` (returns descriptors & URLs for `sparse`, `dense`, `mesh`, `textured`, `semantic`, `confidence`; returns `409` if job not `completed`)
  - `GET /api/jobs/{jid}/download` (`artifacts.zip`), `GET /api/samples/{filename}`
  - `GET /api/jobs/{jid}/map-data` (converts GPS + SfM trajectory UTM poses back to WGS84 for Leaflet/Map views)
  - `GET /api/jobs/{jid}/heatmaps/{metric}`, `GET /api/jobs/{jid}/heatmaps/{metric}/metadata`
- **Spatial Accuracy Validation:**
  - `GET /api/jobs/{jid}/validation`, `GET /api/jobs/{jid}/surface-validation`
  - `POST /api/jobs/{jid}/checkpoints` (CSV validation <= 10 MB, stores `inputs/checkpoints.csv`)
  - `POST /api/jobs/{jid}/run-validation` (computes `outputs/validation/validation_report.json` + `.txt`)
- **SPA Fallback & Static Mount:**
  - Custom `404` handler serves `web/index.html` for valid SPA root routes; `app.mount("/", StaticFiles(directory=ROOT / "web", html=True))`.

### Processing Services & Job Management
- **Local Mode (`REDIS_URL == ""`):** Uses `local_pool = ThreadPoolExecutor(max_workers=1)` inside `app/main.py`. Only 1 reconstruction runs at a time; on FastAPI server restart, `lifespan()` marks any previously `running`/`queued` jobs as `failed` (`"Local server restarted before job finished. Submit again."`).
- **Distributed Mode (`REDIS_URL` set):** Enqueues `app.worker.process_job` into Redis Queue `"reconstruction"` (`job_timeout=86400`), executed by `python -m app.worker`.
- **Heartbeat & Cancellation (`app/worker.py`):** A daemon thread polls DB every `3s` updating `Job.updated` (to avoid `main.py`'s `90s` stale-worker auto-fail guard) and watching for `status == "cancelling"`. Upon cancellation, it terminates child processes (`colmap.exe`) recursively via `psutil` and raises `JobCancelledError`.

### Database Schema (`app/db.py` vs `alembic/`)
- **`projects` table:** `id` (String 36 PK), `name` (String 160), `description` (String 1000), `location` (String 160), `created_at` (Float), `updated_at` (Float), `archived_at` (Float nullable).
- **`jobs` table:** `id` (String 36 PK), `project_id` (String 36 nullable, FK `projects.id`), `name` (String 160), `status` (String 24), `stage` (String 8), `progress` (Float), `message` (String 2000), `created` (Float), `updated` (Float), `readiness_status` (String 24), `readiness_score` (Float), `readiness_report_path` (String 255), `options` (JSON), `report` (JSON).
- **Schema Drift Note:** `alembic/versions/` only defines `jobs` + readiness columns (`586987a4bb10`), whereas `projects` and `jobs.project_id` are created by `init_db()` via SQLAlchemy `create_all()` + raw `ALTER TABLE jobs ADD COLUMN project_id VARCHAR(36)` + auto-seeding `default-legacy-project`.
- **Default SQLite File (`data/jobs.db`):** Configured with `PRAGMA journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=5000`. Current inspection found **5 projects** and **12 jobs**.

### File & Error Management
- Each job lives at `DATA/{jid}/` containing `inputs/` (uploaded video & telemetry), `work/` (`frames/`, `originals/`, `masks/`, `colmap.db`, `sparse/`, `sparse_txt/`, `dense/`, `events.jsonl`, `colmap.log`, `artifacts.zip`), and `work/outputs/` (`mesh/`, `pointcloud/`, `geospatial/`, `semantic/`, `sparse/`, `reports/`, `manifest.json`, `mission_report.json`). `S3_ENDPOINT` triggers `storage.upload_job()` on completion.
- `get_job()` physically checks for `model.glb`/`mesh.glb`; if absent on a `completed` row, it mutates the DB status to `failed` (`"Job marked completed but physical GLB artifact is missing."`). Optional `API_TOKEN` enforces Bearer/Basic authentication across all routes via middleware.

---

## 7. FRONTEND

### Architecture & Routes (`frontend/src/App.jsx`, `layouts/MainLayout.jsx`)
React 19 SPA with `BrowserRouter`, wrapped in `ThemeProvider` (`ThemeContext.jsx`, 17 themes stored in `localStorage`) and `MainLayout.jsx` (sidebar navigation + `/api/health` poller every 15s + top `+ New Reconstruction` bar).

| Route | Component / Status | Functionality |
| :--- | :--- | :--- |
| `/` | `Dashboard.jsx` | KPI cards (`TOTAL MISSIONS`, `ACTIVE/QUEUED`, `COMPLETED`, `FAILED/BLOCKED`), quick-upload card, active/recent missions table (5s polling; contains random synthetic sparkline placeholder) |
| `/new` | `NewMission.jsx` | 4-step wizard (`1. Details`, `2. Upload`, `3. Settings`, `4. Review`): project selector, required `video` + optional GPS/Flight/IMU/Baro/Intrinsics/RTK/Checkpoints, engine preset cards (`FAST_QUALITY` 250f, `CPU Draft` 120f, `HIGH QUALITY` 400f), max frames `10..1500` |
| `/projects` | `ProjectList.jsx` | Project cards grid + `Create New Project` modal |
| `/projects/:projectId` | `ProjectDetail.jsx` | Project header, edit/archive/restore actions, Missions & Reports tabs (**partially broken by `api/projects.js` bug**) |
| `/missions/:jobId` | `MissionDetail.jsx` | Live SSE progress bar (`/api/jobs/{jid}/events`), Cancel Mission button, Retry Failed button, processing telemetry & quality summary, links to Workspace/Quality/Exports & ZIP download |
| `/workspace` & `/workspace/:jobId` | `MissionSelector.jsx` / `Workspace.jsx` | Full-viewport 3D inspection suite (`AAKARViewer`, left toolbar for Camera Modes `ORBIT`/`FOCUS`/`WALK`/`FLY`, 5 Measurement tools, Layer switcher, Walk/Fly D-pad overlay) |
| `/quality` & `/quality/:jobId` | `MissionSelector.jsx` / `Quality.jsx` | Input Quality, Overlap & Connectivity, Reconstruction Quality, Geospatial Accuracy cards, and warning/limitation list |
| `/exports` & `/exports/:jobId` | `MissionSelector.jsx` / `Exports.jsx` | Scans `/api/jobs/{jid}/files` across 12 deliverable cards (`PLY`, `GLB`, `GLTF`, `OBJ`, `Semantic PLY`, `Cameras JSON`, `Deliverables Matrix`, `Mission Report`, `FBX`, `LAS`, `DSM GeoTIFF`, `Orthomosaic`) |
| `/settings` | `Settings.jsx` | Appearance theme picker, default profile selector (`localStorage`), API/Worker/COLMAP diagnostics |
| `/analytics`, `/models` | **Placeholder `<Placeholder>`** | Defined in `App.jsx` (`Flight Analytics`, `AI Models`); render `"Under active reconstruction..."` only |

### 3D Viewer & Scientific Panels (`viewer.js`, `CameraController.js`, `AAKARViewer.jsx`, `HeatmapPanel.jsx`)
- **`viewer.js` (`Three.js 0.186`):** Supports 6 representations with fallback loading (`textured` -> `mesh` -> `dense` -> `sparse` plus `semantic` & `confidence`), `GLTFLoader` + `PLYLoader`, dynamic point-size slider, neutral geometry mode override, ground grid, camera center markers, GLSL `onBeforeCompile` vertex-attribute shader patch (`USE_HEATMAP` / `heatmapOpacity`), and **5 interactive measurement tools** (`distance`, `horizontal`, `vertical`, `xyz`, `area`, plus `surface_area` raycast face selection & metric/relative unit guards).
- **`CameraController.js`:** Implements mutual-exclusive `ORBIT`, `FOCUS` (double-click/`F` raycast zoom-to-point), `WALK` (ground-snapping `eyeHeight=2.0`, falls back to `FLY` if no walkable floor), and `FLY` (pointer drag look + WASD/QE + virtual joystick D-pad).
- **`HeatmapPanel.jsx`:** Right collapsible panel attempting to fetch `/api/jobs/{id}/heatmaps/{metric}` + `/metadata` for `POINT_DENSITY`, `SURFACE_SUPPORT`, `POTENTIAL_CAMERA_VISIBILITY`, `RECONSTRUCTION_RISK`, `GEOMETRIC_ERROR` using `utils/colormaps.js`. Because `runner.py` never runs `heatmap_engine.py`, real mission workspaces return `404 Artifact not found`.

---

## 8. ENVIRONMENT AND INSTALLATION

### Verified Host Versions (Audit Date)
- **Python:** `3.10.0` (`C:\Users\ATHARAV\AppData\Local\Programs\Python\Python310\python.exe`, `[MSC v.1929 64 bit (AMD64)]`)
- **Node / npm:** `Node v21.6.2`, `npm 10.2.4`
- **GPU & Driver:** `NVIDIA GeForce RTX 3050 Laptop GPU` (`4096 MiB` VRAM), Driver `581.95`, `nvidia-smi` CUDA header `13.0`
- **COLMAP:** `COLMAP 4.2.0` (`Commit be5e291 on 2026-08-31 with CUDA`) at `C:\Tools\COLMAP\bin\colmap.exe`
- **Installed Key Python Packages (System Python 3.10):**
  - `fastapi==0.115.6`, `uvicorn==0.34.0`, `sqlalchemy==2.0.36`, `pydantic==2.10.4`, `httpx==0.26.0`, `structlog==24.4.0`, `pytest==7.4.0`
  - `numpy==1.26.4`, `scipy==1.15.1`, `pandas==2.1.4`, `scikit-learn==1.3.1`, `Pillow==11.1.0`
  - `opencv-python==4.10.0.84` (`opencv-contrib-python` not installed)
  - `open3d==0.19.0`, `trimesh==5.1.0`, `pyproj==3.7.1`, `rasterio==1.4.4`, `laspy==2.7.0`
  - `torch==2.10.0+cpu` (`torch.cuda.is_available() == False`), `torchvision==0.25.0`
  - `onnxruntime==1.23.2` (`CPUExecutionProvider` & `AzureExecutionProvider` only; `CUDAExecutionProvider` unavailable)
  - **Absent in Python 3.10:** `redis`, `rq`, `onnx` (note: separate `.venv`, `.venv-old`, `.venv-semantic` directories also exist on disk)
- **Missing External Binaries on Host:** `ffmpeg` (not found on `PATH` — `WinError 2`), `blender` (not on `PATH` — disables FBX export), local `Memurai`/`Redis` not active for current `REDIS_URL=""` local runs.

### Installation & Startup Commands
1. **Backend Local Setup:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
2. **Frontend Build / Dev:**
   ```powershell
   cd frontend
   npm install
   npm run build   # outputs static SPA directly to ../web/
   ```
3. **Start Local Server (Single-Process Mode — currently active pattern):**
   ```powershell
   $env:REDIS_URL = ""
   python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
   *(Or via `.\scripts\start-local.ps1`; full Redis + worker stack via `.\scripts\start-aerorecon.ps1` using Memurai + `.venv`; Docker stack via `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build`.)*

---

## 9. TESTING

### Automated Backend Test Run (`pytest -q`)
Executed cleanly after full inspection (`183` collected tests across `tests/`):
- **Summary:** **169 passed, 14 failed, 21 warnings in 86.14s** (`tests/test_pipeline.py` full end-to-end 60-frame CPU pipeline & export roundtrip **PASSED**).
- **Verified Failures (14 tests across 2 files):**
  1. `tests/test_readiness.py::test_analyze_telemetry` (`1 failure`): Asserts `"Missing mandatory GPS telemetry." in res_missing["blocking_reasons"]`, which now fails because GPS telemetry was changed from mandatory-blocking to optional in `app/pipeline/readiness.py` so video-only uploads succeed.
  2. `tests/test_representations_api.py` (`13 failures` out of 17 tests): Endpoints return `409 Conflict` (`"Representations are available after the job finishes"`) instead of `200 OK` because `app/main.py:get_job()` now checks whether `model.glb`/`mesh.glb` physically exists on disk for completed jobs and forces `status="failed"` if missing, breaking test fixtures that only create `sparse.ply`, `dense_filtered.ply`, or empty dirs without a dummy `.glb`.

### Automated Frontend Test & Lint Run (`npm test`, `npx oxlint src`)
Executed inside `frontend/`:
- **Vitest (`npm test`):** **7 test files: 5 passed, 2 failed | 24 tests: 22 passed, 2 failed (11.49s)**
  - Passing: `src/viewer/CameraController.test.js` (`9/9`), `src/pages/Settings.test.jsx` (`3/3`), `src/pages/Exports.test.jsx` (`2/2`), `src/pages/Quality.test.jsx` (`3/3`), `src/pages/ProjectList.test.jsx` (`3/3`) + 2 passing cases in `HeatmapPanel.test.jsx`.
  - Failed (`2`):
    1. `src/components/viewer/HeatmapPanel.test.jsx` (`handles missing metric reference gracefully` — `Cannot read properties of undefined (reading 'ok')` due to stale `fetch` mock after panel metadata pre-fetch refactor).
    2. `src/pages/NewMission.test.jsx` (`navigates through the wizard steps` — expects `/Video, GPS, and Flight Metadata are required/i`, whereas updated `NewMission.jsx` renders `"Drone video is required."`).
- **Oxlint (`npx oxlint src`):** **Failed to start** on Windows (`Cannot find native binding @oxlint/binding-win32-x64-msvc` / `@oxlint/binding-wasm32-wasi`).

### Actual Reconstruction Experiments & Input Datasets (Observed in `data/` & `data/jobs.db`)

| Job ID (Prefix) / Name | Input Video & Telemetry | Engine / Profile / Budget | Reg. Cams & Counts | Sparse -> Dense -> Mesh | Wall-Clock Time (Stages) | Metric State & Notes |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `197c98da` *Reconstruction 1* | `samples/sample.mp4` (`640x480` 10fps, `6.0s`) + GPS/RTK/Flight | `cpu`, `max_frames=180` | `60 / 60` (`100%`) | `11,325` -> `46,461` -> `102,876v / 203,723f` (O3D Poisson) | `137.5 s` (`SfM 11.8s, Dense 6.6s, Mesh 34.2s, Sem 22.4s, Exp 25.0s`) | `GEOREFERENCED_METRIC`, RTK fit RMSE `0.029 m` (synthetic sample) |
| `mars_hkairport01_quality` *MARS HKairport01* | `201.7s` MARS LVIG derived clip | Imported / Quality (`250` frames) | `250 / 250` (`100%`) | `73,578` -> `6,209` -> `183,777v / 355,173f` (O3D Poisson) | `1296.5 s` internal (`5820s` DB), (`SfM 142.1s, Dense 963.0s`) | `RELATIVE`, `FRAGMENTED_SURFACE`, `HEURISTIC_FALLBACK` |
| `ce4542fb` *10 min 1st* | `benchmark_10min_video.mp4` (`1920x1080` 29.97fps, `600.03s`, `895.5 MB`, loop-pingpong Hampi) + GPS/Flight | `colmap`, `FAST_QUALITY`, `max_frames=230` (`267` selected) | `267 / 267` (`100%`) | `25,648` -> `349,151` -> `23,193v / 46,217f` (Delaunay) | **`1318.8 s` (~22.0 min)** (`Ext 353.8s, SfM 331.1s, Dense 563.7s, Mesh 37.0s, Sem 26.6s`) | `GEOREFERENCED_METRIC`, GPS fit RMSE `0.882 m` (`> 15 min` target failed!) |
| `1d45ee88` *Shingle Roof V1* | `shingle_roof_video.mp4` (`1600x1200` 5fps, `11.0s`, `25.8 MB` DJI) + GPS/Flight | `colmap`, `FAST_QUALITY`, `120` | `55 / 55` (`100%`) | `7,819` -> `719,159` -> `108,280v / 214,791f` (Delaunay) | `395.3 s` (`6.6 min`) | `GEOREFERENCED_METRIC` |
| `683b0c21` *Shingle Roof V2 (Upgraded)* | Same DJI Oblique+Nadir dataset (`55` frames) | `colmap`, `FAST_QUALITY`, `120` | `55 / 55` (`100%`) | `7,795` -> `989,940` -> `80,824v / 160,000f` (COLMAP Poisson) | `495.9 s` (`8.3 min`) (`Ext 36.2s, SfM 35.3s, Dense 310.0s, Mesh 56.8s, Sem 39.6s`) | `GEOREFERENCED_METRIC`, GPS fit RMSE `1.172 m` |
| `f97cc131` *iStock House + Pool V1* | `data/istock/video.mp4` (`768x432` 24fps, `30.0s`, `4.1 MB`, no telemetry) | `colmap`, `FAST_QUALITY`, `180` (`251` selected) | `251 / 251` (`100%`) | `76,158` -> `65,829` -> `5,932v / 11,593f` (Delaunay) | `590.0 s` (`9.8 min`) (`SfM 344.3s`) | `RELATIVE` |
| `9f6e330c` *iStock House + Pool V2 (Upgraded)* | Same `data/istock/video.mp4` (`30.0s`, video-only) | `colmap`, `FAST_QUALITY`, `180` (`251` selected) | `251 / 251` (`100%`) | `75,531` -> `263,098` -> `80,378v / 160,000f` (COLMAP Poisson) | `1122.5 s` (`18.7 min`) (`Ext 234.5s, SfM 594.8s, Dense 186.5s, Mesh 72.8s, Sem 27.9s`) | `RELATIVE` |
| `3680c2b5` *iStock Crane Shot* | `data/istock/video2.mp4` (`768x432` 29.97fps, `27.7s`, `3.4 MB`, video-only) | `colmap`, `FAST_QUALITY`, `180` (`256` selected) | `256 / 256` (`100%`) | `23,824` -> `26,674` -> `1,338v / 2,621f` (Delaunay) | `865.3 s` (`14.4 min`) (`SfM 568.3s`) | `RELATIVE` |
| `34de0483` *Hampi 1*, `7d45eb04` *Hampi 2*, `379a43b6` *Hampi Chariot*, `a791b22d` *Shingle DJI* | `hampi_video.mp4` (`1920x1080` `24.5s`) / early DJI run | `colmap`, `QUALITY`/`FAST_QUALITY` | Interrupted / Blocked | Failed/Cancelled/Blocked | Stuck at Stage `B 32%` (Ceres CPU BA timeout/restart) or Stage `A 10%` (`RECONSTRUCTION_BLOCKED`) | Shows early `QUALITY` stall & strict readiness gate behavior |

**Crucial Finding:** Across all 12 jobs in `data/jobs.db`, `targets.spatial_accuracy.independent_error_m` is `null` (`independent_accuracy_validated: false`) and `targets.processing_time.ten_minute_benchmark_passed` is either `null` or exceeded (`1318.8s > 900s`).

---

## 10. CURRENT PROBLEMS

### Critical Bugs
1. **Broken URLs in `frontend/src/api/projects.js` (Lines 15–37):** `fetchProject`, `updateProject`, `archiveProject`, `restoreProject`, and `fetchProjectMissions` pass unquoted regex literals (`/projects/`, `/projects//restore`, `/projects//missions`) instead of template strings `` `/projects/${id}` ``, breaking `/projects/:projectId` (`ProjectDetail.jsx`).
2. **Stale Job Retry in Local Mode (`app/main.py:410-447`):** `/api/jobs/{jid}/retry` only attempts RQ enqueue (`if REDIS_URL: ...`) and **never calls `local_pool.submit(process_job, jid)`** when `REDIS_URL` is empty. Retried jobs remain stuck in `queued` forever locally.
3. **`semantic.py` LAS Update Path Bug (`app/pipeline/semantic.py:432`):** Looks for `out / "cloud.las"` before `exports.py` runs (and `exports.py` writes to `out / "pointcloud/cloud.las"`). Fortunately, `runner.py:323` passes `point_labels` from `semantic_labels.npz` into `exports.export_all()`, so LAS semantics still get written via `exports.py`.
4. **Alembic vs ORM Schema Drift (`app/db.py` vs `alembic/versions/`):** Alembic migrations omit the `projects` table and `jobs.project_id` column; running `alembic upgrade head` on a fresh DB without `init_db()` leaves schema incomplete.
5. **UTF-8 Mojibake & Broken Icons:** `app/main.py:134` (`Â·`), `frontend/src/components/viewer/HeatmapPanel.jsx:223-224` (`? Data` / `? Metadata` where download arrow symbols corrupted).
6. **Test Drift:** 14 pytest failures (`test_readiness.py` + `test_representations_api.py` due to strict `model.glb` disk check in `get_job`) and 2 Vitest failures (`NewMission.test.jsx`, `HeatmapPanel.test.jsx`).

### Incomplete & Unwired Modules
- `app/pipeline/heatmap_engine.py`, `app/pipeline/dtm.py`, `app/pipeline/doctor.py`, and `app/pipeline/surface_validation.py` are not called by `runner.py` (`app_refs=0`). Frontend `HeatmapPanel.jsx` queries `/api/jobs/{id}/heatmaps/...` and receives `404` on all pipeline outputs; `POTENTIAL_CAMERA_VISIBILITY` in `heatmap_engine.py` is explicitly mocked as all-`1.0`s.
- `/analytics` and `/models` in `frontend/src/App.jsx` render stub `<Placeholder>` views; `Dashboard.jsx:49` uses `Math.random()` for its header sparkline; `Settings.jsx:96` reads `health?.queue?.workers_online` while `/api/health` returns `workers`.
- `semantic_model.py:temporally_confirm_dynamics()` (logical-OR placeholder), `semantic.py:smooth_boundaries()` (`pass`), `exports.py:export_geojson()` (`pass`), `sensor_fusion.py:fuse_orientation()` (blocked), and `FBX` export (Blender not installed locally).

### Performance Bottlenecks & 10-Min Target Gap (`1318.8s` vs `< 900s`)
1. **CPU Ceres Bundle Adjustment (`Stage B`):** Even with `GLOBAL_FAST` (`view_graph_calibrator` + `global_mapper`) and CUDA `feature_extractor`/`sequential_matcher`, COLMAP 4.2.0 Windows lacks CASPAR GPU BA. SfM alone consumed **`331.1s`** on the 10-minute benchmark (`267` frames) and **`594.8s`** on 251-frame iStock video.
2. **Slow CPU Video Seeking/Decoding (`Stage A`):** Without `ffmpeg` hardware decode, reading 17,983 frames of 1080p video via OpenCV Pass 1 + Pass 2 + PNG writes took **`353.8s`** (`~5.9 min`) on the 10-min benchmark (`234.5s` on 30s iStock due to PNG I/O & CLAHE/ONNX mask overhead).
3. **Dense PatchMatch Stereo (`Stage C`):** CUDA PatchMatch consumed **`463.5s`** (`150–508s` across real scenes) on the 4 GB RTX 3050.
4. **CPU-only Python ML Stack:** Both `torch==2.10.0+cpu` and CPU `onnxruntime` leave RTX 3050 Tensor/CUDA cores idle during semantic masking (`preprocess.py`) and 50-view segmentation (`semantic.py`).

### Accuracy & GPU Constraints
- **VRAM Limit (4 GB RTX 3050):** Dense PatchMatch profiles above `1200–1600 px` risk OOM (`ColmapPatchMatchBackend` catches `CalledProcessError` and retries lower profiles); Windows OS/display shares that same 4 GB VRAM.
- **Unvalidated Accuracy & Domain Limits:** Zero real runs have independent survey checkpoint verification (`independent_error_m = None`). Video-only clips rely on an `APPROXIMATED` `60 deg` FOV assumption and yield `RELATIVE` scale (`scale = None`, uncalibrated GPS absent). Textured output quality still suffers from sparse viewpoints, collinear drone segments, or dynamic/reflective surfaces (`WATER`, glass, moving objects).

---

## 11. PREVIOUS DEVELOPMENT DECISIONS

1. **Photogrammetric COLMAP over Neural Splatting (3DGS / NeRF):** Deliberately enforces classical SfM + MVS + Poisson/Delaunay meshing (`"This build uses geometric SfM + stereo, not trained Gaussian Splatting"` in `runner.py:353`) for inspectable triangulated meshes, CAD/GIS interoperability (`LAS`, `GeoTIFF`, `OBJ`), and deterministic failure modes on 4 GB VRAM laptops.
2. **Strict Anti-Hallucination & Scientific Honesty Gates:** `readiness.py` blocks weak geometry (`RECONSTRUCTION_BLOCKED`); `surface.py` trims extrapolated Poisson triangles via support distance; `depth.py` isolates learned monocular depth into `inferred_depth_regions.npz` rather than polluting measured clouds; `georef.py` separates GPS fit RMSE from independent survey checkpoint validation (`accuracy_validation.py`); and `sensor_fusion.py` explicitly refuses uncalibrated IMU orientation fusion.
3. **`FAST_QUALITY` Profile + Global SfM (`global_mapper`) & COLMAP Poisson Upgrade:** Switched from slow incremental `mapper` (`>400` frames timing out / stalling UI at `32%` progress) and jagged raw `delaunay_mesher` to `FAST_QUALITY_V1` (`<= 250` frame cap, `global_mapper`, live COLMAP stdout `num_reg_frames` progress hook) and `colmap poisson_mesher` + `160k` quadric decimation + Taubin smoothing + `mesh_texturer`.
4. **ONNX Runtime Isolation over Raw `.pt` Inference:** Semantic models are exported to ONNX (`ALLOW_TRUSTED_PT=0` default) to eliminate pickle arbitrary-code risks and decouple heavy `torch` dependencies (`requirements-semantic.txt` / `.venv-semantic`) from lightweight serving images.
5. **Local `ThreadPoolExecutor(1)` Mode:** Allowing `REDIS_URL=""` to bypass Redis/RQ/MinIO enabled rapid Windows localhost development without Docker or Memurai.

---

## 12. NEXT DEVELOPMENT STEPS

### What Should Be Implemented Next (Prioritized)
1. **Immediate Bug Fixes:**
   - Fix broken `/projects/` literal URLs in `frontend/src/api/projects.js` using template strings (`` `/projects/${id}` ``, etc.).
   - Wire `local_pool.submit(process_job, jid)` into `app/main.py:retry_job()` when `not REDIS_URL`.
   - Update stale unit test assertions/fixtures (`tests/test_readiness.py`, `tests/test_representations_api.py`, `NewMission.test.jsx`, `HeatmapPanel.test.jsx`) so CI/local test suites reflect current optional-GPS & `model.glb` behavior honestly.
   - Sync Alembic migrations with `app/db.py` (`Project` model + `jobs.project_id`).
2. **Speed Optimization to Meet `< 15 min` on 10-Min Video (`currently 22.0 min`):**
   - Install `ffmpeg` (with NVIDIA NVDEC or fast keyframe scene/interval seek) and JPEG frame caching instead of slow Python OpenCV frame-by-frame PNG decode/encode during `Stage A` (`currently 354s` -> target `< 30s`).
   - Tune `FAST_QUALITY` SfM frame cap (`120–160` adaptive keyframes for `global_mapper`) and verify CPU Ceres thread tuning (`--GlobalMapper.ba_ceres_num_threads`) or compile COLMAP with CUDA/cuDSS Ceres if feasible on Windows.
   - Install CUDA-enabled `onnxruntime-gpu` (matching CUDA 12/13 runtime) or keep batched `512px` semantic inference lightweight.
3. **Wire Existing Finished Modules & Fix UI Gaps:**
   - Decide whether to wire `heatmap_engine.py` (replacing mocked visibility or clearly marking unavailable) and `dtm.py` into `runner.py` Stage `F`, OR remove dead heatmap requests from `HeatmapPanel.jsx`.
   - Fix `Settings.jsx` queue worker count field mismatch and implement or remove `/analytics` & `/models` placeholder routes.
4. **Accuracy Validation & Semantic Model Upgrade:**
   - Run at least one benchmark dataset containing held-out ground-truth survey checkpoints (`checkpoints.csv`) and/or reference terrestrial LiDAR mesh (`surface_validation.py`) to verify the `<= 1 m` RMSE target end-to-end.
   - Train `scripts/semantic/train.py` beyond 2 epochs (`mIoU > 0.65`), populate `semantic_confusion_matrix.json`, and implement multi-view vote confirmation in `temporally_confirm_dynamics()` + adjacency smoothing in `smooth_boundaries()`.

### What Should NOT Be Rebuilt
- Do **not** rebuild the core `app/camera.py`, `app/pipeline/readiness.py`, `app/pipeline/georef.py`, `app/pipeline/control_geometry.py`, `app/pipeline/accuracy_validation.py`, `app/pipeline/exports.py`, `app/pipeline/viewer_artifacts.py`, or `frontend/src/viewer/viewer.js` + `CameraController.js` foundations — they are clean, well-tested, and scientifically sound.

### Dependencies & Technical Risks
- **Dependencies:** `Exports` & `Representations` depend strictly on `mesh/model.glb` physical presence (`get_job()` gate). `ModelSemanticBackend` depends strictly on SfM `poses` + `K` + `originals/`. `HeatmapPanel` UI depends on generating `outputs/heatmaps/*.json|bin` via `heatmap_engine.py`.
- **Technical Risks:** (a) **4 GB VRAM OOM** when increasing dense image resolution (`> 1600px`) or concurrent COLMAP CUDA kernels; (b) **Scale & Drift in Video-Only Mode** where absent GPS/GCPs leaves `RELATIVE` arbitrary scale and collinear camera motion risks planar/degenerate SfM; (c) **Windows Process/SQLite Locks** if running multiple workers against SQLite instead of Postgres.

---

## 13. CODE REFERENCES

- **Core App & DB:** `app/config.py`, `app/db.py`, `app/storage.py`, `app/schemas.py`, `app/camera.py`, `app/main.py`, `app/worker.py`
- **Pipeline Orchestration & Presets:** `app/pipeline/runner.py`, `app/pipeline/profiles.py`, `app/pipeline/doctor.py`
- **Ingest & Preprocessing:** `app/pipeline/readiness.py`, `app/pipeline/preprocess.py`
- **SfM & COLMAP:** `app/pipeline/colmap.py`, `app/pipeline/sfm_backend.py`, `app/pipeline/sfm.py`
- **Georef & Sensor Fusion:** `app/pipeline/georef.py`, `app/pipeline/control_geometry.py`, `app/pipeline/sensor_fusion.py`, `app/pipeline/time_sync.py`
- **Dense, Depth, Mesh, Texture:** `app/pipeline/dense_backend.py`, `app/pipeline/dense.py`, `app/pipeline/depth.py`, `app/pipeline/mesh.py`, `app/pipeline/surface.py`, `app/pipeline/texture.py`
- **Semantics, DTM, Heatmaps, Validation, Exports:** `app/pipeline/semantic.py`, `app/pipeline/semantic_model.py`, `app/pipeline/dtm.py`, `app/pipeline/heatmap_engine.py`, `app/pipeline/viewer_artifacts.py`, `app/pipeline/exports.py`, `app/pipeline/accuracy_validation.py`, `app/pipeline/surface_validation.py`
- **Frontend:** `frontend/src/App.jsx`, `frontend/src/main.jsx`, `frontend/src/layouts/MainLayout.jsx`, `frontend/src/context/ThemeContext.jsx`, `frontend/src/api/{client,jobs,projects,exports,system}.js`, `frontend/src/pages/{Dashboard,ProjectList,ProjectDetail,NewMission,MissionDetail,MissionSelector,Workspace,Quality,Exports,Settings}.jsx`, `frontend/src/components/viewer/{AAKARViewer,AeroReconViewer,HeatmapPanel}.jsx`, `frontend/src/viewer/{viewer,CameraController}.js`, `frontend/src/utils/colormaps.js`
- **Scripts & ML:** `scripts/semantic/{train,export_onnx}.py`, `scripts/{download_models,export_fbx,verify_fbx,smoke,generate_sample,calibrate_camera}.py`, `scripts/benchmarks/{generate_10min_benchmark,download_shingle_roof_dataset}.py`, `scripts/datasets/convert_*.py`

---

## 14. HARDWARE CONFIGURATION

- **Host Machine:** Dell G15 (`Windows 11`)
- **CPU:** Intel Core i5-12500H
- **GPU:** NVIDIA GeForce RTX 3050 Laptop GPU — **4096 MiB (4 GB) VRAM** (Driver `581.95`, CUDA `13.0` reported by `nvidia-smi`)
- **System RAM:** 16 GB
- **Implications Verified on Host:** Fits `FAST_QUALITY` (`<= 1200–1600 px` undistorted images, `~120–267` frames) reliably in 4 GB VRAM during PatchMatch Stereo; higher budgets/resolutions risk COLMAP CUDA OOM and trigger the `BALANCED -> FAST -> CPU` fallback cascade. Dual-purpose desktop/OS VRAM usage leaves ~3.2–3.5 GB free in practice, and 16 GB RAM restricts parallel Docker/Postgres/worker builds alongside Open3D Poisson/Taubin smoothing of dense clouds > 1M points.

---

## 15. FINAL PROJECT STATUS

| Feature | Status | Implementation Files | Testing Evidence | Remaining Work |
| :--- | :--- | :--- | :--- | :--- |
| **Video Ingestion & Keyframing** | Working (Slow CPU decode) | `app/schemas.py`, `app/pipeline/preprocess.py` | Tested via `test_pipeline.py` & 9+ real jobs (`36–354s` Stage A) | Add `ffmpeg` / NVDEC fast seeking to cut 10-min extract time |
| **Readiness Quality Gate** | Working | `app/pipeline/readiness.py` | 4/5 pass in `tests/test_readiness.py`; real block verified on `a791b22d` | Update `test_analyze_telemetry` for optional GPS rules |
| **COLMAP GPU SfM & OpenCV Fallback** | Working (CPU BA bottleneck) | `app/pipeline/colmap.py`, `sfm_backend.py`, `sfm.py` | `tests/test_sfm_backend.py` pass; 100% cam registration on `683b0c21`, `9f6e330c`, `ce4542fb` | Enable CUDA Ceres / reduce BA cost on >200 frame runs |
| **Dense Stereo & Outlier Filter** | Working | `app/pipeline/dense_backend.py`, `dense.py` | Tested via `test_pipeline.py`; real runs `263k–990k` filtered pts | GPU-monitor VRAM margins at >1600px |
| **Poisson/Delaunay Mesh & Texturing** | Working | `app/pipeline/surface.py`, `mesh.py`, `texture.py` | `tests/test_surface*.py`, `test_texture_occlusion.py` pass; 160k clean meshes on `683b0c21`/`9f6e330c` | Tune smoothness vs sharp architectural edge preservation |
| **Georeferencing & GCP Alignment** | Working (`GPS/RTK/GCP`); IMU Blocked | `app/pipeline/georef.py`, `control_geometry.py`, `sensor_fusion.py` | `tests/test_georef.py`, `test_control_geometry.py`, `test_sensor_fusion.py`, `test_time_sync.py` pass | Wire `time_sync.py` IMU calibration if hardware extrinsics become available |
| **Monocular Depth Estimation** | Optional Stub / Unbundled | `app/pipeline/depth.py` | `tests/test_depth.py` passes (mock ONNX) | Supply/train a real depth ONNX if needed |
| **AI 3D Semantic Segmentation** | Partial / Undertrained | `app/pipeline/semantic.py`, `semantic_model.py`, `scripts/semantic/*` | `tests/test_semantic.py`, `test_semantic_model.py` pass; real inference runs on CPU (`27–40s`) | Retrain >2 epochs (`mIoU>0.65`), implement real temporal dynamics, move `.las` fix |
| **Multi-Format Deliverables Export** | Working (`FBX` & `GeoJSON` excluded) | `app/pipeline/exports.py` | `tests/test_exports.py`, `test_matrix_sanity.py` pass | Install Blender for FBX validation; remove `cloud.las` legacy lookup in `semantic.py` |
| **Spatial Accuracy & Surface Validation** | Code Ready / Unverified on Field Checkpoints | `app/pipeline/accuracy_validation.py`, `surface_validation.py`, `app/main.py` | `tests/test_accuracy_validation.py`, `test_surface_validation.py` pass (synthetic) | Collect & test on mission dataset with surveyed checkpoints/LiDAR reference |
| **DTM & Quality Heatmaps** | Unwired / Mocked Visibility | `app/pipeline/dtm.py`, `heatmap_engine.py`, `app/main.py` | `tests/test_dtm.py`, `test_heatmap.py` pass in isolation | Integrate into `runner.py` Stage F or clean up UI 404 calls; replace mocked visibility |
| **FastAPI Backend & Auth/SSE** | Working (Retry & Alembic Drift Bugs) | `app/main.py`, `app/worker.py`, `app/db.py`, `app/storage.py` | API tests pass except 13 `test_representations_api.py` fixture failures | Fix local retry dispatch, sync Alembic migrations, fix `test_representations_api.py` |
| **React + Three.js Frontend** | Partial (`projects.js` & Test Drift Bugs) | `frontend/src/**` | 22/24 Vitest pass; 2 fail (`HeatmapPanel`, `NewMission`); built SPA in `web/` | Fix `projects.js` URL literals, fix `oxlint` native dep & failing tests, complete/remove placeholders |
| **End-to-End Performance (`<15m`) & Accuracy (`<=1m`)** | **Unmet / Unverified** | Entire pipeline | 10-min benchmark took **`1318.8s` (22.0 min)**; `independent_error_m = None` | Cut ~7+ min from Stage A/B/C and benchmark against survey checkpoints |

### Information That Could Not Be Verified During This Read-Only Audit
1. **GPU VRAM Consumption & Throughput of PyTorch / ONNX Models:** Host `torch==2.10.0+cpu` and `onnxruntime==1.23.2` lack CUDA providers, so GPU VRAM footprints and CUDA acceleration speedups of `LRASPP MobileNetV3-Large` and optional depth ONNX could not be measured.
2. **Real-World Absolute Spatial Accuracy (`<= 1 m`):** No job in `data/jobs.db` includes field survey checkpoints (`checkpoints.csv`) or terrestrial LiDAR ground truth; only GPS Sim(3) fit residuals (`0.03–1.17 m`) were observed.
3. **True `mIoU` & Confusion Matrix Accuracy of `models/semantic/model.onnx`:** `models/semantic/semantic_confusion_matrix.json` is unpopulated (`0.0`), and real-world segmentation precision on `hampi` / `shingle_roof` / `istock` could not be quantitatively scored without labeled ground truth.
4. **FBX Export Roundtrip (`export_fbx.py` / `verify_fbx.py`):** Blender is not installed on the Windows host, so FBX export/verification was not executed.
5. **Distributed Docker Stack (`Postgres` + `Redis` + `RQ` + `MinIO` + `Dockerfile.gpu`):** Not executed on this host (tested only in local SQLite + `ThreadPoolExecutor` + system Python mode; `redis` and `rq` packages are absent in system Python 3.10).
6. **Frontend Linting (`oxlint`):** Native Windows binary binding (`@oxlint/binding-win32-x64-msvc`) failed to load in `frontend/node_modules`, preventing static lint execution.
7. **Playwright / Live Browser End-to-End Tests & Visual Mesh Quality Inspection:** Only Vitest/Pytest suites and saved JSON reports/database metrics were audited; live WebGL rendering of completed jobs was not interactively re-captured in this audit.
8. **Contents of `.venv`, `.venv-old`, `.venv-semantic`:** Verified Python executables exist in all three virtual environments, but individual package trees inside each backup venv were not exhaustively enumerated (runtime diagnostics & tests ran against active system Python 3.10).
