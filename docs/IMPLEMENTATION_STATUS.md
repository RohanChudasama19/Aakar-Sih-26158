# AAKAR / AeroRecon (SIH26158) — Implementation Status Ledger

**Audit Date:** December 14–15, 2026  
**Codebase Build Tier (`app/pipeline/runner.py:387`):** `reduced_fidelity_reference_implementation`  
**Audit Method:** Read-only code inspection, artifact/DB audit (`data/jobs.db`), and live execution of `pytest` and `vitest`.

---

## 1. Executive Summary

| Domain | Health | Key Summary |
| :--- | :--- | :--- |
| **3D Photogrammetry Pipeline** | **Operational (Bottlenecked)** | End-to-end Stage `A`–`F` works on both GPS-tagged & video-only drone footage using COLMAP 4.2.0 CUDA (`SfM` + `PatchMatch` + `Poisson` + `mesh_texturer`), with CPU OpenCV/Open3D fallbacks. 10-min benchmark completed in `1318.8s` (`22.0 min`, missing `< 15 min` target). |
| **AI Semantics & Depth** | **Partial / Undertrained** | `LRASPP MobileNetV3-Large` ONNX loads & projects 2D->3D masks on **CPU only** (`epoch=2`, `mIoU=0.314` in `best_model.pth`; empty `semantic_confusion_matrix.json`). Depth ONNX (`depth.py`) has no bundled weights. |
| **Geospatial & Sensor Fusion** | **Operational (No IMU)** | WGS84 -> UTM (`EPSG:326xx`/`327xx`), RTK, Barometer, and `>=4` GCP alignment work. `imu.csv` is archived only; orientation fusion explicitly raises `ORIENTATION_FUSION_BLOCKED`. Independent accuracy unverified (`None`). |
| **Backend & Database** | **Working (3 Bugs)** | 29 FastAPI routes & SQLite WAL (`data/jobs.db`, 5 projects, 12 jobs) work in local mode. Local `/retry` doesn't dispatch jobs; Alembic migrations lack `projects`/`project_id`; `get_job()` GLB disk check breaks 13 API tests. |
| **Frontend (React + Three.js)** | **Partial (Broken Project Detail API)** | Main workspace, Three.js viewer, 5 measurements, 4 camera modes, upload wizard, and 17 themes work and compile into `web/`. `frontend/src/api/projects.js` has corrupted `/projects/` RegExp literals; `/analytics` & `/models` are placeholders. |
| **Automated Test Suites** | **Failing (Known Drift)** | `pytest -q`: **169 passed, 14 failed** (out of 183). `vitest run`: **22 passed, 2 failed** (5/7 files). `oxlint`: crashes due to missing Windows native binding. |

---

## 2. Feature & Module Implementation Status

