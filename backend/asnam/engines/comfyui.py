"""Manage a localhost ComfyUI process."""

from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

from asnam.config import AppConfig

logger = logging.getLogger("asnam.comfyui")

COMFY_HOST = "127.0.0.1"
COMFY_PORT = 8188


class ComfyUIEngine:
    def __init__(self) -> None:
        self.process: subprocess.Popen[str] | None = None
        self.log_path: Path | None = None

    @property
    def base_url(self) -> str:
        return f"http://{COMFY_HOST}:{COMFY_PORT}"

    def install_dir(self, config: AppConfig) -> Path:
        return config.engines_dir / "comfyui"

    def python_path(self, config: AppConfig) -> Path | None:
        candidates = [
            config.engines_dir / "comfyui-venv" / "Scripts" / "python.exe",
            self.install_dir(config) / "venv" / "Scripts" / "python.exe",
        ]
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return None

    def is_available(self, config: AppConfig) -> bool:
        return (self.install_dir(config) / "main.py").is_file() and self.python_path(config) is not None

    def is_running(self) -> bool:
        if self.process is not None and self.process.poll() is None:
            return True
        try:
            response = httpx.get(f"{self.base_url}/system_stats", timeout=0.6)
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    def start(self, config: AppConfig) -> None:
        python = self.python_path(config)
        main = self.install_dir(config) / "main.py"
        if python is None or not main.is_file():
            raise FileNotFoundError("ComfyUI is not installed in the local engines directory.")
        if self.is_running():
            return
        extra = config.config_dir / "comfyui-extra-model-paths.yaml"
        extra.parent.mkdir(parents=True, exist_ok=True)
        extra.write_text(
            "\n".join(
                [
                    "asnam:",
                    f"    base_path: {config.data_dir.as_posix()}",
                    "    checkpoints: models/image",
                    "    loras: models/loras",
                    "    vae: models/vae",
                    "    controlnet: models/controlnet",
                    "a1111:",
                    "    base_path: D:/stable-diffusion-webui",
                    "    checkpoints: models/Stable-diffusion",
                    "    loras: models/Lora",
                    "    vae: models/VAE",
                    "    controlnet: models/ControlNet",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        log_dir = config.logs_dir
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / "comfyui.log"
        log_handle = self.log_path.open("w", encoding="utf-8", errors="replace")
        command = [
            str(python),
            str(main),
            "--listen",
            COMFY_HOST,
            "--port",
            str(COMFY_PORT),
            "--extra-model-paths-config",
            str(extra),
            "--lowvram",
            "--preview-method",
            "auto",
        ]
        logger.info("Starting ComfyUI: %s", " ".join(command))
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self.process = subprocess.Popen(
            command,
            cwd=str(self.install_dir(config)),
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            text=True,
            creationflags=creationflags,
        )
        self._wait_until_ready(timeout_s=180)

    def _wait_until_ready(self, timeout_s: float) -> None:
        deadline = time.time() + timeout_s
        last_error = "ComfyUI did not become ready"
        while time.time() < deadline:
            if self.process is not None and self.process.poll() is not None:
                tail = ""
                if self.log_path and self.log_path.exists():
                    tail = self.log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
                raise RuntimeError(f"ComfyUI exited during startup.\n{tail}")
            try:
                response = httpx.get(f"{self.base_url}/system_stats", timeout=1.0)
                if response.status_code == 200:
                    return
            except httpx.HTTPError as exc:
                last_error = str(exc)
            time.sleep(0.5)
        self.stop()
        raise TimeoutError(last_error)

    def stop(self) -> None:
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.process = None

    def status(self, config: AppConfig) -> dict[str, Any]:
        return {
            "backend": "comfyui",
            "available": self.is_available(config),
            "running": self.is_running(),
            "base_url": self.base_url,
            "install_dir": str(self.install_dir(config)),
            "python_path": str(self.python_path(config) or ""),
            "log_path": str(self.log_path) if self.log_path else None,
        }


comfy_engine = ComfyUIEngine()
