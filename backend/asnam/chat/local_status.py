"""Read-only disk capacity inspection, without shell commands or model guesses."""
from __future__ import annotations

import os
import re
import shutil
from typing import Any

def disk_usage(drive: str = "*") -> dict[str, Any]:
    drive = str(drive or "*").upper().strip().rstrip(":/\\")
    if drive != "*" and not re.fullmatch(r"[A-Z]", drive):
        raise ValueError("Use a single drive letter or '*' (all local fixed disks).")
    if os.name == "nt":
        import ctypes
        fixed = [f"{chr(i)}:\\" for i in range(65, 91) if ctypes.windll.kernel32.GetDriveTypeW(f"{chr(i)}:\\") == 3]
        roots = fixed if drive == "*" else [p for p in fixed if p[0] == drive]
    else:
        roots = ["/"] if drive == "*" else []
    rows = []
    errors = []
    for path in roots:
        try:
            total, used, free = shutil.disk_usage(path)
        except OSError:
            errors.append(path)
        else:
            rows.append({"drive": path, "total_bytes": total, "used_bytes": used, "free_bytes": free})
    return {"disks": rows, "unavailable": errors, "requested": drive, "source": "local operating system / shutil.disk_usage"}


def format_disk_usage(result: dict[str, Any], language: str) -> str:
    ru = language == "ru"
    lines = []
    for d in result["disks"]:
        label = d["drive"].rstrip("\\:")
        free, total, used = (d[k] / 1024**3 for k in ("free_bytes", "total_bytes", "used_bytes"))
        if ru:
            lines.append(f"Диск {label}: свободно **{free:.2f} ГиБ** из {total:.2f} ГиБ (занято {used:.2f} ГиБ).")
        else:
            lines.append(f"Disk {label}: **{free:.2f} GiB free** of {total:.2f} GiB ({used:.2f} GiB used).")
    if not lines:
        return "Не удалось получить данные указанного локального диска. Проверьте, подключён ли он." if ru else "No capacity data for that local disk. Check whether it is connected."
    if result["unavailable"]:
        lines.append(("Не удалось прочитать: " if ru else "Unavailable: ") + ", ".join(result["unavailable"]))
    lines.append("Проверено напрямую в операционной системе. Командная строка не требуется." if ru else "Measured directly from the operating system; no command line needed.")
    return "\n".join(lines)
