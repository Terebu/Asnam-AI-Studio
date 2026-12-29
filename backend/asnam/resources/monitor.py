"""Collect CPU, RAM, VRAM, disk, temperature, and process memory."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import psutil

from asnam.hardware.detector import detect_disks, detect_gpus, detect_memory


@dataclass
class TemperatureReading:
    name: str
    celsius: float
    source: str


@dataclass
class ProcessMemory:
    pid: int
    name: str
    rss_bytes: int
    username: str | None = None


@dataclass
class ResourceSnapshot:
    cpu_percent: float
    cpu_count: int
    memory_total_bytes: int
    memory_available_bytes: int
    memory_used_bytes: int
    memory_percent: float
    gpus: list[dict[str, Any]]
    disks: list[dict[str, Any]]
    temperatures: list[TemperatureReading] = field(default_factory=list)
    llama_server_rss_bytes: int | None = None
    backend_rss_bytes: int = 0
    top_processes: list[ProcessMemory] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        return payload


def _cpu_temperatures() -> list[TemperatureReading]:
    readings: list[TemperatureReading] = []
    sensors = getattr(psutil, "sensors_temperatures", None)
    if sensors is None:
        return readings
    try:
        data = sensors()
    except Exception:
        return readings
    if not data:
        return readings
    for chip, entries in data.items():
        for entry in entries:
            current = getattr(entry, "current", None)
            if current is None:
                continue
            label = entry.label or chip
            readings.append(TemperatureReading(name=str(label), celsius=float(current), source="psutil"))
    return readings


def _gpu_temperatures(gpus: list[Any]) -> list[TemperatureReading]:
    readings: list[TemperatureReading] = []
    for gpu in gpus:
        if gpu.temperature_c is None:
            continue
        readings.append(
            TemperatureReading(
                name=gpu.name,
                celsius=float(gpu.temperature_c),
                source="nvml",
            )
        )
    return readings


def _process_memory_snapshot(limit: int = 12) -> tuple[list[ProcessMemory], int | None]:
    """One process enumeration for top memory and llama RSS, rather than two."""
    rows: list[ProcessMemory] = []
    llama_total = 0
    llama_found = False
    for proc in psutil.process_iter(["pid", "name", "memory_info", "username"]):
        try:
            info = proc.info.get("memory_info")
            if info is None:
                continue
            name = str(proc.info.get("name") or "unknown")
            rss = int(info.rss)
            if name.lower() in {"llama-server.exe", "llama-server"}:
                llama_total += rss
                llama_found = True
            rows.append(ProcessMemory(pid=int(proc.info["pid"]), name=name, rss_bytes=rss,
                                      username=proc.info.get("username")))
        except (psutil.Error, OSError):
            continue
    rows.sort(key=lambda item: item.rss_bytes, reverse=True)
    return rows[:limit], llama_total if llama_found else None


def top_memory_processes(limit: int = 12) -> list[ProcessMemory]:
    return _process_memory_snapshot(limit)[0]

def collect_snapshot(data_dir: Path | None = None) -> ResourceSnapshot:
    memory = detect_memory()
    gpus = detect_gpus()
    extra = [data_dir] if data_dir else []
    disks = detect_disks(extra)
    temperatures = _cpu_temperatures() + _gpu_temperatures(gpus)
    top, llama_rss = _process_memory_snapshot()
    return ResourceSnapshot(
        cpu_percent=float(psutil.cpu_percent(interval=0.05)),
        cpu_count=int(psutil.cpu_count(logical=True) or 1),
        memory_total_bytes=memory.total_bytes,
        memory_available_bytes=memory.available_bytes,
        memory_used_bytes=memory.used_bytes,
        memory_percent=memory.percent,
        gpus=[
            {
                "index": gpu.index,
                "name": gpu.name,
                "vram_total_bytes": gpu.vram_total_bytes,
                "vram_used_bytes": gpu.vram_used_bytes,
                "vram_free_bytes": gpu.vram_free_bytes,
                "temperature_c": gpu.temperature_c,
                "utilization_percent": gpu.utilization_percent,
            }
            for gpu in gpus
        ],
        disks=[
            {
                "path": disk.path,
                "total_bytes": disk.total_bytes,
                "free_bytes": disk.free_bytes,
                "percent": disk.percent,
            }
            for disk in disks
        ],
        temperatures=temperatures,
        llama_server_rss_bytes=llama_rss,
        backend_rss_bytes=int(psutil.Process(os.getpid()).memory_info().rss),
        top_processes=top,
    )
