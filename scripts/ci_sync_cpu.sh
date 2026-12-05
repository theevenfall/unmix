#!/usr/bin/env bash
# CI: install the locked environment with the CPU build of torch.
#
# uv.lock pins torch from the CUDA 13.0 index, which drags in triton and the
# nvidia-*/cuda-* runtime packages: several GB that CI runners (no GPU)
# would download on every run. This syncs everything else exactly as locked,
# then installs the same torch version from PyTorch's CPU index.
#
# Run from the repo root; then run tools with `uv run --no-sync ...`.
set -euo pipefail

# Every CUDA-only package in the lock, as --no-install-package flags.
skip=()
while read -r name; do
    skip+=(--no-install-package "$name")
done < <(grep -oE '^name = "(torch|triton|nvidia-[a-z0-9-]+|cuda-[a-z0-9-]+)"' uv.lock | cut -d'"' -f2 | sort -u)

uv sync --locked "${skip[@]}"

# The torch version this platform gets from the lock, without "+cu130".
version=$(grep -A1 '^name = "torch"' uv.lock | grep -oE '[0-9]+\.[0-9]+\.[0-9]+\+cu[0-9]+' | head -1)
version=${version%%+*}
# uv pip targets .venv unless told otherwise: follow UV_PROJECT_ENVIRONMENT like uv sync.
uv pip install --python "${UV_PROJECT_ENVIRONMENT:-.venv}" --no-deps "torch==${version}" \
    --index-url https://download.pytorch.org/whl/cpu
uv run --no-sync python -c "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available())"
