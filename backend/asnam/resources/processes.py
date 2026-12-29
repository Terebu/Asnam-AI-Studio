"""Process protection and authorized application closing."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import psutil

PROTECTED_PROCESS_NAMES = {
    "system",
    "system idle process",
    "registry",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "winlogon.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "fontdrvhost.exe",
    "dwm.exe",
    "explorer.exe",
    "sihost.exe",
    "taskhostw.exe",
    "runtimebroker.exe",
    "searchhost.exe",
    "startmenuexperiencehost.exe",
    "shellexperiencehost.exe",
    "securityhealthservice.exe",
    "msmpeng.exe",
    "nissrv.exe",
    "memory compression",
    "conhost.exe",
    "dllhost.exe",
    "ctfmon.exe",
    "audiodg.exe",
    "spoolsv.exe",
    "lsm.exe",
    "wininit",
    "csrss",
    "lsass",
    "svchost",
}

ASNAM_PROCESS_NAMES = {
    "python.exe",
    "python",
    "llama-server.exe",
    "llama-server",
    "asnam",
}

KNOWN_CLOSEABLE_APPS = {
    "chrome": {"chrome.exe", "chrome"},
    "discord": {"discord.exe", "discord"},
    "opera": {"opera.exe", "opera"},
    "msedge": {"msedge.exe", "msedge"},
    "firefox": {"firefox.exe", "firefox"},
    "steam": {"steam.exe", "steam"},
    "epicgameslauncher": {"epicgameslauncher.exe", "epicgameslauncher"},
    "spotify": {"spotify.exe", "spotify"},
}


class ProcessControlError(RuntimeError):
    """Raised when a process cannot be closed safely."""


@dataclass
class ProcessInfo:
    pid: int
    name: str
    rss_bytes: int
    protected: bool
    asnam: bool
    allowlisted: bool


def normalize_name(name: str) -> str:
    return name.strip().lower()


def is_protected_name(name: str) -> bool:
    lowered = normalize_name(name)
    if lowered in PROTECTED_PROCESS_NAMES:
        return True
    stem = lowered[:-4] if lowered.endswith(".exe") else lowered
    return stem in PROTECTED_PROCESS_NAMES or f"{stem}.exe" in PROTECTED_PROCESS_NAMES


def is_asnam_name(name: str) -> bool:
    return normalize_name(name) in ASNAM_PROCESS_NAMES


def allowlist_names(allowlist: list[str]) -> set[str]:
    names: set[str] = set()
    for item in allowlist:
        key = normalize_name(item)
        if key in KNOWN_CLOSEABLE_APPS:
            names.update(KNOWN_CLOSEABLE_APPS[key])
            continue
        names.add(key)
        if not key.endswith(".exe"):
            names.add(f"{key}.exe")
    return names


def list_processes(allowlist: list[str] | None = None) -> list[ProcessInfo]:
    allowed = allowlist_names(allowlist or [])
    rows: list[ProcessInfo] = []
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            name = str(proc.info.get("name") or "unknown")
            info = proc.info.get("memory_info")
            rss = int(info.rss) if info is not None else 0
            rows.append(
                ProcessInfo(
                    pid=int(proc.info["pid"]),
                    name=name,
                    rss_bytes=rss,
                    protected=is_protected_name(name),
                    asnam=is_asnam_name(name),
                    allowlisted=normalize_name(name) in allowed,
                )
            )
        except (psutil.Error, OSError):
            continue
    rows.sort(key=lambda item: item.rss_bytes, reverse=True)
    return rows


def _current_pid() -> int:
    return os.getpid()


def close_process(
    pid: int,
    *,
    allowlist: list[str],
    authorized: bool,
    timeout_s: float = 8.0,
) -> dict[str, Any]:
    if pid == _current_pid():
        raise ProcessControlError("ASNAM will not terminate its own backend process.")
    try:
        proc = psutil.Process(pid)
        name = proc.name()
    except psutil.Error as exc:
        raise ProcessControlError(f"Process {pid} is not running.") from exc

    if is_protected_name(name):
        raise ProcessControlError(f"Refusing to terminate protected system process '{name}'.")
    if is_asnam_name(name) and pid != _current_pid():
        # llama-server is managed by the inference engine, not by Dominance closing.
        if normalize_name(name) in {"llama-server.exe", "llama-server"}:
            raise ProcessControlError("Unload the model instead of closing llama-server from Dominance.")
        if pid == _current_pid() or normalize_name(name) in {"python.exe", "python"}:
            try:
                cmdline = " ".join(proc.cmdline()).lower()
            except psutil.Error:
                cmdline = ""
            if pid == _current_pid() or "-m asnam" in cmdline or "asnam.main" in cmdline:
                raise ProcessControlError("ASNAM will not terminate its own backend process.")

    allowed = allowlist_names(allowlist)
    if normalize_name(name) not in allowed and not authorized:
        raise ProcessControlError(
            f"Closing '{name}' requires explicit authorization or a configured allowlist."
        )

    try:
        proc.terminate()
        gone, alive = psutil.wait_procs([proc], timeout=timeout_s)
    except psutil.Error as exc:
        raise ProcessControlError(f"Could not close '{name}': {exc}") from exc
    if alive:
        raise ProcessControlError(
            f"'{name}' did not exit after a graceful close request. Unsaved data was left untouched."
        )
    return {"closed": True, "pid": pid, "name": name, "graceful": True}


def close_allowlisted_apps(
    allowlist: list[str],
    *,
    authorized_names: list[str] | None = None,
) -> list[dict[str, Any]]:
    allowed = allowlist_names(list(allowlist) + list(authorized_names or []))
    results: list[dict[str, Any]] = []
    for proc in list_processes(allowlist):
        if proc.protected or proc.asnam:
            continue
        if normalize_name(proc.name) not in allowed:
            continue
        try:
            results.append(
                close_process(
                    proc.pid,
                    allowlist=list(allowlist) + list(authorized_names or []),
                    authorized=True,
                )
            )
        except ProcessControlError as exc:
            results.append({"closed": False, "pid": proc.pid, "name": proc.name, "error": str(exc)})
    return results
