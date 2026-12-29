"""Windows Computer Use Engine. Accessibility APIs first; screenshots stay optional."""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from asnam.agent.permissions import PermissionAsk, require_permission
from asnam.config import get_config
from asnam.resources.governor import governor
from asnam.security.guardian import audit

MODES = ("disabled", "observer", "assisted", "application_scoped", "autonomous", "custom")
PROTECTED_MARKERS = (
    "password",
    "passwd",
    "credential",
    "pin",
    "cvv",
    "credit card",
    "bank",
    "paypal",
    "wallet",
    "windows security",
    "user account control",
    "uac",
    "credential manager",
    "bitlocker",
)
PROTECTED_PROCESSES = {
    "consent.exe",
    "credentialuibroker.exe",
    "logonui.exe",
    "lsass.exe",
    "winlogon.exe",
}
DEFAULT_POLICY = {
    "mode": "disabled",
    "max_actions_per_minute": 20,
    "allowed_apps": [],
    "suspend_on_user_input": True,
    "emergency_hotkey": "ctrl+shift+f12",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ComputerUseEngine:
    def __init__(self) -> None:
        self.policy = dict(DEFAULT_POLICY)
        self.history: list[dict[str, Any]] = []
        self.active = False
        self.suspended = False
        self.emergency = False
        self.last_user_input = time.time()
        self._action_times: list[float] = []
        self._lock = threading.Lock()
        self._watch_thread: threading.Thread | None = None
        self._stop_watch = threading.Event()

    def policy_path(self) -> Path:
        return get_config().data_dir / "computer-use.json"

    def load_policy(self) -> dict[str, Any]:
        path = self.policy_path()
        if path.is_file():
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                stored = {}
            merged = dict(DEFAULT_POLICY)
            merged.update({key: stored[key] for key in DEFAULT_POLICY if key in stored})
            if merged.get("mode") not in MODES:
                merged["mode"] = "disabled"
            self.policy = merged
        return dict(self.policy)

    def save_policy(self, patch: dict[str, Any]) -> dict[str, Any]:
        self.load_policy()
        if "mode" in patch:
            mode = str(patch["mode"])
            if mode not in MODES:
                raise ValueError(f"Unknown computer-use mode: {mode}")
            self.policy["mode"] = mode
        for key in ("max_actions_per_minute", "allowed_apps", "suspend_on_user_input", "emergency_hotkey"):
            if key in patch:
                self.policy[key] = patch[key]
        self.policy_path().write_text(json.dumps(self.policy, indent=2), encoding="utf-8")
        audit("computer_policy", "Updated computer-use policy.", details=self.policy)
        if self.policy["mode"] == "disabled":
            self.stop()
        else:
            self.emergency = False
            self.suspended = False
            self.start_watch()
        return dict(self.policy)

    def start_watch(self) -> None:
        if self._watch_thread and self._watch_thread.is_alive():
            return
        self._stop_watch.clear()
        self._watch_thread = threading.Thread(target=self._watch_loop, name="asnam-computer-watch", daemon=True)
        self._watch_thread.start()

    def stop(self) -> None:
        self.emergency = True
        self.active = False
        self._stop_watch.set()

    def emergency_stop(self) -> dict[str, Any]:
        self.emergency = True
        self.active = False
        self.suspended = True
        self._record("emergency_stop", {"reason": "Emergency stop requested."})
        audit("computer_stop", "Computer Use emergency stop.", severity="warning")
        return self.status()

    def pause(self) -> dict[str, Any]:
        self.suspended = True
        self.active = False
        self._record("paused", {"reason": "Computer Use paused."})
        return self.status()

    def resume_control(self) -> dict[str, Any]:
        self.load_policy()
        if self.policy["mode"] == "disabled":
            raise PermissionError("Computer Use is disabled.")
        self.emergency = False
        self.suspended = False
        self.start_watch()
        self._record("resumed", {"reason": "Computer Use resumed."})
        return self.status()

    def _watch_loop(self) -> None:
        while not self._stop_watch.is_set():
            if os.name == "nt" and _hotkey_pressed():
                self.emergency_stop()
            if self.policy.get("suspend_on_user_input") and os.name == "nt" and _user_took_control():
                if self.active:
                    self.suspended = True
                    self.active = False
                    self._record("suspended", {"reason": "User input detected."})
            time.sleep(0.15)

    def status(self) -> dict[str, Any]:
        self.load_policy()
        return {
            "mode": self.policy["mode"],
            "policy": dict(self.policy),
            "active": self.active,
            "suspended": self.suspended,
            "emergency": self.emergency,
            "history": list(self.history[-40:]),
            "vision_model_available": False,
            "windows_available": os.name == "nt",
            "uia_available": True,
            "cursor": _cursor_position() if os.name == "nt" else None,
        }

    def _record(self, action: str, details: dict[str, Any]) -> None:
        entry = {"at": _now(), "action": action, "details": details}
        self.history.append(entry)
        del self.history[:-200]
        log_path = get_config().computer_dir / "activity.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def _guard(self, *, control: bool, approved: bool) -> None:
        self.load_policy()
        if self.policy["mode"] == "disabled":
            raise PermissionError("Computer Use is disabled.")
        if self.emergency:
            raise PermissionError("Computer Use is stopped by the emergency control.")
        if self.suspended and control:
            raise PermissionError("Computer Use is suspended because the user took control.")
        require_permission("computer_observe", approved=approved)
        if control:
            if self.policy["mode"] == "observer":
                raise PermissionError("Observer mode cannot send mouse or keyboard input.")
            if self.policy["mode"] == "assisted" and not approved:
                raise PermissionAsk("computer_control", "Assisted mode requires approval for each control action.")
            require_permission("computer_control", approved=approved)
        now = time.time()
        self._action_times = [item for item in self._action_times if now - item < 60]
        if len(self._action_times) >= int(self.policy.get("max_actions_per_minute") or 20):
            raise PermissionError("Computer Use action limit reached.")
        self._action_times.append(now)
        governor.mark_inference()
        self.active = True
        self.start_watch()

    def observe(self, *, approved: bool = False) -> dict[str, Any]:
        self._guard(control=False, approved=approved)
        windows = list_windows()
        foreground = next((item for item in windows if item.get("foreground")), None)
        controls = list_controls(int(foreground["hwnd"])) if foreground else []
        from asnam.computer.uia import inspect_foreground

        uia = inspect_foreground()
        payload = {
            "foreground": foreground,
            "windows": windows[:40],
            "controls": uia.get("controls") or controls,
            "uia": uia,
            "protected": bool(foreground and is_protected_window(foreground)),
            "screenshot": None,
            "visual_understanding": False,
            "cursor": _cursor_position(),
            "note": "Observation uses window titles and accessibility controls first. No vision model is installed.",
        }
        self._record("observe", {"window_count": len(windows)})
        return payload

    def screenshot(self, *, approved: bool = False) -> dict[str, Any]:
        self._guard(control=False, approved=approved)
        path = capture_screen()
        self._record("screenshot", {"path": str(path)})
        return {
            "path": str(path),
            "visual_understanding": False,
            "note": "Screenshot stored locally. Visual content is not judged without a vision-capable model.",
        }

    def click(self, x: int, y: int, *, approved: bool = False) -> dict[str, Any]:
        self._guard(control=True, approved=approved)
        self._assert_scope()
        _ensure_windows()
        _set_cursor(int(x), int(y))
        _mouse_click()
        self._record("click", {"x": x, "y": y})
        return {"ok": True, "x": x, "y": y}

    def type_text(self, text: str, *, approved: bool = False) -> dict[str, Any]:
        self._guard(control=True, approved=approved)
        target = self._assert_scope()
        if not target or not target.get("foreground"):
            raise PermissionError("Computer Use can type only after the authorized window is in the foreground.")
        if target and is_protected_window(target):
            raise PermissionError("Refusing to type into a protected or sensitive window.")
        if _focused_is_password():
            raise PermissionError("Refusing to type into a password field.")
        _focus_text_control()
        time.sleep(0.15)
        try:
            _paste_text(text)
        except Exception:
            _type_text(text)
        self._record("type_text", {"chars": len(text)})
        return {"ok": True, "chars": len(text)}

    def press_hotkey(self, combo: str, *, approved: bool = False) -> dict[str, Any]:
        self._guard(control=True, approved=approved)
        target = self._assert_scope()
        if not target or not target.get("foreground"):
            raise PermissionError("Computer Use can send keys only after the authorized window is in the foreground.")
        if target and is_protected_window(target):
            raise PermissionError("Refusing to send keys to a protected or sensitive window.")
        if _focused_is_password():
            raise PermissionError("Refusing to send keys into a password field.")
        normalized = str(combo or "").strip().lower().replace(" ", "")
        allowed = {"ctrl+s", "ctrl+a", "enter", "tab", "escape"}
        if normalized not in allowed:
            raise PermissionError("That key combination is not allowed.")
        _focus_text_control()
        _press_hotkey(normalized)
        self._record("press_hotkey", {"combo": normalized})
        return {"ok": True, "combo": normalized}

    def launch(self, path: str, *, approved: bool = False) -> dict[str, Any]:
        self._guard(control=True, approved=approved)
        require_permission("external_apps", approved=approved)
        target = Path(path)
        allowed = [str(item).lower() for item in self.policy.get("allowed_apps") or []]
        if self.policy["mode"] in {"application_scoped", "assisted"} and allowed:
            if str(target).lower() not in allowed and target.name.lower() not in allowed:
                raise PermissionError("Application is not in the Computer Use allowlist.")
        if is_protected_name(target.name):
            raise PermissionError("Refusing to launch a protected system application.")
        os.startfile(str(target))  # type: ignore[attr-defined]
        self._record("launch", {"path": str(target)})
        return {"ok": True, "path": str(target)}

    def clipboard_read(self, *, approved: bool = False) -> dict[str, Any]:
        self._guard(control=False, approved=approved)
        text = _clipboard_text()
        self._record("clipboard_read", {"chars": len(text)})
        return {"text": text, "untrusted": True}

    def select_window(self, hwnd: int, *, approved: bool = False) -> dict[str, Any]:
        self._guard(control=True, approved=approved)
        _ensure_windows()
        import ctypes

        target = next((item for item in list_windows() if int(item["hwnd"]) == int(hwnd)), None)
        if target is None:
            raise PermissionError("The requested window is not available.")
        if is_protected_window(target):
            raise PermissionError("Refusing to select a protected or sensitive window.")
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.ShowWindow(int(hwnd), 9)
        foreground = int(user32.GetForegroundWindow() or 0)
        current_thread = int(kernel32.GetCurrentThreadId())
        foreground_thread = int(user32.GetWindowThreadProcessId(foreground, None) or 0) if foreground else 0
        target_thread = int(user32.GetWindowThreadProcessId(int(hwnd), None) or 0)
        if foreground_thread and foreground_thread != current_thread:
            user32.AttachThreadInput(current_thread, foreground_thread, True)
        if target_thread and target_thread != current_thread:
            user32.AttachThreadInput(current_thread, target_thread, True)
        user32.BringWindowToTop(int(hwnd))
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(int(hwnd))
        try:
            user32.SwitchToThisWindow(int(hwnd), True)
        except Exception:
            pass
        if target_thread and target_thread != current_thread:
            user32.AttachThreadInput(current_thread, target_thread, False)
        if foreground_thread and foreground_thread != current_thread:
            user32.AttachThreadInput(current_thread, foreground_thread, False)
        time.sleep(0.2)
        refreshed = next((item for item in list_windows() if int(item["hwnd"]) == int(hwnd)), target)
        self._record("select_window", {"hwnd": int(hwnd), "title": refreshed.get("title"), "foreground": refreshed.get("foreground")})
        if not refreshed.get("foreground"):
            raise PermissionError("The requested window could not be brought to the foreground.")
        return {"ok": True, "window": refreshed}

    def clipboard_write(self, text: str, *, approved: bool = False) -> dict[str, Any]:
        self._guard(control=True, approved=approved)
        _clipboard_set(text)
        self._record("clipboard_write", {"chars": len(text)})
        return {"ok": True}

    def _assert_scope(self) -> dict[str, Any] | None:
        windows = list_windows()
        foreground = next((item for item in windows if item.get("foreground")), None)
        if foreground and is_protected_window(foreground):
            raise PermissionError("The foreground window is protected.")
        if self.policy["mode"] == "application_scoped":
            allowed = [str(item).lower() for item in self.policy.get("allowed_apps") or []]
            title = str((foreground or {}).get("title") or "").lower()
            process = str((foreground or {}).get("process") or "").lower()
            if allowed and not any(item in title or item in process for item in allowed):
                raise PermissionError("Foreground application is outside the Computer Use scope.")
        return foreground


def is_protected_name(name: str) -> bool:
    lowered = name.lower()
    return lowered in PROTECTED_PROCESSES or any(marker in lowered for marker in PROTECTED_MARKERS)


def is_protected_window(window: dict[str, Any]) -> bool:
    title = str(window.get("title") or "")
    process = str(window.get("process") or "")
    return is_protected_name(title) or is_protected_name(process)


def _ensure_windows() -> None:
    if os.name != "nt":
        raise RuntimeError("Computer Use is implemented for Windows.")


def list_windows() -> list[dict[str, Any]]:
    _ensure_windows()
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    results: list[dict[str, Any]] = []
    foreground = user32.GetForegroundWindow()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _lparam):  # type: ignore[no-untyped-def]
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        results.append(
            {
                "hwnd": int(hwnd),
                "title": buffer.value,
                "pid": int(pid.value),
                "process": _process_name(int(pid.value)),
                "foreground": int(hwnd) == int(foreground),
                "protected": False,
            }
        )
        return True

    user32.EnumWindows(callback, 0)
    for item in results:
        item["protected"] = is_protected_window(item)
    return results


