"""Detect the user's language and keep assistant replies consistent."""

from __future__ import annotations

import re
from typing import Any

_JA = re.compile(r"[\u3040-\u30ff]")
_RU = re.compile(r"[\u0400-\u04ff]")
_CJK = re.compile(r"[\u4e00-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")

LANGUAGE_NAMES = {
    "ru": "Russian",
    "en": "English",
    "ja": "Japanese",
    "zh": "Chinese",
}

TOOL_INSTRUCTIONS = (
    "You are ASNAM AI Studio running locally, not a cloud chatbot. You can actually use the provided tools. "
    "Use a suitable tool yourself for current information, local computer facts, files, images or verification; never substitute instructions to the user. "
    "If no available tool can actually perform the requested capability, use lab_list_suites to find a relevant approved evaluation suite, then request_lab_review with a precise gap and safe testable hypothesis; do NOT request a lab review for a routine permission denial or merely unknown public fact. "
    "For disk free/used capacity use system_disk_usage instead of suggesting CMD or terminal commands. "
    "For Ren'Py and mobile compatibility use amcc_scan; its static and simulated findings are not device certification. "
    "Do not invent URLs or results. If a tool is blocked by a permission setting, name that permission. "
    "Do not claim a capability is technically unavailable when it is only denied by permissions. "
    "A directory listing is not enough when the answer depends on file contents; read the relevant files. "
    "After search, open a reliable result before summarizing. If a command fails, use the error output. "
    "Call voice_speak only when the user asks to hear the answer. After tools finish, reply with the actual results. "
    "Keep the final answer concise and finish every URL completely. "
    "Copy source URLs exactly from tool results. On Windows, use Python raw strings or forward slashes for file paths."
)


def detect_language(text: str) -> str:
    sample = text or ""
    if _JA.search(sample):
        return "ja"
    if _RU.search(sample):
        return "ru"
    if _CJK.search(sample) and not _LATIN.search(sample):
        return "zh"
    if _LATIN.search(sample):
        return "en"
    return "en"


def reply_wrong_language(reply: str, language: str, user_text: str) -> bool:
    if unexpected_foreign_script(reply, language, user_text):
        return True
    if language != "ru":
        return False
    cleaned = re.sub(r"https?://\S+", " ", reply or "")
    first = next((line.strip() for line in cleaned.splitlines() if line.strip()), "")
    if bool(first) and bool(_LATIN.search(first)) and not _RU.search(first):
        return True
    return bool(re.search(r"\b[A-Za-z]{3,}(?:[\s\-]+[A-Za-z]{3,}){2,}\b", cleaned))


def unexpected_foreign_script(reply: str, language: str, user_text: str) -> bool:
    """True when the reply contains unexplained CJK that the user did not request."""
    if language == "zh":
        return False
    requested = (user_text or "").lower()
    if any(token in requested for token in ("chinese", "中文", "китайск", "translate", "перевод", "翻訳")):
        return False
    if _CJK.search(user_text or ""):
        return False
    cjk_chars = len(_CJK.findall(reply or ""))
    if cjk_chars < 2:
        return False
    if language == "ja":
        return len(_JA.findall(reply or "")) == 0
    return True


def language_instruction(language: str) -> str:
    name = LANGUAGE_NAMES.get(language, "the user's language")
    if language == "ru":
        return (
            "Отвечай связным русским языком, если пользователь не попросил другой язык. "
            "Не смешивай русский с китайским, турецким или другими посторонними фрагментами. "
            "Сохраняй код, цитаты и запрошенные переводы без изменений."
        )
    if language == "ja":
        return (
            "ユーザーが別の言語を指定しない限り、自然な日本語で答えてください。"
            "無関係な外国語の断片を混ぜないでください。コード、引用、依頼された翻訳はそのまま残してください。"
        )
    return (
        f"Reply in coherent {name} unless the user explicitly asks for another language. "
        "Do not mix in unrelated foreign-language fragments. Preserve code, quotations, and requested translations."
    )


def build_system_prompt(user_prompt: str, existing: str | None = None) -> str:
    language = detect_language(user_prompt)
    parts = []
    base = (existing or "").strip()
    if base:
        parts.append(base)
    parts.append(language_instruction(language))
    parts.append(TOOL_INSTRUCTIONS)
    return "\n\n".join(parts)


def generation_defaults(language: str) -> dict[str, Any]:
    # Q4_K_M Qwen 2.5 is more stable with moderate temperature and nucleus sampling.
    temperature = 0.6 if language in {"ru", "ja"} else 0.7
    return {"temperature": temperature, "top_p": 0.9}
