#!/usr/bin/env bash
# Shared Linux/RunPod Python environment for every project under tuning/.
# Python 3.10-3.12; default CUDA wheels require a compatible NVIDIA driver.
set -euo pipefail
TUNING_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$TUNING_ROOT"

# Never overwrite an existing local secret file.
if [ ! -e .env ] && [ ! -L .env ]; then
    (umask 077; set -o noclobber; cat .env.example > .env)
fi
if [ ! -e .venv ] && [ ! -L .venv ]; then
    "${PYTHON_BIN:-python3}" -m venv .venv
fi
PY="$TUNING_ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then
    printf 'Invalid Linux venv: %s/.venv. Back it up or recreate it locally.\n' "$TUNING_ROOT" >&2
    exit 1
fi
"$PY" -c 'import sys; assert (3,10) <= sys.version_info[:2] <= (3,12), "Python 3.10-3.12 required"'
# Use the same model cache across notebooks and subprojects. An explicit
# HF_HOME at setup time takes priority. Register it before HF imports.
export HF_HOME="${HF_HOME:-$TUNING_ROOT/hf_cache}"
"$PY" -m pip install --upgrade pip
"$PY" -m pip install "torch==${TORCH_VERSION:-2.8.0}" "torchvision==${TORCHVISION_VERSION:-0.23.0}" --index-url "${TORCH_INDEX_URL:-https://download.pytorch.org/whl/cu128}"
"$PY" -m pip install -r "$TUNING_ROOT/requirements.txt"
"$PY" -m pip check
"$PY" -m ipykernel install --user --name mle-tuning --display-name 'MLE Tuning (shared .venv)' --env HF_HOME "$HF_HOME"
"$PY" - <<'PY'
import sys
if not (3, 10) <= sys.version_info[:2] <= (3, 12):
    raise RuntimeError("Python 3.10-3.12 required")
import torch
print('Python:', sys.executable)
print('PyTorch:', torch.__version__, 'CUDA:', torch.version.cuda, 'GPU available:', torch.cuda.is_available())
if torch.cuda.is_available():
    print('GPU:', torch.cuda.get_device_name(0), 'BF16:', torch.cuda.is_bf16_supported())
    if not torch.cuda.is_bf16_supported():
        raise RuntimeError('This tuning workflow requires BF16 GPU support')
    x = torch.ones((32,32), device='cuda', dtype=torch.bfloat16)
    assert (x @ x)[0,0].item() == 32, 'CUDA matmul failed'
else:
    print('CPU-only environment; GPU stages require RunPod CUDA/BF16')
PY
printf '\nShared environment: %s/.venv\nHF_HOME: %s\nOpen %s/.env and set OPENAI_API_KEY. Select MLE Tuning (shared .venv) kernel.\n' "$TUNING_ROOT" "$HF_HOME" "$TUNING_ROOT"
