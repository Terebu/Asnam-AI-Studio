"""Detect CPU, RAM, GPU, CUDA, storage, and OS capabilities."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import psutil


@dataclass
class CpuInfo:
    name: str
    physical_cores: int
    logical_cores: int
    max_frequency_mhz: float | None
    architecture: str
    flags_summary: list[str] = field(default_factory=list)


@dataclass
class MemoryInfo:
    total_bytes: int
    available_bytes: int
    used_bytes: int
    percent: float


@dataclass
class GpuInfo:
    index: int
    name: str
    vendor: str
    vram_total_bytes: int | None
    vram_used_bytes: int | None
    vram_free_bytes: int | None
    temperature_c: float | None
    utilization_percent: float | None
    driver_version: str | None
    compute_capability: str | None
    cuda_available: bool


@dataclass
class DiskInfo:
    path: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    percent: float


@dataclass
class OsInfo:
    system: str
    release: str
    version: str
    architecture: str
    hostname: str


@dataclass
class HardwareReport:
    os: OsInfo
    cpu: CpuInfo
    memory: MemoryInfo
    gpus: list[GpuInfo]
    disks: list[DiskInfo]
    cuda: dict[str, Any]
    recommendations: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _cpu_name() -> str:
    if platform.system() == "Windows":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if value:
                    return str(value).strip()
        except OSError:
            pass
    name = platform.processor()
    return name.strip() if name else "Unknown CPU"


def detect_cpu() -> CpuInfo:
    freq = psutil.cpu_freq()
    flags: list[str] = []
    if hasattr(psutil, "cpu_stats"):
        pass
    return CpuInfo(
        name=_cpu_name(),
        physical_cores=psutil.cpu_count(logical=False) or 0,
        logical_cores=psutil.cpu_count(logical=True) or 0,
        max_frequency_mhz=round(freq.max, 1) if freq and freq.max else None,
        architecture=platform.machine(),
        flags_summary=flags,
    )


def detect_memory() -> MemoryInfo:
    vm = psutil.virtual_memory()
    return MemoryInfo(
        total_bytes=int(vm.total),
        available_bytes=int(vm.available),
        used_bytes=int(vm.used),
        percent=float(vm.percent),
    )


def detect_os() -> OsInfo:
    return OsInfo(
        system=platform.system(),
        release=platform.release(),
        version=platform.version(),
        architecture=platform.machine(),
        hostname=platform.node(),
    )


def _bytes_from_mib(value: str) -> int | None:
    try:
        return int(float(value) * 1024 * 1024)
    except (TypeError, ValueError):
        return None


def _detect_gpus_nvml() -> list[GpuInfo]:
    try:
        import pynvml
    except ImportError:
        return []

    gpus: list[GpuInfo] = []
    try:
        pynvml.nvmlInit()
        count = pynvml.nvmlDeviceGetCount()
        driver = None
        try:
            driver = pynvml.nvmlSystemGetDriverVersion()
            if isinstance(driver, bytes):
                driver = driver.decode("utf-8", errors="replace")
        except Exception:
            driver = None
        cuda_available = True
        for index in range(count):
            handle = pynvml.nvmlDeviceGetHandleByIndex(index)
            name = pynvml.nvmlDeviceGetName(handle)
            if isinstance(name, bytes):
                name = name.decode("utf-8", errors="replace")
            memory = pynvml.nvmlDeviceGetMemoryInfo(handle)
            temperature = None
            utilization = None
            compute = None
            try:
                temperature = float(
                    pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
                )
            except Exception:
                temperature = None
            try:
                util = pynvml.nvmlDeviceGetUtilizationRates(handle)
                utilization = float(util.gpu)
            except Exception:
                utilization = None
            try:
                major, minor = pynvml.nvmlDeviceGetCudaComputeCapability(handle)
                compute = f"{major}.{minor}"
            except Exception:
                compute = None
            gpus.append(
                GpuInfo(
                    index=index,
                    name=str(name),
                    vendor="NVIDIA",
                    vram_total_bytes=int(memory.total),
                    vram_used_bytes=int(memory.used),
                    vram_free_bytes=int(memory.free),
                    temperature_c=temperature,
                    utilization_percent=utilization,
                    driver_version=str(driver) if driver else None,
                    compute_capability=compute,
                    cuda_available=cuda_available,
                )
            )
    except Exception:
        return []
    finally:
        try:
            pynvml.nvmlShutdown()
        except Exception:
            pass
    return gpus


def _detect_gpus_nvidia_smi() -> list[GpuInfo]:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return []
    query = (
        "index,name,memory.total,memory.used,memory.free,"
        "temperature.gpu,utilization.gpu,driver_version,compute_cap"
    )
    try:
        completed = subprocess.run(
            [
                smi,
                f"--query-gpu={query}",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if completed.returncode != 0:
        return []
    gpus: list[GpuInfo] = []
    for line in completed.stdout.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 9:
            continue
        gpus.append(
            GpuInfo(
                index=int(parts[0]),
                name=parts[1],
                vendor="NVIDIA",
                vram_total_bytes=_bytes_from_mib(parts[2]),
                vram_used_bytes=_bytes_from_mib(parts[3]),
                vram_free_bytes=_bytes_from_mib(parts[4]),
                temperature_c=float(parts[5]) if parts[5] not in {"", "[N/A]"} else None,
                utilization_percent=float(parts[6]) if parts[6] not in {"", "[N/A]"} else None,
                driver_version=parts[7] or None,
                compute_capability=parts[8] or None,
                cuda_available=True,
            )
        )
    return gpus


def detect_gpus() -> list[GpuInfo]:
    gpus = _detect_gpus_nvml()
    if gpus:
        return gpus
    return _detect_gpus_nvidia_smi()


def detect_disks(extra_paths: list[Path] | None = None) -> list[DiskInfo]:
    candidates: list[Path] = []
    if platform.system() == "Windows":
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            root = Path(f"{letter}:/")
            if root.exists():
                candidates.append(root)
    else:
        candidates.append(Path("/"))
        home = Path.home()
        candidates.append(home)
    if extra_paths:
        known_roots = {str(path.resolve()).rstrip("\\/").lower() for path in candidates}
        for extra in extra_paths:
            try:
                extra_resolved = extra.expanduser().resolve()
            except OSError:
                continue
            anchor = Path(extra_resolved.anchor) if extra_resolved.anchor else extra_resolved
            key = str(anchor.resolve()).rstrip("\\/").lower() if anchor.exists() else ""
            if key and key not in known_roots:
                candidates.append(anchor)
                known_roots.add(key)

    seen: set[str] = set()
    disks: list[DiskInfo] = []
    for path in candidates:
        try:
            resolved = str(path.resolve())
        except OSError:
            continue
        key = resolved.rstrip("\\/")
        if key in seen:
            continue
        seen.add(key)
        try:
            usage = shutil.disk_usage(resolved)
        except OSError:
            continue
        disks.append(
            DiskInfo(
                path=resolved,
                total_bytes=int(usage.total),
                used_bytes=int(usage.used),
                free_bytes=int(usage.free),
                percent=round((usage.used / usage.total) * 100, 1) if usage.total else 0.0,
            )
        )
    return disks


def detect_cuda(gpus: list[GpuInfo]) -> dict[str, Any]:
    nvcc = shutil.which("nvcc")
    nvidia_smi = shutil.which("nvidia-smi")
    driver_cuda = None
    if nvidia_smi:
        try:
            completed = subprocess.run(
                [nvidia_smi],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            for line in completed.stdout.splitlines():
                if "CUDA Version" in line or "CUDA UMD Version" in line:
                    driver_cuda = line.split("CUDA")[-1].replace("UMD Version:", "").replace("Version:", "").strip(" |")
                    break
        except (OSError, subprocess.TimeoutExpired):
            driver_cuda = None
    compatible = any(gpu.cuda_available for gpu in gpus)
    return {
        "toolkit_nvcc_found": bool(nvcc),
        "nvcc_path": nvcc,
        "nvidia_smi_found": bool(nvidia_smi),
        "driver_cuda_version": driver_cuda,
        "gpu_cuda_compatible": compatible,
        "notes": (
            "CUDA runtime is provided by the NVIDIA driver. "
            "The CUDA toolkit (nvcc) is optional for running prebuilt inference engines."
        ),
    }


def recommend_for_hardware(memory: MemoryInfo, gpus: list[GpuInfo]) -> dict[str, Any]:
    ram_gb = memory.total_bytes / (1024**3)
    primary = gpus[0] if gpus else None
    vram_gb = (primary.vram_total_bytes or 0) / (1024**3) if primary else 0.0

    if vram_gb >= 11.5:
        llm_quant = "Q5_K_M or Q6_K"
        llm_size = "7B-14B comfortably, 32B with partial offload"
        image_profile = "SDXL with moderate batch size"
        training = "LoRA/QLoRA possible for 7B-class models; SD LoRA practical"
    elif vram_gb >= 7.5:
        llm_quant = "Q4_K_M or Q5_K_M"
        llm_size = "7B-8B on GPU, 13B with partial offload"
        image_profile = "SD 1.5 native, SDXL with low-VRAM workflow"
        training = "QLoRA for 7B language models; SD 1.5 LoRA practical"
    elif vram_gb >= 5.5:
        llm_quant = "Q4_K_M"
        llm_size = "7B-class models with Q4 quantization; larger models need CPU offload"
        image_profile = "SD 1.5 preferred; SDXL only with low-VRAM optimizations"
        training = "QLoRA 7B is borderline; image LoRA should use low-rank and gradient checkpointing"
    elif vram_gb > 0:
        llm_quant = "Q4_K_M or smaller"
        llm_size = "3B-7B with partial GPU offload"
        image_profile = "SD 1.5 with low-VRAM attention and tiled VAE"
        training = "Prefer CPU/RAM-heavy QLoRA or smaller adapters; full fine-tunes unsupported"
    else:
        llm_quant = "Q4_K_M"
        llm_size = "CPU inference with 3B-7B quantized models"
        image_profile = "CPU image generation will be slow; GPU strongly recommended"
        training = "Training on CPU is possible only for tiny smoke tests"

    if ram_gb < 12:
        ram_note = "System RAM is below 12 GB. Keep context length modest and unload unused models."
    elif ram_gb < 20:
        ram_note = "16 GB RAM class machine. Avoid loading a language model and image backend at the same time."
    else:
        ram_note = "System RAM is sufficient for concurrent lightweight tools, but large models still need exclusive GPU access."

    return {
        "profile": "low-vram" if 0 < vram_gb <= 6.5 else ("mid-vram" if vram_gb < 12 else "high-vram" if vram_gb else "cpu-only"),
        "recommended_llm_quantization": llm_quant,
        "recommended_llm_size": llm_size,
        "recommended_image_profile": image_profile,
        "training_outlook": training,
        "ram_note": ram_note,
        "simultaneous_large_models": False if ram_gb <= 20 or vram_gb <= 8 else True,
        "reference_target": {
            "vram_gb": 6,
            "ram_gb": 16,
            "notes": "Optimize for successful execution first, then speed.",
        },
    }


def detect_hardware(data_dir: Path | None = None) -> HardwareReport:
    os_info = detect_os()
    cpu = detect_cpu()
    memory = detect_memory()
    gpus = detect_gpus()
    extra = [data_dir] if data_dir else []
    disks = detect_disks(extra)
    cuda = detect_cuda(gpus)
    recommendations = recommend_for_hardware(memory, gpus)
    return HardwareReport(
        os=os_info,
        cpu=cpu,
        memory=memory,
        gpus=gpus,
        disks=disks,
        cuda=cuda,
        recommendations=recommendations,
    )


def live_snapshot() -> dict[str, Any]:
    memory = detect_memory()
    gpus = detect_gpus()
    cpu_percent = psutil.cpu_percent(interval=0.15)
    return {
        "cpu_percent": cpu_percent,
        "memory": asdict(memory),
        "gpus": [asdict(gpu) for gpu in gpus],
        "process_rss_bytes": int(psutil.Process(os.getpid()).memory_info().rss),
    }
