"""Honest module states derived from implementation and verification notes."""

from __future__ import annotations

from typing import Any

STATES = (
    "planned",
    "in_development",
    "implemented",
    "partially_verified",
    "fully_verified",
    "user_accepted",
    "unavailable",
)


def module_catalog() -> list[dict[str, Any]]:
    return [
        _item("desktop", "Desktop Application", 1, "partially_verified", True, "Tauri shell, root executable layout, and local backend lifecycle.", "The root executable launches from D:\\ASNAM-AI-Studio, uses the install runtime, and starts the local backend. Ordinary launch, shutdown, and interrupted chat recovery were verified."),
        _item("chat", "AI Chat", 2, "partially_verified", True, "Local chat with llama.cpp, optional Ollama and LM Studio, background jobs, and a unified tool loop.", "Chat can call local tools, show real tool activity, and request permissions. Packaged multi-tool acceptance is recorded in the Phase 6.2 test report."),
        _item("agent", "ASNAM Agent", 3, "partially_verified", True, "Local coding agent with filesystem, terminal, Git, task state, and permission controls.", "Scripted and local-model file tasks were verified. Research actions stay permissioned."),
        _item("writer", "AI Writer", 5, "planned", False, "Optional creative writing and visual novel tools.", "Not started. Phase 7 work."),
        _item("image", "AI Image", 4, "partially_verified", True, "Modular local image generation with ComfyUI preferred and optional AUTOMATIC1111 fallback.", "ComfyUI and AUTOMATIC1111 each wrote a real 512x512 PNG and reported live sampling progress. Visual content is not judged without a vision model."),
        _item("trainer", "AI Trainer", 6, "planned", False, "LoRA/QLoRA training with honest hardware checks.", "Training has not started."),
        _item("models", "Model Manager", 2, "partially_verified", True, "Discover, inspect, load, and unload local GGUF models.", "Local GGUF catalog and load/unload were exercised."),
        _item("knowledge", "Knowledge Base", 7, "planned", False, "Local RAG over documents and project files.", "Not started. Phase 7 work."),
        _item("projects", "Project Manager", 6, "partially_verified", True, "Local project folders and persistent chat organization.", "CRUD and chat linking tested; project RAG and model profiles not implemented."),
        _item("amcc", "AMCC Ren’Py Compatibility", 6, "partially_verified", True, "Read-only Ren’Py resource/path checks and mobile loader simulation.", "Old and repaired real ZIP archives scanned without changing their hashes; physical iOS not verified."),
        _item("resources", "Resource Manager", 3, "partially_verified", True, "Resource Governor monitors CPU, RAM, VRAM, disk, and temperature.", "Governor refusal of explorer.exe and sequential model scheduling were verified."),
        _item("downloads", "Download Manager", 6, "partially_verified", True, "Hugging Face GGUF and safetensors download manager with disk and hash checks.", "Metadata, fixture transfer and UI tested; large transfers and cross-restart resume unverified."),
        _item("research", "Research Engine", 5, "partially_verified", True, "Permission-controlled Playwright research with an isolated Chromium profile.", "The local 7B model searched, opened official Python documentation, compared pages, downloaded the license, saved sources, and wrote result files. One uninterrupted task that compared, downloaded, and wrote the result file was not completed."),
        _item("security", "Security Guardian", 5, "partially_verified", True, "Quarantine, hashing, Defender, signatures, archive checks, and audit logs.", "Quarantine and untrusted-file handling were exercised. Defender is disabled on this machine."),
        _item("storage", "Storage Governor", 5, "partially_verified", True, "HDD-aware disk monitoring, cache limits, and sequential I/O policy.", "Storage policy and cleanup endpoints are implemented."),
        _item("auditor", "Beta Auditor", 5, "partially_verified", True, "Independent checks that separate verified results from assumptions.", "File, research, security, and code audits run. Visual audits stay unavailable without a vision model."),
        _item("plugins", "Plugin System", 5, "implemented", True, "Documented plugin manifests loaded under permission and resource controls.", "Manifests load. Plugin code is not executed automatically."),
        _item("computer", "Computer Use", 5, "partially_verified", True, "Permission-controlled Windows observation and input with emergency stop.", "COM UI Automation selected an authorized Notepad fixture, typed text, saved it, showed a live preview, and honored pause and emergency stop."),
        _item("voice", "Voice and Audio", 5, "partially_verified", True, "Local CPU speech synthesis with optional dedicated engines.", "Piper synthesized English and Russian WAV files and a real OGG file. Silero, Kokoro, VOICEVOX, whisper.cpp, and a Japanese voice are not installed."),
        _item("vision", "Vision Inspection", 6, "unavailable", False, "Optional vision-model inspection of images and screenshots.", "No vision-capable model is installed. File checks are not visual verification."),
        _item("dependencies", "Dependency Manager", 1, "partially_verified", True, "Detects Python, GPU drivers, and local runtime prerequisites.", "Hardware and Python detection were verified on the reference machine."),
        _item("settings", "Settings Manager", 1, "partially_verified", True, "Persistent local settings stored in SQLite.", "Theme, language, and scale settings persist."),
        _item("diagnostics", "Diagnostics and Logging", 1, "partially_verified", True, "Local logs, hardware report, and exportable diagnostics.", "Diagnostics stay on this computer."),
        _item("updates", "Update Manager", 6, "planned", False, "Optional application updates. Never required for local use.", "Not implemented."),
        _item("wizard", "First-Launch Setup", 6, "partially_verified", True, "Hardware detection, model reuse, and ordinary-language setup.", "The wizard detected this computer, reused existing models, and completed first launch."),
    ]


def _item(
    module_id: str,
    name: str,
    phase: int,
    state: str,
    implemented: bool,
    summary: str,
    verification: str,
) -> dict[str, Any]:
    if state not in STATES:
        raise ValueError(f"Unknown module state: {state}")
    return {
        "id": module_id,
        "name": name,
        "phase": phase,
        "implemented": implemented,
        "summary": summary,
        "state": state,
        "verification": verification,
    }
