"""Reusable, model-agnostic image workflow templates."""

from __future__ import annotations

from typing import Any

WORKFLOW_KINDS = ("txt2img", "img2img", "inpaint", "controlnet", "lora")


def default_parameters() -> dict[str, Any]:
    return {
        "width": 512,
        "height": 512,
        "steps": 20,
        "cfg": 7.0,
        "seed": -1,
        "sampler": "euler",
        "scheduler": "normal",
        "denoise": 0.65,
        "batch_size": 1,
    }


def build_workflow(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    if kind not in WORKFLOW_KINDS:
        raise ValueError(f"Unknown workflow kind: {kind}")
    merged = default_parameters()
    merged.update({key: value for key, value in params.items() if value is not None})
    workflow = {
        "kind": kind,
        "prompt": str(merged.get("prompt") or ""),
        "negative_prompt": str(merged.get("negative_prompt") or ""),
        "checkpoint": merged.get("checkpoint"),
        "lora": merged.get("lora"),
        "lora_strength": float(merged.get("lora_strength") or 0.8),
        "controlnet": merged.get("controlnet"),
        "control_image": merged.get("control_image"),
        "init_image": merged.get("init_image"),
        "mask_image": merged.get("mask_image"),
        "reference_image": merged.get("reference_image"),
        "width": int(merged["width"]),
        "height": int(merged["height"]),
        "steps": int(merged["steps"]),
        "cfg": float(merged["cfg"]),
        "seed": int(merged["seed"]),
        "sampler": str(merged["sampler"]),
        "scheduler": str(merged["scheduler"]),
        "denoise": float(merged["denoise"]),
        "batch_size": 1,
    }
    if kind in {"img2img", "inpaint"} and not workflow["init_image"]:
        raise ValueError(f"{kind} requires init_image")
    if kind == "inpaint" and not workflow["mask_image"]:
        raise ValueError("inpaint requires mask_image")
    if kind == "controlnet" and not (workflow["controlnet"] and workflow["control_image"]):
        raise ValueError("controlnet requires a ControlNet model and control_image")
    if kind == "lora" and not workflow["lora"]:
        raise ValueError("lora workflow requires a LoRA model")
    if workflow["width"] < 64 or workflow["height"] < 64:
        raise ValueError("Image dimensions must be at least 64 pixels.")
    if workflow["width"] > 1536 or workflow["height"] > 1536:
        raise ValueError("Image dimensions above 1536 are refused on the 6 GB reference GPU.")
    return workflow


def comfy_prompt_graph(
    workflow: dict[str, Any],
    checkpoint_name: str,
    *,
    init_image_name: str | None = None,
    mask_image_name: str | None = None,
    control_image_name: str | None = None,
    lora_name: str | None = None,
    controlnet_name: str | None = None,
) -> dict[str, Any]:
    """Build a ComfyUI API graph for SD 1.5-class checkpoints."""
    seed = workflow["seed"] if workflow["seed"] >= 0 else 0
    kind = workflow["kind"]
    graph: dict[str, Any] = {
        "4": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": checkpoint_name},
        },
        "6": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": workflow["prompt"], "clip": ["4", 1]},
        },
        "7": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": workflow["negative_prompt"], "clip": ["4", 1]},
        },
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": workflow["steps"],
                "cfg": workflow["cfg"],
                "sampler_name": workflow["sampler"],
                "scheduler": workflow["scheduler"],
                "denoise": 1.0 if kind in {"txt2img", "lora", "controlnet"} else workflow["denoise"],
                "model": ["4", 0],
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
        },
        "8": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["3", 0], "vae": ["4", 2]},
        },
        "9": {
            "class_type": "SaveImage",
            "inputs": {"filename_prefix": "asnam", "images": ["8", 0]},
        },
    }

    if kind in {"img2img", "inpaint"}:
        if not init_image_name:
            raise ValueError(f"{kind} requires an uploaded init image")
        graph["11"] = {"class_type": "LoadImage", "inputs": {"image": init_image_name}}
        if kind == "inpaint":
            if not mask_image_name:
                raise ValueError("inpaint requires an uploaded mask image")
            graph["12"] = {"class_type": "LoadImage", "inputs": {"image": mask_image_name}}
            graph["5"] = {
                "class_type": "VAEEncodeForInpaint",
                "inputs": {
                    "pixels": ["11", 0],
                    "vae": ["4", 2],
                    "mask": ["12", 1],
                    "grow_mask_by": 6,
                },
            }
        else:
            graph["5"] = {
                "class_type": "VAEEncode",
                "inputs": {"pixels": ["11", 0], "vae": ["4", 2]},
            }
    else:
        graph["5"] = {
            "class_type": "EmptyLatentImage",
            "inputs": {
                "width": workflow["width"],
                "height": workflow["height"],
                "batch_size": 1,
            },
        }

    model_ref: list[Any] = ["4", 0]
    clip_ref: list[Any] = ["4", 1]
    if lora_name or workflow.get("lora"):
        graph["10"] = {
            "class_type": "LoraLoader",
            "inputs": {
                "lora_name": lora_name or workflow["lora"],
                "strength_model": workflow["lora_strength"],
                "strength_clip": workflow["lora_strength"],
                "model": ["4", 0],
                "clip": ["4", 1],
            },
        }
        model_ref = ["10", 0]
        clip_ref = ["10", 1]
        graph["6"]["inputs"]["clip"] = clip_ref
        graph["7"]["inputs"]["clip"] = clip_ref
        graph["3"]["inputs"]["model"] = model_ref

    if kind == "controlnet":
        if not controlnet_name or not control_image_name:
            raise ValueError("controlnet requires a ControlNet model and control image")
        graph["13"] = {"class_type": "ControlNetLoader", "inputs": {"control_net_name": controlnet_name}}
        graph["14"] = {"class_type": "LoadImage", "inputs": {"image": control_image_name}}
        graph["15"] = {
            "class_type": "ControlNetApply",
            "inputs": {
                "conditioning": ["6", 0],
                "control_net": ["13", 0],
                "image": ["14", 0],
                "strength": 1.0,
            },
        }
        graph["3"]["inputs"]["positive"] = ["15", 0]

    return graph
