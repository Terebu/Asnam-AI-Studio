"""Chat permission waiters. Approval is explicit and never silent."""

from __future__ import annotations

import asyncio
from typing import Any

_waiters: dict[int, asyncio.Future[str]] = {}


def permission_prompt(permission: str, language: str, tool: str) -> dict[str, str]:
    labels = {
        "internet": {
            "en": "Internet access is currently denied by a permission setting. The studio can search or open websites only after you approve this request.",
            "ru": "Доступ в интернет сейчас запрещён настройкой разрешений. Студия сможет искать или открывать сайты только после вашего одобрения.",
            "ja": "インターネットアクセスは権限設定で拒否されています。承認後に検索やページ閲覧ができます。",
        },
        "image_generate": {
            "en": "Image generation is currently denied by a permission setting. Approve this request to generate the image.",
            "ru": "Генерация изображений сейчас запрещена настройкой разрешений. Одобрите запрос, чтобы создать изображение.",
            "ja": "画像生成は権限設定で拒否されています。生成するにはこの要求を承認してください。",
        },
        "computer_observe": {
            "en": "Computer observation is currently denied by a permission setting.",
            "ru": "Наблюдение за компьютером сейчас запрещено настройкой разрешений.",
            "ja": "コンピューターの観察は権限設定で拒否されています。",
        },
        "computer_control": {
            "en": "Computer control is currently denied by a permission setting.",
            "ru": "Управление компьютером сейчас запрещено настройкой разрешений.",
            "ja": "コンピューター操作は権限設定で拒否されています。",
        },
        "downloads": {
            "en": "Downloads are currently denied by a permission setting.",
            "ru": "Загрузки сейчас запрещены настройкой разрешений.",
            "ja": "ダウンロードは権限設定で拒否されています。",
        },
    }
    table = labels.get(permission) or {
        "en": f"Permission '{permission}' is required for {tool}.",
        "ru": f"Для действия «{tool}» требуется разрешение «{permission}».",
        "ja": f"「{tool}」には権限「{permission}」が必要です。",
    }
    text = table.get(language) or table["en"]
    return {"permission": permission, "tool": tool, "message": text}


async def wait_for_decision(task_id: int) -> str:
    loop = asyncio.get_running_loop()
    future: asyncio.Future[str] = loop.create_future()
    _waiters[task_id] = future
    try:
        return await future
    finally:
        _waiters.pop(task_id, None)


def resolve_decision(task_id: int, decision: str) -> dict[str, Any]:
    future = _waiters.get(task_id)
    if future is None or future.done():
        raise RuntimeError("This chat task is not waiting for a permission decision.")
    normalized = "approve" if decision in {"approve", "approved", "allow"} else "reject"
    future.get_loop().call_soon_threadsafe(future.set_result, normalized)
    return {"task_id": task_id, "decision": normalized}


def cancel_wait(task_id: int) -> None:
    future = _waiters.get(task_id)
    if future is not None and not future.done():
        future.get_loop().call_soon_threadsafe(future.set_result, "reject")
