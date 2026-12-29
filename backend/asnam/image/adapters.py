"""Model-agnostic image generation adapters."""

from __future__ import annotations

import base64
import time
import uuid
from pathlib import Path
from typing import Any, Protocol

import httpx

from asnam.config import AppConfig, get_config
from asnam.engines.a1111 import a1111_engine
from asnam.engines.comfyui import comfy_engine
from asnam.image.workflows import comfy_prompt_graph

A1111_SAMPLERS = {
    "euler": "Euler",
    "euler_ancestral": "Euler a",
    "heun": "Heun",
    "dpm_2": "DPM2",
    "dpmpp_2m": "DPM++ 2M",
    "dpmpp_sde": "DPM++ SDE",
    "ddim": "DDIM",
    "uni_pc": "UniPC",
}


class ImageAdapter(Protocol):
    name: str

    def is_available(self, config: AppConfig) -> bool: ...

    def generate(self, workflow: dict[str, Any], checkpoint: dict[str, Any], output_dir: Path) -> dict[str, Any]: ...


def _b64_file(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _decode_image(payload: str, dest: Path) -> Path:
    raw = payload.split(",", 1)[-1]
    dest.write_bytes(base64.b64decode(raw))
    return dest


class ComfyUIAdapter:
    name = "comfyui"

    def is_available(self, config: AppConfig) -> bool:
        return comfy_engine.is_available(config)

    def _upload(self, path: Path) -> str:
        with path.open("rb") as handle:
            response = httpx.post(
                f"{comfy_engine.base_url}/upload/image",
                files={"image": (path.name, handle, "application/octet-stream")},
                timeout=60.0,
            )
        response.raise_for_status()
        payload = response.json()
        return str(payload.get("name") or path.name)

    def generate(self, workflow: dict[str, Any], checkpoint: dict[str, Any], output_dir: Path) -> dict[str, Any]:
        init_name = self._upload(Path(workflow["init_image"])) if workflow.get("init_image") else None
        mask_name = self._upload(Path(workflow["mask_image"])) if workflow.get("mask_image") else None
        control_name = self._upload(Path(workflow["control_image"])) if workflow.get("control_image") else None
        graph = comfy_prompt_graph(
            workflow,
            Path(checkpoint["path"]).name,
            init_image_name=init_name,
            mask_image_name=mask_name,
            control_image_name=control_name,
            lora_name=Path(str(workflow["lora"])).name if workflow.get("lora") else None,
            controlnet_name=Path(str(workflow["controlnet"])).name if workflow.get("controlnet") else None,
        )
        client_id = str(workflow.get("_client_id") or uuid.uuid4())
        workflow["_client_id"] = client_id
        queued = httpx.post(
            f"{comfy_engine.base_url}/prompt",
            json={"prompt": graph, "client_id": client_id},
            timeout=30.0,
        )
        queued.raise_for_status()
        prompt_id = queued.json().get("prompt_id")
        if not prompt_id:
            raise RuntimeError("ComfyUI did not return a prompt id.")
        deadline = time.time() + 300
        history: dict[str, Any] = {}
        from asnam.image.service import generation_cancelled

        while time.time() < deadline:
            if generation_cancelled():
                try:
                    httpx.post(f"{comfy_engine.base_url}/interrupt", timeout=5.0)
                except httpx.HTTPError:
                    pass
                raise RuntimeError("Image generation was cancelled.")
            response = httpx.get(f"{comfy_engine.base_url}/history/{prompt_id}", timeout=10.0)
            response.raise_for_status()
            history = response.json()
            if prompt_id in history:
                break
            time.sleep(0.6)
        else:
            raise TimeoutError("ComfyUI generation timed out.")
        outputs = history[prompt_id].get("outputs") or {}
        images = []
        for node in outputs.values():
            images.extend(node.get("images") or [])
        if not images:
            raise RuntimeError("ComfyUI finished without writing an image.")
        image = images[0]
        view = httpx.get(
            f"{comfy_engine.base_url}/view",
            params={
                "filename": image["filename"],
                "subfolder": image.get("subfolder") or "",
                "type": image.get("type") or "output",
            },
            timeout=60.0,
        )
        view.raise_for_status()
        output_dir.mkdir(parents=True, exist_ok=True)
        dest = output_dir / f"asnam-{prompt_id[:8]}.png"
        dest.write_bytes(view.content)
        return {"path": str(dest), "backend": self.name, "prompt_id": prompt_id}


class A1111Adapter:
    name = "a1111"

    def is_available(self, config: AppConfig) -> bool:
        return a1111_engine.is_available()

    def generate(self, workflow: dict[str, Any], checkpoint: dict[str, Any], output_dir: Path) -> dict[str, Any]:
        if workflow["kind"] == "controlnet":
            raise RuntimeError(
                "ControlNet generation needs a ControlNet model and a backend that exposes it. "
                "No ControlNet weights are installed on this machine."
            )
        if workflow["kind"] == "lora" or workflow.get("lora"):
            raise RuntimeError("No LoRA weights are installed for the optional AUTOMATIC1111 backend.")
        sampler = A1111_SAMPLERS.get(workflow["sampler"], workflow["sampler"])
        payload: dict[str, Any] = {
            "prompt": workflow["prompt"],
            "negative_prompt": workflow["negative_prompt"],
            "width": workflow["width"],
            "height": workflow["height"],
            "steps": workflow["steps"],
            "cfg_scale": workflow["cfg"],
            "seed": workflow["seed"],
            "sampler_name": sampler,
            "batch_size": 1,
            "override_settings": {"sd_model_checkpoint": Path(checkpoint["path"]).name},
        }
        endpoint = "/sdapi/v1/txt2img"
        if workflow["kind"] in {"img2img", "inpaint"}:
            endpoint = "/sdapi/v1/img2img"
            payload["init_images"] = [_b64_file(Path(workflow["init_image"]))]
            payload["denoising_strength"] = workflow["denoise"]
            if workflow["kind"] == "inpaint":
                payload["mask"] = _b64_file(Path(workflow["mask_image"]))
        response = httpx.post(f"{a1111_engine.base_url}{endpoint}", json=payload, timeout=300.0)
        response.raise_for_status()
        images = response.json().get("images") or []
        if not images:
            raise RuntimeError("AUTOMATIC1111 returned no image.")
        output_dir.mkdir(parents=True, exist_ok=True)
        dest = output_dir / f"asnam-a1111-{int(time.time())}.png"
        _decode_image(images[0], dest)
        return {"path": str(dest), "backend": self.name}


comfy_adapter = ComfyUIAdapter()
a1111_adapter = A1111Adapter()


def select_adapter(prefer: str | None = None) -> ImageAdapter:
    config = get_config()
    order = [prefer] if prefer in {"comfyui", "a1111"} else ["comfyui", "a1111"]
    adapters = {"comfyui": comfy_adapter, "a1111": a1111_adapter}
    for name in order:
        adapter = adapters[name]
        if adapter.is_available(config):
            return adapter
    raise RuntimeError("No image generation backend is available.")
