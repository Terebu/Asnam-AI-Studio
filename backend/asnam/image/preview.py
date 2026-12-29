"""Collect live image-generation previews without aggressive disk writes."""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import httpx

from asnam.engines.a1111 import a1111_engine
from asnam.engines.comfyui import comfy_engine
from asnam.preview.store import preview_store


class ImagePreviewWatcher:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.started_at = 0.0
        self.steps = 0
        self.backend = ""

    def start(self, *, backend: str, steps: int, client_id: str = "") -> None:
        self.stop()
        if not preview_store.enabled():
            preview_store.update(
                "image",
                {"available": False, "backend": backend, "message": "Live previews are turned off."},
            )
            return
        self._stop.clear()
        self.started_at = time.time()
        self.steps = max(1, steps)
        self.backend = backend
        preview_store.update(
            "image",
            {
                "available": True,
                "backend": backend,
                "step": 0,
                "steps": self.steps,
                "progress": 0,
                "message": "Starting image generation",
            },
        )
        target = self._watch_comfy if backend == "comfyui" else self._watch_a1111
        self._thread = threading.Thread(target=target, args=(client_id,), name="asnam-image-preview", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

    def _progress_payload(self, *, step: int, total: int, message: str) -> dict[str, Any]:
        elapsed = max(0.0, time.time() - self.started_at)
        ratio = min(1.0, step / max(1, total))
        eta = (elapsed / ratio - elapsed) if ratio > 0.02 else None
        return {
            "available": True,
            "backend": self.backend,
            "step": step,
            "steps": total,
            "progress": int(ratio * 100),
            "elapsed_s": round(elapsed, 1),
            "eta_s": round(eta, 1) if eta is not None else None,
            "message": message,
        }

    def _watch_a1111(self, _client_id: str) -> None:
        interval = preview_store.interval() or 1.2
        while not self._stop.is_set():
            try:
                response = httpx.get(f"{a1111_engine.base_url}/sdapi/v1/progress?skip_current_image=false", timeout=2.0)
                if response.status_code == 200:
                    payload = response.json()
                    state = payload.get("state") or {}
                    step = int(state.get("sampling_step") or 0)
                    total = int(state.get("sampling_steps") or self.steps)
                    image_bytes = None
                    current = payload.get("current_image")
                    if current and preview_store.quality() in {"balanced", "high"}:
                        import base64

                        image_bytes = base64.b64decode(current.split(",", 1)[-1])
                    preview_store.update(
                        "image",
                        self._progress_payload(step=step, total=total, message="AUTOMATIC1111 sampling"),
                        image_bytes=image_bytes,
                    )
            except Exception:
                pass
            self._stop.wait(interval)

    def _watch_comfy(self, client_id: str) -> None:
        interval = preview_store.interval() or 1.2
        poller = threading.Thread(
            target=self._poll_comfy_queue,
            args=(interval,),
            name="asnam-image-preview-poll",
            daemon=True,
        )
        poller.start()
        try:
            self._watch_comfy_ws(client_id)
        except Exception:
            pass
        while not self._stop.is_set():
            self._stop.wait(interval)

    def _poll_comfy_queue(self, interval: float) -> None:
        while not self._stop.is_set():
            try:
                queue = httpx.get(f"{comfy_engine.base_url}/queue", timeout=2.0).json()
                running = queue.get("queue_running") or []
                current = preview_store.snapshot("image")
                if running:
                    step = int(current.get("step") or 1)
                    preview_store.update(
                        "image",
                        {
                            **self._progress_payload(
                                step=step,
                                total=int(current.get("steps") or self.steps),
                                message=str(current.get("message") or "ComfyUI is generating"),
                            ),
                            "path": current.get("path"),
                        },
                    )
                elif not current.get("available"):
                    preview_store.update(
                        "image",
                        self._progress_payload(
                            step=0,
                            total=self.steps,
                            message="Waiting for ComfyUI",
                        ),
                    )
            except Exception:
                pass
            self._stop.wait(interval)

    def _watch_comfy_ws(self, client_id: str) -> None:
        from websockets.sync.client import connect

        uri = f"ws://127.0.0.1:8188/ws?clientId={client_id or 'asnam'}"
        step = 0
        with connect(uri, open_timeout=8, close_timeout=1, proxy=None, max_size=8 * 1024 * 1024) as websocket:
            while not self._stop.is_set():
                try:
                    payload = websocket.recv(timeout=1.0)
                except TimeoutError:
                    continue
                if isinstance(payload, str):
                    try:
                        message = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    kind = message.get("type")
                    data = message.get("data") or {}
                    if kind == "progress":
                        step = int(data.get("value") or 0)
                        total = int(data.get("max") or self.steps)
                        preview_store.update(
                            "image",
                            self._progress_payload(step=step, total=total, message="ComfyUI sampling"),
                        )
                    elif kind == "executing" and data.get("node") is None:
                        preview_store.update(
                            "image",
                            self._progress_payload(step=self.steps, total=self.steps, message="ComfyUI finished sampling"),
                        )
                elif isinstance(payload, (bytes, bytearray)) and preview_store.quality() in {"balanced", "high"}:
                    image_bytes = bytes(payload[8:] if len(payload) > 8 else payload)
                    preview_store.update(
                        "image",
                        self._progress_payload(step=step, total=self.steps, message="ComfyUI preview"),
                        image_bytes=image_bytes,
                    )


def _read_ws_frame(sock) -> tuple[int, bytes] | None:
    header = _recv_exact(sock, 2)
    if not header:
        return None
    opcode = header[0] & 0x0F
    length = header[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", _recv_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _recv_exact(sock, 8))[0]
    payload = _recv_exact(sock, length) if length else b""
    if opcode == 8:
        return None
    return opcode, payload


def _recv_exact(sock, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        piece = sock.recv(size - len(chunks))
        if not piece:
            break
        chunks.extend(piece)
    return bytes(chunks)


image_preview_watcher = ImagePreviewWatcher()
