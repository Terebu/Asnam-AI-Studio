"""Optional localhost AUTOMATIC1111 backend using an existing install."""

from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

from asnam.config import AppConfig, get_config

logger = logging.getLogger("asnam.a1111")

A1111_HOST = "127.0.0.1"
A1111_PORT = 7860



class A1111Engine:
    def __init__(self) -> None:
        self.process: subprocess.Popen[str] | None = None
        self.log_path: Path | None = None

    @property
    def base_url(self) -> str:
        return f"http://{A1111_HOST}:{A1111_PORT}"

    def install_dir(self) -> Path | None:
        explicit = os.environ.get("ASNAM_A1111_DIR")
        candidates = [Path(explicit)] if explicit else []
        candidates.append(get_config().engines_dir / "automatic1111")
        for candidate in candidates:
            if (candidate / "launch.py").is_file() or (candidate / "webui.py").is_file():
                return candidate
        return None

    def python_path(self) -> Path | None:
        root = self.install_dir()
        if root is None:
            return None
        candidate = root / "venv" / "Scripts" / "python.exe"
        return candidate if candidate.is_file() else None

    def is_available(self) -> bool:
        return self.install_dir() is not None and self.python_path() is not None

    def is_running(self) -> bool:
        if self.process is not None and self.process.poll() is None:
            return True
        try:
            response = httpx.get(f"{self.base_url}/sdapi/v1/sd-models", timeout=0.6)
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    def start(self, config: AppConfig) -> None:
        root = self.install_dir()
        python = self.python_path()
        if root is None or python is None:
            raise FileNotFoundError("AUTOMATIC1111 was not found.")
        if self.is_running():
            return
        log_dir = config.logs_dir
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / "a1111.log"
        log_handle = self.log_path.open("w", encoding="utf-8", errors="replace")
        launch = root / "launch.py"
        command = [
            str(python),
            str(launch),
            "--api",
            "--nowebui",
            "--port",
            str(A1111_PORT),
            "--medvram",
            "--opt-sdp-attention",
            "--no-half-vae",
        ]
        logger.info("Starting AUTOMATIC1111 API: %s", " ".join(command))
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        env = os.environ.copy()
        env["COMMANDLINE_ARGS"] = ""
        self.process = subprocess.Popen(
            command,
            cwd=str(root),
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            text=True,
            creationflags=creationflags,
            env=env,
        )
        self._wait_until_ready(timeout_s=240)

    def _wait_until_ready(self, timeout_s: float) -> None:
        deadline = time.time() + timeout_s
        last_error = "AUTOMATIC1111 did not become ready"
        while time.time() < deadline:
            if self.process is not None and self.process.poll() is not None:
                tail = ""
                if self.log_path and self.log_path.exists():
                    tail = self.log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
                raise RuntimeError(f"AUTOMATIC1111 exited during startup.\n{tail}")
            try:
                response = httpx.get(f"{self.base_url}/sdapi/v1/sd-models", timeout=1.0)
                if response.status_code == 200:
                    return
            except httpx.HTTPError as exc:
                last_error = str(exc)
            time.sleep(0.6)
        self.stop()
        raise TimeoutError(last_error)

    def stop(self) -> None:
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=12)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.process = None

    def status(self) -> dict[str, Any]:
        root = self.install_dir()
        return {
            "backend": "a1111",
            "available": self.is_available(),
            "running": self.is_running(),
            "base_url": self.base_url,
            "install_dir": str(root) if root else "",
            "python_path": str(self.python_path() or ""),
            "log_path": str(self.log_path) if self.log_path else None,
            "optional": True,
        }


a1111_engine = A1111Engine()
