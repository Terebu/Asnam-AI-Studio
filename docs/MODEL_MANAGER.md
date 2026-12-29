# Model manager (Phase 6 maintenance)

## Desktop workflow

1. Open **Models**. Existing local GGUFs and image checkpoints are listed. Load/unload language models as before.
2. Enter an organization's Hugging Face model ID (e.g. Qwen/Qwen2.5-7B-Instruct-GGUF) or its model-page URL, or choose a suggested repository.
3. Click **Connect and inspect files**. This sends only a request for the public repository metadata. In Permissions, Internet must be Ask/Allow; Downloads and Model download must also be Ask/Allow to install. Deny is respected by the backend.
4. Choose a verified file or full GGUF shard group. The UI shows the exact bytes, pinned commit, license tag, and local destination. Review the license and explicitly check the per-download consent box.
5. The download runs in a bounded-memory background worker, one model at a time; the Models page can be reopened while the backend lives. No automatic inference or model loading begins on completion. Newly installed weights become available in the existing catalog.
6. Stop or retry as needed. Failed/cancelled transfers are not installed. Restarting the app interrupts a transfer; this version has no cross-restart range resume. A crash may leave hidden .asnam-stage-* .part files in the target directory (never use them as models).

## Safety and scope

- HTTPS public Hugging Face metadata and resolve URLs only; validate every redirect against Hugging Face's documented official host suffixes. No token handling, no private/gated models, no repository cloning or code.
- Unknown-size or missing-LFS-SHA-256 weights, executable/script formats, incomplete shard groups, standalone projector weights, and unsupported file paths are not selectable.
- Downloads are pinned to an immutable model commit; enforce selected bytes, compare SHA-256, validate file headers, and audit data-only weight downloads using the Security Guardian's Defender result. If Defender is unavailable, the UI says format/hash checks only; weights remain untrusted. If a threat is suspected, installation is refused.
- GGUF versions 2/3 are supported in the language inventory. Image downloads must be complete single-file Stable Diffusion Safetensors checkpoints (SD 1.5 / compatible monoliths). Diffusers components, pickle, LoRA/VAE-only files, and multi-part SD files are intentionally unsupported by this tool. No inference compatibility guarantee.
- Large files are kept off the Windows system drive, and the download checks available disk space including a 1 GB reserve before and during transfer. Single sequential chunked streams minimize RAM.
- GGUF destination is the configured Models directory. Image destination is the existing application's ComfyUI checkpoint directory <data>/models/image; this is also where image generation discovers newly installed weights. Optional A1111 uses its own model path; the new manager integrates with the primary ComfyUI catalog.
- This is not a replacement for the existing Security Permissions page. Deny remains an actual deny, and users may explicitly choose Ask for internet/download/model_download there. The UI never changes approvals or permits automatic downloaded-code execution.
