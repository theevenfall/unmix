#!/usr/bin/env python3
"""Manual check: report PyTorch/CUDA status and the device the app would pick.

Run from the repository root: uv run python -m scripts.check_gpu
"""

import sys

from stem_remover import devices

print("=" * 60)
print("GPU CHECK")
print("=" * 60)

print("\n1. PyTorch")
try:
    import torch
except ImportError:
    print("   ✗ PyTorch is not installed: run uv sync")
    sys.exit(1)
print(f"   ✓ PyTorch {torch.__version__}")

print("\n2. CUDA")
if torch.cuda.is_available():
    print(f"   ✓ CUDA {torch.version.cuda}, cuDNN {torch.backends.cudnn.version()}")
    for i in range(torch.cuda.device_count()):
        props = torch.cuda.get_device_properties(i)
        free = torch.cuda.mem_get_info(i)[0]
        print(f"   GPU {i}: {torch.cuda.get_device_name(i)}")
        print(
            f"   - memory: {props.total_memory / 1024**3:.2f} GB, {free / 1024**3:.2f} GB free"
        )
        print(f"   - multiprocessors: {props.multi_processor_count}")
        print(f"   - compute capability: {props.major}.{props.minor}")
    try:
        x = torch.rand(5, 3).cuda()
        print(f"   ✓ A tensor runs on {x.device}")
    except Exception as e:  # a driver too old for this torch, typically
        print(f"   ✗ Could not put a tensor on the GPU: {e}")
else:
    print("   ✗ CUDA not available")

print("\n3. The device the app picks")
try:
    device = devices.detect()
except devices.DeviceError as e:
    print(f"   ✗ {e}")
    sys.exit(1)
print(f"   {device.type}: {device.name}" + (" (forced)" if device.forced else ""))

print("\n" + "=" * 60)
if device.type == "cpu":
    print("ℹ Separation runs on the CPU: it works, minutes per song.")
    print("  For an NVIDIA GPU: update the driver (580 or newer), then uv sync.")
else:
    print(f"✓ Separation runs on {device.name}.")
print("=" * 60)
