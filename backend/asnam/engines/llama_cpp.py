"""Manage a localhost llama.cpp server process."""

from __future__ import annotations

import logging
import os
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

from asnam.config import AppConfig

logger = logging.getLogger("asnam.llama")

LLAMA_HOST = "127.0.0.1"
LLAMA_PORT = 8742


class LlamaCppEngine:
    def __init__(self) -> None:
        self.process: subprocess.Popen[str] | None = None
        self.model_path: Path | None = None
        self.gpu_layers: int = 0
        self.context_length: int = 4096
        self.threads: int = 0
        self.log_path: Path | None = None

    @property
    def base_url(self) -> str:
        return f"http://{LLAMA_HOST}:{LLAMA_PORT}"

    def find_server(self, config: AppConfig) -> Path | None:
        explicit = os.environ.get("ASNAM_LLAMA_SERVER")
        candidates: list[Path] = []
        if explicit:
            candidates.append(Path(explicit))
        engines_root = config.data_dir / "engines" / "llama.cpp"
        if engines_root.exists():
            candidates.extend(sorted(engines_root.rglob("llama-server.exe")))
            candidates.extend(sorted(engines_root.rglob("llama-server")))
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return None

    def is_available(self, config: AppConfig) -> bool:
        return self.find_server(config) is not None

    def is_running(self) -> bool:
        # Only a child actually started by this engine is a known loaded model.
        # Treating arbitrary localhost listeners as ours risks using the wrong model.
        return self.process is not None and self.process.poll() is None

    def start(
        self,
        config: AppConfig,
        model_path: Path,
        *,
        gpu_layers: int,
        context_length: int,
        threads: int | None = None,
    ) -> None:
        server = self.find_server(config)
        if server is None:
            raise FileNotFoundError(
                "llama-server was not found. Install the approved llama.cpp build first."
            )
        if not model_path.is_file():
            raise FileNotFoundError(f"Model file not found: {model_path}")

        self.stop()
        # Do not terminate an unrelated or orphaned service simply because it has this port.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.settimeout(0.25)
            if listener.connect_ex((LLAMA_HOST, LLAMA_PORT)) == 0:
                raise RuntimeError(f"Port {LLAMA_PORT} is occupied by another local service. Close the other service explicitly and retry.")
        from asnam.storage.governor import storage_governor

        log_dir = config.logs_dir
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / "llama-server.log"

        command = [
            str(server),
            "-m",
            str(model_path),
            "--host",
            LLAMA_HOST,
            "--port",
            str(LLAMA_PORT),
            "-ngl",
            str(max(0, gpu_layers)),
            "-c",
            str(max(512, context_length)),
            "-np",
            "1",
            "--load-mode",
            "mmap",
            "--no-webui",
            "--jinja",
            "--no-skip-chat-parsing",
        ]
        if threads and threads > 0:
            command.extend(["-t", str(int(threads))])
        logger.info("Starting llama-server: %s", " ".join(command))
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with storage_governor.disk_section():
            try:
                with self.log_path.open("w", encoding="utf-8", errors="replace") as log_handle:
                    self.process = subprocess.Popen(
                        command,
                        cwd=str(server.parent),
                        stdout=log_handle,
                        stderr=subprocess.STDOUT,
                        text=True,
                        creationflags=creationflags,
                    )
                self.model_path = model_path
                self.gpu_layers = gpu_layers
                self.context_length = context_length
                self.threads = int(threads or 0)
                self._wait_until_ready(timeout_s=300)
            except BaseException:
                self.stop()
                raise
        storage_governor.remember_model(str(model_path))

    def _wait_until_ready(self, timeout_s: float) -> None:
        deadline = time.time() + timeout_s
        last_error = "llama-server did not become ready"
        while time.time() < deadline:
            if self.process is None or self.process.poll() is not None:
                tail = ""
                if self.log_path and self.log_path.exists():
                    tail = self.log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
                raise RuntimeError(f"llama-server exited during startup.\n{tail}")
            try:
                response = httpx.get(f"{self.base_url}/health", timeout=1.0)
                if response.status_code == 200:
                    return
            except httpx.HTTPError as exc:
                last_error = str(exc)
            time.sleep(0.4)
        self.stop()
        raise TimeoutError(last_error)

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.process = None
        self.model_path = None

    def status(self, config: AppConfig) -> dict[str, Any]:
        return {
            "backend": "llama.cpp",
            "available": self.is_available(config),
            "running": self.is_running(),
            "server_path": str(self.find_server(config) or ""),
            "model_path": str(self.model_path) if self.model_path else None,
            "gpu_layers": self.gpu_layers,
            "context_length": self.context_length,
            "threads": self.threads,
            "base_url": self.base_url,
            "log_path": str(self.log_path) if self.log_path else None,
        }


engine = LlamaCppEngine()
