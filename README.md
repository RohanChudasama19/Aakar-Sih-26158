<div align="center">
  <img src="frontend/public/aakar-logo.png" alt="AAKAR Logo" width="150" />

  # AAKAR 🛸
  
  **Fully Automated UAV 3D Reconstruction & Photogrammetry Pipeline**

  [![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/)
  [![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-00a393.svg)](https://fastapi.tiangolo.com/)
  [![React](https://img.shields.io/badge/React-18+-61dafb.svg)](https://reactjs.org/)
  [![Three.js](https://img.shields.io/badge/Three.js-WebGL-black.svg)](https://threejs.org/)
  [![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

  *Built for the Smart India Hackathon (SIH 26158)*
</div>

---

## 📖 What AAKAR Does

AAKAR is a fully automated, end-to-end 3D reconstruction pipeline designed to process UAV (drone) video and GPS telemetry into highly accurate metric 3D models and orthomosaics. 

It implements robust **readiness validation**, **Structure-from-Motion (SfM)**, **dense Multi-View Stereo (MVS)**, **surface meshing**, **texturing**, and **scientific heatmap visualization** directly in the browser.

## ✨ Key Features

* **🎥 Automated Ingestion:** Extracts high-quality frames, validates GPS synchronization, and filters blurry inputs automatically.
* **🌐 Geospatial Alignment:** Recovers sparse geometry via COLMAP and aligns the trajectory to GPS tracks using robust Sim(3) transforms.
* **🧱 Dense Reconstruction:** Generates accurate depth maps and fuses them into dense point clouds (PatchMatchStereo).
* **🎨 Meshing & Texturing:** Reconstructs Poisson surfaces and applies ray-casting occlusion texturing for photorealistic models.
* **💻 Browser-Based 3D Viewer:** Explore your missions with a 6-mode interactive 3D WebGL viewer (Textured, Mesh, Dense, Sparse, Semantic, Point Density heatmaps).
* **📏 Measurement Tools:** Perform precise Distance, Area, and Slope measurements natively in the browser.
* **📦 Standardized Exports:** Delivers automated output bundles containing `.PLY`, `.OBJ`, `.LAS`, `.GeoTIFF`, and `.GLB` artifacts.

## 📸 Application Screenshots & Visual Walkthrough

### 1. Mission Upload & Reconstruction Pipeline
| Required & Optional Sensor Inputs | Selected Mission Files | Processing Profile Selection |
| :---: | :---: | :---: |
| ![Drone Data Input](images/drone%20data%20input.jpg) | ![All Inputs Selected](images/after%20all%20select.jpg) | ![Processing Settings](images/processing%20settings.jpg) |

| Keyframe Extraction Stage | Pose Estimation & GPS Alignment Stage |
| :---: | :---: |
| ![Extract Candidate Frames](images/exctract%20candidates%28frames%29.jpg) | ![Pose Estimation and GPS Alignment](images/pose%20estimate%20and%20gps%20assignment.jpg) |

### 2. Interactive 3D Workspace & Scientific Heatmaps
| Original Textured 3D Model | Point Density Heatmap |
| :---: | :---: |
| ![Original Texture](images/original%20texture.jpg) | ![Point Density](images/point%20density.jpg) |

| Surface Support Overlay | Potential Camera Visibility | Reconstruction Risk Heatmap |
| :---: | :---: | :---: |
| ![Surface Support](images/surface%20support.jpg) | ![Potential Camera Visibility](images/potential%20camera%20visibility.jpg) | ![Reconstruction Risk](images/reconstruction%20risk.jpg) |

### 3. Quality Intelligence & Export Center
| Quality Intelligence Dashboard | Export Center |
| :---: | :---: |
| ![Quality Intelligence](images/quality%20intelligence.jpg) | ![Export Center](images/export%20center.jpg) |

### 4. Upgraded COLMAP Delaunay & Georeferenced Outputs
| 3D Textured Delaunay Reconstruction (DJI Phantom 4 Orbit) | Georeferenced Metric Orthophoto (`EPSG:32632`) |
| :---: | :---: |
| ![DJI Office 3D Reconstruction](images/dji_office_3d_reconstruction.jpg) | ![DJI Office Orthophoto](images/dji_office_orthophoto.jpg) |

| 3D Distance & Slope Measurement (Pix4D Office Building v2) | 3-Point Angle & Path Measurement (Pix4D Office Building v2) |
| :---: | :---: |
| ![Pix4D Office Distance & Slope Measurement](images/pix4d_office_distance_measurement.png) | ![Pix4D Office 3-Point Angle Measurement](images/pix4d_office_angle_measurement.png) |

## 📊 Verified Benchmarks & Quality Progression

| Dataset / Run | Metric State | Cams | Sparse Pts | Med Err (px) | Dense Pts | Mesh Faces | Texture Atlas | Surface Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Pix4D Office Building (DJI Phantom 4 • v2)** | `GEOREFERENCED_METRIC` | 85/85 | 74,323 | 0.434 | 4,697,200 | 479,456 | `8192×5339` | `CONNECTED_SURFACE_ESTIMATE` |
| **Swiss Alps: Preda → Bergün (10.9-min 4K)** | `RELATIVE` | 162/262 | 37,740 | 0.465 | 3,140,842 | 597,499 | `8192×5966` | `CONNECTED_SURFACE_ESTIMATE` |
| **St. Lambertus v1 (1080p baseline)** | `RELATIVE` | 215/275 | 123,665 | 0.464 | 3,118,307 | 509,494 | `8192×5574` | `FRAGMENTED_SURFACE` |
| **St. Lambertus v2 (700-frame +Z leveled)** | `RELATIVE` | 415/700 | 57,302 | 0.593 | 3,929,739 | 441,449 | `8192×5344` | `CONNECTED_SURFACE_ESTIMATE` |
| **St. Lambertus v3 (sky-cleaned + floater-pruned)** | `RELATIVE` | 415/700 | 57,302 | 0.593 | 3,929,739 | 419,722 | `8192×5344` | `CONNECTED_SURFACE_ESTIMATE` |
| **St. Lambertus T4 (Colab T4 1920px sky-masked)** | `RELATIVE` | 415/700 | 57,302 | 0.593 | 2,460,853 | 331,886 | `8192×5166` | `CONNECTED_SURFACE_ESTIMATE` |
| **Residential Neighborhood v1 (1080p Delaunay)** | `RELATIVE` | 138/138 | 43,271 | 0.444 | 5,377,123 | 2,516,546 | `16384×4180` | `CONNECTED_SURFACE_ESTIMATE` *(24.7% overlap)* |
| **Residential Neighborhood v3 (`DSM_2.5D` • 1920p)** | `RELATIVE` | 138/138 | 43,271 | 0.444 | 5,377,123 | 888,038 | `8192×3902` | `CONNECTED_SURFACE_ESTIMATE` *(0.0% overlap)* |

*Built-in pipeline quality upgrades:*
* **Overcast sky masking (`enable_sky_masking`):** Connected-to-top flat sky masking preserving bright facades and intersecting existing dynamic masks.
* **Exact `+Z`-up auto-leveling (`auto_level_relative`):** Rodrigues horizon alignment on relative missions (never alters GPS/GCP georeferenced frames), keeping COLMAP `model_path` synced.
* **UV-welded floater cleanup (`prune_floaters`):** Removes detached scrap islands while keeping UV seams intact so heatmaps match `model.glb` 1:1.
* **Fast preview mode (`fast_preview`):** Emits an early leveled sparse cloud + camera centers under `preview/` before dense MVS finishes.
* **Calibrated IMU & monocular depth hooks:** Accepts optional `imu_camera_extrinsics.json` for strict frame-validated IMU orientation residuals and supports both positive Z-depth and affine-invariant inverse-depth ONNX models (`inferred_depth_regions.npz`, kept separated from measured geometry).

## 🚀 Installation & Quick Start

### Prerequisites
* Windows 10/11 or Linux
* Python 3.10+
* Node.js v18+ (for frontend development)
* NVIDIA GPU (CUDA 11.8+) with at least 8 GB VRAM recommended
* Redis (for background task queuing)
* **COLMAP 4.1+** available in system PATH

### Setup

1. **Clone the repository:**
   ```bash
   git clone https://github.com/RohanChudasama19/Aakar-Sih-26158.git
   cd Aakar-Sih-26158
   ```

2. **Install Python dependencies:**
   ```bash
   python -m venv .venv
   source .venv/Scripts/activate  # (Windows)
   pip install -r requirements.txt
   ```

3. **Start the background worker:**
   ```bash
   python -m app.worker
   ```

4. **Start the web API & Frontend:**
   ```bash
   # Run the provided start script to launch everything automatically
   ./scripts/start-aakar.ps1
   ```

5. **Access the application:**
   Navigate to [http://localhost:8000](http://localhost:8000)

## 📁 Repository Structure

```text
AAKAR/
├── app/                  # FastAPI Backend & Core Pipeline Engine
├── frontend/             # React SPA Source Code
├── web/                  # Compiled Production Frontend Build
├── docs/                 # Audit Reports and Demonstrations
├── scripts/              # CI/CD, Utility, and Archive Scripts
├── tests/                # Automated Regression & Health Tests
├── models/               # AI/ML ONNX & PyTorch Models
└── demo/                 # Test Datasets and Offline Demo Assets
```

## 👥 Contributors

This repository represents the collaborative effort of our 6-person team over a continuous 15-day sprint for SIH 26. 
Check out the full list of team members and their roles in the [CONTRIBUTORS.md](CONTRIBUTORS.md) file!

## 🧪 Demo Mode

To instantly test the pipeline without a drone:
1. In the Web UI Dashboard, click **"Use bundled sample files"**.
2. A synthetic 6 minute flight will be staged.
3. Select the **'CPU'** engine profile and click Start for a rapid end-to-end smoke test!

---
<div align="center">
  <i>Developed by Team Aakar</i>
</div>