def list_controls(hwnd: int, limit: int = 40) -> list[dict[str, Any]]:
    _ensure_windows()
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    results: list[dict[str, Any]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(child, _lparam):  # type: ignore[no-untyped-def]
        if len(results) >= limit:
            return False
        length = user32.GetWindowTextLengthW(child)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(child, buffer, length + 1)
        class_buffer = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(child, class_buffer, 256)
        style = user32.GetWindowLongW(child, -16)
        password = bool(style & 0x20) or "password" in class_buffer.value.lower()
        results.append(
            {
                "hwnd": int(child),
                "title": "" if password else buffer.value,
                "class_name": class_buffer.value,
                "password": password,
            }
        )
        return True

    user32.EnumChildWindows(int(hwnd), callback, 0)
    return results


def _process_name(pid: int) -> str:
    try:
        import psutil

        return psutil.Process(pid).name()
    except Exception:
        return ""


def _cursor_position() -> dict[str, int] | None:
    if os.name != "nt":
        return None
    import ctypes

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    point = POINT()
    if not ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
        return None
    return {"x": int(point.x), "y": int(point.y)}


def capture_screen() -> Path:
    _ensure_windows()
    from PIL import ImageGrab

    image = ImageGrab.grab()
    path = get_config().computer_dir / "latest.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return path


def _set_cursor(x: int, y: int) -> None:
    import ctypes

    ctypes.windll.user32.SetCursorPos(int(x), int(y))


def _mouse_click() -> None:
    import ctypes

    ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
    ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)


