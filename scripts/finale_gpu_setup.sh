#!/usr/bin/env bash
# One-command bootstrap for AAKAR on a Linux CUDA cloud GPU (e.g. E2E L40S 48GB / A100 / Colab T4).
# Installs isolated COLMAP CUDA (with mesh_texturer + Pass-2 geometric consistency),
# Python dependencies, and optional Depth Anything V2 Small ONNX weights.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MAMBA_ROOT="${MAMBA_ROOT:-$HOME/micromamba}"
ENV_PREFIX="${COLMAP_ENV_PREFIX:-$HOME/aakar_colmap_env}"

echo "=== AAKAR Finale GPU Setup ==="
echo "Repo: $REPO_DIR"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader || {
  echo "ERROR: No NVIDIA GPU detected."
  exit 1
}
df -h "$REPO_DIR" | tail -n 1

# 1. Install micromamba + isolated COLMAP CUDA (avoiding CPU-only apt builds)
if ! command -v micromamba >/dev/null 2>&1; then
  echo "Installing micromamba..."
  curl -Ls https://micro.mamba.pm/api/micromamba/linux-64/latest | tar -xvj -C /usr/local/bin --strip-components=1 bin/micromamba
fi

if [ ! -x "$ENV_PREFIX/bin/colmap" ]; then
  echo "Creating isolated CUDA COLMAP environment at $ENV_PREFIX..."
  MAMBA_ROOT_PREFIX="$MAMBA_ROOT" micromamba create -y -p "$ENV_PREFIX" \
    -c conda-forge "colmap=*=*cuda*"
fi

export PATH="$ENV_PREFIX/bin:$PATH"
echo "COLMAP binary: $(command -v colmap)"
colmap -h 2>&1 | head -n 2 || true

# 2. Python environment + dependencies
cd "$REPO_DIR"
python3 -m pip install --upgrade pip
python3 -m pip install -r requirements.txt

# 3. Optional Depth Anything V2 Small ONNX (git-ignored under models/depth/model.onnx)
if [ "${SKIP_DEPTH_MODEL:-0}" != "1" ]; then
  python3 scripts/download_depth_model.py || echo "WARN: Depth model download skipped (non-fatal)."
fi

# 4. Run quick unit test verification
python3 -m pytest tests/test_quality_upgrades.py tests/test_dsm_and_telemetry.py tests/test_pipeline_guardrails.py -q

cat <<'EOF'

=== Setup Complete ===
Start AAKAR backend:
  ENABLE_COLMAP=1 python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000

Start worker (separate terminal):
  ENABLE_COLMAP=1 python3 -m app.worker

Recommended finale options JSON:
  {"engine":"colmap","profile":"QUALITY","enable_sky_masking":false,"auto_level_relative":true,"prune_floaters":true,"fast_preview":true,"dedup_dense_points":true,"auto_dsm_fallback":true}
EOF
