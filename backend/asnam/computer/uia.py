"""Windows UI Automation helpers. Prefer structured controls over screenshots."""

from __future__ import annotations

import os
from typing import Any


def uia_available() -> bool:
    if os.name != "nt":
        return False
    try:
        import comtypes.client  # noqa: F401

        return True
    except Exception:
        return _uia_core_available()


def inspect_foreground(limit: int = 40, hwnd: int | None = None) -> dict[str, Any]:
    if os.name != "nt":
        return {"available": False, "controls": [], "note": "UI Automation is implemented for Windows."}
    try:
        snapshot = _inspect_with_comtypes(limit, hwnd=hwnd)
        if snapshot.get("controls"):
            return snapshot
        fallback = _inspect_with_raw_uia(limit, hwnd=hwnd)
        if fallback.get("controls"):
            fallback["note"] = "UI Automation returned no controls, so Win32 child controls were enumerated."
            return fallback
        return snapshot
    except Exception:
        try:
            return _inspect_with_raw_uia(limit, hwnd=hwnd)
        except Exception as exc:
            return {
                "available": False,
                "controls": [],
                "note": f"UI Automation could not inspect the foreground window: {exc}",
            }


def invoke_named(name: str) -> dict[str, Any]:
    snapshot = inspect_foreground(limit=80)
    target = next((item for item in snapshot.get("controls") or [] if str(item.get("name") or "").lower() == name.lower()), None)
    if target is None:
        raise RuntimeError(f"No accessible control named '{name}' was found.")
    if target.get("password"):
        raise PermissionError("Refusing to interact with a password control.")
    hwnd = int(target.get("hwnd") or 0)
    if hwnd:
        import ctypes

        ctypes.windll.user32.SendMessageW(hwnd, 0x00F5, 0, 0)  # BM_CLICK
        return {"ok": True, "method": "win32", "control": target}
    raise RuntimeError("The named control has no window handle for a deterministic click.")


def _uia_core_available() -> bool:
    try:
        import ctypes

        ctypes.windll.ole32.CoInitialize(None)
        return True
    except Exception:
        return False


def _inspect_with_comtypes(limit: int, hwnd: int | None = None) -> dict[str, Any]:
    import ctypes
    import comtypes.client

    ctypes.windll.ole32.CoInitialize(None)
    comtypes.client.GetModule("UIAutomationCore.dll")
    from comtypes.gen.UIAutomationClient import CUIAutomation, IUIAutomation

    automation = comtypes.client.CreateObject(CUIAutomation, interface=IUIAutomation)
    hwnd = int(hwnd or ctypes.windll.user32.GetForegroundWindow() or 0)
    element = automation.ElementFromHandle(hwnd) if hwnd else None
    if not _com_alive(element):
        element = automation.GetFocusedElement()
    if not _com_alive(element):
        element = automation.GetRootElement()
    walker = automation.ControlViewWalker
    controls: list[dict[str, Any]] = []
    pending = [walker.GetFirstChildElement(element)]
    while pending and len(controls) < limit:
        child = pending.pop(0)
        if not _com_alive(child):
            continue
        try:
            password = bool(child.CurrentIsPassword)
            name = "" if password else str(child.CurrentName or "")
            rect = child.CurrentBoundingRectangle
            controls.append(
                {
                    "name": name or str(child.CurrentClassName or ""),
                    "control_type": int(child.CurrentControlType or 0),
                    "class_name": str(child.CurrentClassName or ""),
                    "password": password,
                    "hwnd": int(child.CurrentNativeWindowHandle or 0),
                    "bounds": {
                        "left": int(rect.left),
                        "top": int(rect.top),
                        "right": int(rect.right),
                        "bottom": int(rect.bottom),
                    },
                }
            )
            pending.append(walker.GetNextSiblingElement(child))
            pending.append(walker.GetFirstChildElement(child))
        except (ValueError, OSError):
            continue
    return {
        "available": True,
        "method": "uia",
        "window": str(element.CurrentName or ""),
        "controls": controls,
        "note": "Controls were read through Windows UI Automation.",
    }


def _com_alive(element: Any) -> bool:
    if element is None:
        return False
    try:
        _ = element.CurrentControlType
        return True
    except Exception:
        return False


def _inspect_with_raw_uia(limit: int, hwnd: int | None = None) -> dict[str, Any]:
    from asnam.computer.engine import list_controls, list_windows

    windows = list_windows()
    target = None
    if hwnd:
        target = next((item for item in windows if int(item.get("hwnd") or 0) == int(hwnd)), None)
    if target is None:
        target = next((item for item in windows if item.get("foreground")), None)
    controls = list_controls(int(target["hwnd"]), limit=limit) if target else []
    return {
        "available": True,
        "method": "win32",
        "window": (target or {}).get("title") or "",
        "controls": controls,
        "note": "COM UI Automation was unavailable, so Win32 child controls were enumerated.",
    }