def _focus_text_control() -> None:
    try:
        from asnam.computer.uia import inspect_foreground

        snapshot = inspect_foreground(limit=80)
        target = next(
            (
                item
                for item in snapshot.get("controls") or []
                if str(item.get("class_name") or "") in {"RichEditD2DPT", "Edit", "NotepadTextBox"}
                or int(item.get("control_type") or 0) in {50004, 50030}
            ),
            None,
        )
        bounds = (target or {}).get("bounds") or {}
        if bounds:
            x = int((int(bounds.get("left") or 0) + int(bounds.get("right") or 0)) / 2)
            y = int((int(bounds.get("top") or 0) + int(bounds.get("bottom") or 0)) / 2)
            if x > 0 and y > 0:
                _set_cursor(x, y)
                _mouse_click()
    except Exception:
        return


def _type_text(text: str) -> None:
    import ctypes
    from ctypes import wintypes

    ulong_ptr = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ulong_ptr),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ulong_ptr),
        ]

    class INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("union", INPUTUNION)]

    for char in text:
        for flags in (0x0004, 0x0004 | 0x0002):
            event = INPUT(type=1, union=INPUTUNION(ki=KEYBDINPUT(0, ord(char), flags, 0, 0)))
            sent = ctypes.windll.user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(event))
            if sent != 1:
                raise RuntimeError("Windows refused a keyboard input event.")


