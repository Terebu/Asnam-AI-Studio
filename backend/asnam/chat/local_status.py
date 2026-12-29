"""Read-only disk capacity inspection, without shell commands or model guesses."""
from __future__ import annotations

import os
import re
import shutil
from typing import Any

_DRIVE = re.compile(r"(?:диск(?:е|а|у|ом)?|drive|disk)\b\s*[:«\"' ]*([a-zа-я])\b|\b([a-zа-я]):(?:[\\/]|\b|$)", re.I)
_CAPACITY = re.compile(r"(?:сколько|свободн|занят|ёмкост|емкост|размер|объ[её]м|мест[ао]|free|available|capacity|space|usage|used)", re.I)
_DISK = re.compile(r"(?:диск|накопител|drive|disk|storage)", re.I)
_OTHER = re.compile(r"(?:удал|очист|перенес|перемест|установ|скача|напиши|скрипт|команд|почему|как освободить|delete|remove|install|download|script|command|why|how to free|translate|переведи)", re.I)
_FOLLOWUP = re.compile(r"(?:самостоятельно|сам[аи]?|посмотр|проверь|проверить|узнай|можешь|можно|включить эту функцию|check|look|yourself|can you)", re.I)


def _letter(content: str) -> str | None:
    match = _DRIVE.search(content)
    if not match:
        # Common standalone drive letter followed by a colon and whitespace.
        match = re.search(r"\b([a-zа-я]):(?=\s|$)", content, re.I)
    if not match:
        return None
    letter = next((g for g in match.groups() if g), "").upper()
    return {"С": "C", "Д": "D", "Е": "E", "А": "A", "В": "B"}.get(letter, letter)


def disk_request(message: str, history: list[dict[str, Any]] | None = None) -> str | None:
    """Return a requested drive letter, or '*' for all local disks. None is not a status request."""
    message = message.strip()
    if not message or len(message) > 250 or "\n" in message or _OTHER.search(message):
        return None
    if _CAPACITY.search(message) and (_DISK.search(message) or _letter(message)):
        return _letter(message) or "*"
    if len(message) <= 100 and _FOLLOWUP.search(message) and re.search(r"\b(?:это|самостоятельно|сам|сама|it|yourself)\b|(?:включить эту функцию|^проверь[.!? ]*$|^посмотри[.!? ]*$|^check[.!? ]*$)", message, re.I):
        for entry in reversed((history or [])[-8:]):
            if entry.get("role") != "user":
                continue
            prior = str(entry.get("content") or "").strip()
            if _CAPACITY.search(prior) and (_DISK.search(prior) or _letter(prior)) and not _OTHER.search(prior):
                return _letter(prior) or "*"
            if not _FOLLOWUP.search(prior):
                break
    return None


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
