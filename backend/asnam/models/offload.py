"""Hardware-aware GPU layer selection for local GGUF models."""

from __future__ import annotations


def recommend_gpu_layers(
    *,
    model_bytes: int,
    block_count: int | None,
    vram_free_bytes: int | None,
    prefer_gpu: bool,
) -> int:
    if not prefer_gpu or not vram_free_bytes or vram_free_bytes <= 0:
        return 0
    layers = block_count if block_count and block_count > 0 else 32
    # Leave headroom for KV cache, CUDA context, and the desktop compositor.
    reserve = 900 * 1024 * 1024
    usable = max(0, vram_free_bytes - reserve)
    if usable <= 0:
        return 0
    if usable >= int(model_bytes * 1.08):
        return layers
    bytes_per_layer = max(1, model_bytes // layers)
    fitted = int(usable // bytes_per_layer)
    return max(0, min(layers, fitted))