def _press_hotkey(combo: str) -> None:
    import ctypes
    from ctypes import wintypes

    ulong_ptr = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ulong_ptr),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ulong_ptr),
        ]

    class INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("union", INPUTUNION)]

    mapping = {
        "ctrl+s": [(0x11, 0), (0x53, 0), (0x53, 2), (0x11, 2)],
        "ctrl+a": [(0x11, 0), (0x41, 0), (0x41, 2), (0x11, 2)],
        "ctrl+v": [(0x11, 0), (0x56, 0), (0x56, 2), (0x11, 2)],
        "enter": [(0x0D, 0), (0x0D, 2)],
        "tab": [(0x09, 0), (0x09, 2)],
        "escape": [(0x1B, 0), (0x1B, 2)],
    }
    for vk, flags in mapping[combo]:
        event = INPUT(type=1, union=INPUTUNION(ki=KEYBDINPUT(vk, 0, flags, 0, 0)))
        sent = ctypes.windll.user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(event))
        if sent != 1:
            raise RuntimeError("Windows refused a keyboard input event.")


def _paste_text(text: str) -> None:
    previous = ""
    try:
        previous = _clipboard_text()
    except Exception:
        previous = ""
    _clipboard_set(text)
    time.sleep(0.05)
    _press_hotkey("ctrl+v")
    time.sleep(0.1)
    try:
        _clipboard_set(previous)
    except Exception:
        pass