| Feature | Status | Implementation Files | Testing & Runtime Evidence | Remaining Work / Gaps |
| :--- | :--- | :--- | :--- | :--- |
| **Video Ingestion & Metadata Synthesis** | **Working** | `app/schemas.py`, `app/pipeline/preprocess.py` | Verified via `test_inputs_api.py`, `test_pipeline.py`, & 10+ completed/tested missions | Replace OpenCV CPU decode loop with `ffmpeg`/NVDEC to reduce `235–354s` Stage A runtime |
| **Readiness Pre-Check Gate** | **Working** | `app/pipeline/readiness.py` | `4/5` pass in `tests/test_readiness.py`; real block verified on `a791b22d` (`10%`) | Update stale assertion in `test_analyze_telemetry` (`Missing mandatory GPS telemetry`) |
| **Dynamic Masking (Preprocess)** | **Working (CPU)** | `app/pipeline/preprocess.py`, `app/pipeline/semantic_model.py` | Verified passing in `test_semantic_model.py::test_preprocess_wires_dynamic_masking` | Enable GPU inference provider; verify mask precision on fast-moving traffic |
| **Sparse SfM (COLMAP + OpenCV Fallback)** | **Working** | `app/pipeline/colmap.py`, `sfm_backend.py`, `sfm.py` | `tests/test_sfm_backend.py` passes; `100%` frame registration in recent jobs (`55/55`, `251/251`, `267/267`) | Enable CUDA Ceres BA (currently CPU Ceres causes `331–595s` SfM stall at Stage `B 32%`) |
| **Dense Stereo (`PatchMatch` + `SGBM`)** | **Working** | `app/pipeline/dense_backend.py`, `dense.py` | Tested via `test_pipeline.py`; produces `263k–990k` filtered points in real runs | Tune PatchMatch runtime (`150–508s`) while protecting 4 GB RTX 3050 from OOM |
| **Surface Meshing (`Poisson` / `Delaunay`)** | **Working** | `app/pipeline/surface.py`, `mesh.py` | `tests/test_surface.py`, `test_surface_hallucination.py` pass; clean `160k`-face meshes on `683b0c21` & `9f6e330c` | Preserve sharp building roof/wall edges better across smoothing/decimation |
| **Mesh Texturing & Inpainting** | **Working** | `app/pipeline/texture.py` | `tests/test_texture_occlusion.py` passes; `textured_face_fraction = 1.0` on COLMAP texturer runs | Optimize runtime/atlas seams on larger oblique scenes |
| **Georeferencing & GCP Fitting** | **Working** | `app/pipeline/georef.py`, `control_geometry.py`, `sensor_fusion.py` | `test_georef.py`, `test_control_geometry.py`, `test_sensor_fusion.py` pass; UTM `GEOREFERENCED_METRIC` on GPS jobs | Reconcile vertical datums; evaluate GCP control workflow on real drone survey |
| **IMU & Time Sync** | **Blocked / Library-Only** | `app/pipeline/sensor_fusion.py`, `time_sync.py` | `test_time_sync.py` & `test_sensor_fusion.py` pass (`ORIENTATION_FUSION_BLOCKED` verified) | Requires hardware time-offset & camera-IMU extrinsic calibration estimator |
| **Semantic Layer (3D Mesh & Cloud)** | **Partial** | `app/pipeline/semantic.py`, `semantic_model.py`, `scripts/semantic/*` | `test_semantic.py` & `test_semantic_model.py` pass; runs ~27–40s on real jobs | Retrain >2 epochs, implement real temporal consistency & MRF smoothing, remove dead `cloud.las` check in `semantic.py:432` |
| **Monocular Depth Inference** | **Optional / Unbundled** | `app/pipeline/depth.py` | `test_depth.py` passes with mock ONNX | Provide real ONNX checkpoint if hole-filling depth regions are desired |
| **Viewer Artifacts** | **Working** | `app/pipeline/viewer_artifacts.py` | All `20` tests pass in `test_viewer_artifacts.py` | Sync `confidence_mesh.ply` per-face coloring with exact nearest-point distances instead of area-sorted ratio heuristic |
| **Multi-Format Exports** | **Working (`FBX` Unexecuted)** | `app/pipeline/exports.py` | `test_exports.py` & `test_matrix_sanity.py` pass | Install Blender in deployment/host for `FBX`; implement `export_geojson()` if structure vectors needed |
| **Independent Accuracy & Surface Validation** | **Ready / Unverified in Field** | `app/pipeline/accuracy_validation.py`, `surface_validation.py` | `17` tests pass in `test_accuracy_validation.py`; `8` pass in `test_surface_validation.py` | Execute on a real dataset possessing surveyed `checkpoints.csv` and reference LiDAR cloud |
| **Terrain DTM & Surface Heatmaps** | **Unwired / Mocked** | `app/pipeline/dtm.py`, `heatmap_engine.py` | `test_dtm.py` (`4`) & `test_heatmap.py` (`4`) pass in isolation (`app_refs=0` in `runner.py`) | Wire into Stage F (`runner.py`) & replace `POTENTIAL_CAMERA_VISIBILITY` all-1s mock |
| **FastAPI API & Workers** | **Working (Bugs Noted)** | `app/main.py`, `app/worker.py`, `app/db.py`, `app/storage.py` | Live server verified; API live/SSE/security/project/cancel tests pass (except `test_representations_api.py`) | Fix `retry_job()` local execution, Alembic migrations, and `test_representations_api.py` fixtures |
| **React Frontend & 3D Workspace** | **Partial** | `frontend/src/**` | `22/24` Vitest pass; prebuilt bundle exists in `web/` | Fix broken URLs in `frontend/src/api/projects.js`, fix stale tests, implement `/analytics` & `/models` |

---

## 3. Pipeline Wiring Matrix (`app/pipeline/`)