def _clipboard_api():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    return user32, kernel32


def _clipboard_text() -> str:
    import ctypes

    user32, kernel32 = _clipboard_api()
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(13)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        text = ctypes.wstring_at(pointer) if pointer else ""
        kernel32.GlobalUnlock(handle)
        return text
    finally:
        user32.CloseClipboard()


def _clipboard_set(text: str) -> None:
    import ctypes

    user32, kernel32 = _clipboard_api()
    if not user32.OpenClipboard(None):
        raise RuntimeError("Could not open the clipboard.")
    try:
        user32.EmptyClipboard()
        data = text.encode("utf-16-le") + b"\x00\x00"
        handle = kernel32.GlobalAlloc(0x0002, len(data))
        if not handle:
            raise RuntimeError("Could not allocate clipboard memory.")
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            raise RuntimeError("Could not lock clipboard memory.")
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(13, handle):
            raise RuntimeError("Could not write clipboard text.")
    finally:
        user32.CloseClipboard()


def _focused_is_password() -> bool:
    # UI Automation password detection is best-effort; protected window titles still apply.
    try:
        import ctypes

        hwnd = ctypes.windll.user32.GetFocus()
        if not hwnd:
            return False
        style = ctypes.windll.user32.GetWindowLongW(hwnd, -16)
        return bool(style & 0x20)
    except Exception:
        return False


def _hotkey_pressed() -> bool:
    import ctypes

    user32 = ctypes.windll.user32
    return bool(user32.GetAsyncKeyState(0x11) & 0x8000 and user32.GetAsyncKeyState(0x10) & 0x8000 and user32.GetAsyncKeyState(0x7B) & 0x8000)


def _user_took_control() -> bool:
    import ctypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return False
    tick = ctypes.windll.kernel32.GetTickCount()
    idle_ms = tick - info.dwTime
    return idle_ms < 400


computer_engine = ComputerUseEngine()