| Wired Directly in `runner.py` | Indirect / Helper Only | Standalone (`app_refs = 0`, Unwired) | Fallback Only |
| :--- | :--- | :--- | :--- |
| `readiness.py`, `preprocess.py`, `profiles.py`, `sfm_backend.py`, `georef.py`, `dense_backend.py`, `depth.py`, `mesh.py`, `surface.py`, `texture.py`, `semantic.py`, `semantic_model.py`, `viewer_artifacts.py`, `exports.py` | `colmap.py`, `control_geometry.py`, `sensor_fusion.py`, `time_sync.py` (used by `sensor_fusion` / tests), `accuracy_validation.py` (invoked via API `/checkpoints` & `/run-validation`) | `doctor.py`, `dtm.py`, `heatmap_engine.py`, `surface_validation.py` | `sfm.py` (via `CPUFallbackBackend`), `dense.py` (via `CPUFallbackDenseBackend`), `HeuristicSemanticBackend`, `Open3DPoissonMeshBackend`, `aakarTextureBackend` |

---

## 4. Test & Benchmark Verification Snapshot

- **Python (`pytest -q`):** `169 passed, 14 failed, 21 warnings` (`183` collected, `86.14s`).
  - `tests/test_readiness.py::test_analyze_telemetry` (`1 fail`): Outdated expectation that missing GPS blocks reconstruction.
  - `tests/test_representations_api.py` (`13 fail`): Fixtures lack `model.glb`, causing `get_job()` to downgrade test jobs to `failed` -> HTTP `409`.
- **Frontend (`npm test`):** `5 files passed, 2 files failed` (`22/24` tests pass, `11.49s`).
  - `src/components/viewer/HeatmapPanel.test.jsx` (`1/3 fail`): Stale fetch mock (`Cannot read properties of undefined (reading 'ok')`).
  - `src/pages/NewMission.test.jsx` (`1/1 fail`): Checks outdated error text `/Video, GPS, and Flight Metadata are required/i`.
- **Frontend Linter (`npx oxlint src`):** Blocked (`@oxlint/binding-win32-x64-msvc` missing).
- **10-Min Benchmark (`ce4542fb`, Hampi ping-pong 1080p 600.03s, 267 frames):** `1318.8s` total (**22.0 min**) — Stage A `353.8s`, Stage B `331.2s`, Stage C `564.5s`, Stage D `37.0s`, Stage E `26.6s`, Stage F `5.5s`. Did **not** meet `< 15 min`.

---

## 5. Blocking Technical Debt & Bugs Register

1. **`frontend/src/api/projects.js` (Lines 16–36):** Broken regex literals (`/projects/`, `/projects//restore`, `/projects//missions`) break `ProjectDetail.jsx` (`fetchProject`, `updateProject`, `archiveProject`, `restoreProject`, `fetchProjectMissions`).
2. **`app/main.py:410-447` (`retry_job`):** Does not enqueue to `local_pool` when `REDIS_URL` is unset.
3. **`app/db.py` vs `alembic/versions/`:** `projects` table and `jobs.project_id` exist in ORM/runtime migration but are absent from Alembic version history.
4. **CPU-Only `torch==2.10.0+cpu` & `onnxruntime==1.23.2` on CUDA Laptop:** Forces neural preprocessing & semantic inference onto i5-12500H CPU.
5. **No `ffmpeg` on PATH:** Prevents fast hardware-accelerated keyframe extraction/seeking on long 1080p videos.
6. **Leftover / Stale Workspace Artifacts:** `app/aerorecon.db*` (`0 B`), `app/pipeline/dense_backend.py.bak`, `.venv*` x3, `test_sparse/`, `test_dense*`, `temp.glb` (`51.9 MB`), `web_legacy_rc5/`, `scripts/archive/`, duplicate `models/semantic_model.onnx`.

---

## 6. Explicitly Unverified Scope

The following could **not** be executed or verified during this read-only local audit:
- GPU VRAM telemetry and runtime speedups of PyTorch/ONNX semantic & depth models under `CUDAExecutionProvider` (no CUDA `torch`/`onnxruntime-gpu` wheels installed on host).
- Absolute real-world 3D spatial accuracy against independent survey checkpoints (`<= 1 m` target) — all `12` jobs in `data/jobs.db` lack ground-truth `checkpoints.csv` evaluation (`independent_error_m = None`).
- Semantic model classwise accuracy / `mIoU` on real deployment scenes (`semantic_confusion_matrix.json` is empty `0.0`).
- Blender FBX export & verification (`blender` missing from host).
- Multi-container Docker/Postgres/Redis/RQ/MinIO stack (`docker-compose.yml` & `docker-compose.gpu.yml`), plus local `redis`/`rq` packages (not installed in system Python 3.10).
- Frontend `oxlint` static checks (missing Windows native binding) and live WebGL visual quality screenshots (Vitest happy-dom only).
