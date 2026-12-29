"""Unified Chat tool registry. The model chooses tools; enforcement stays outside the model."""

from __future__ import annotations

from pathlib import Path
from contextlib import nullcontext
import os
import stat
from typing import Any

from asnam.agent.permissions import get_permissions, require_permission, require_root, scoped_workspace
from asnam.agent.tools import ToolError, execute_tool
from asnam.config import get_config
from asnam.plugins.api import list_plugins
from asnam.research.engine import list_notes
from asnam.verification.engine import VerificationError, normalize_criterion, verify_all

TOOL_SPECS: list[dict[str, Any]] = [
    {"name":"lab_list_suites","permission":None,"activity":"Checking approved laboratory test suites",
     "description":"List existing independently approved lab evaluation suites by title and ID, without test inputs or hidden answers. If one matches the capability gap, include its ID when requesting lab review.",
     "parameters":{"type":"object","properties":{}}},
    {
        "name": "request_lab_review",
        "permission": None,
        "activity": "Requesting a lab experiment",
        "description": "Propose a missing software capability for the user to review in Laboratory. Use only if no existing tool can accomplish the task, not for missing facts, denied permissions or instructions to evade policy. User approval required. No code or weights are modified.",
        "parameters": {"type":"object","properties":{"gap":{"type":"string","description":"Specific missing capability, at most 400 characters"},"hypothesis":{"type":"string","description":"Proposed safe improvement and how to verify it, at most 600 characters"},"research_topic":{"type":"string","description":"Optional generic public documentation topic, no files, personal data or paths, at most 180 characters"},"suite_id":{"type":"string","description":"Optional suitable approved evaluation suite ID obtained from lab_list_suites; omit if none"}},"required":["gap","hypothesis"]},
    },
    {
        "name": "system_disk_usage",
        "permission": None,
        "activity": "Checking local disk capacity",
        "description": "Read real disk free/used/total capacity on the user's local computer, without commands. Use this when asked how much disk space is free. No file contents or network disks.",
        "parameters": {"type": "object", "properties": {"drive": {"type": "string", "description": "Single drive letter such as C or D, or * for all local fixed disks"}}},
    },
    {
        "name": "web_search",
        "permission": "internet",
        "activity": "Searching the internet",
        "description": "Search the internet. Returns titles and URLs. Open a result to read the page.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Search query"}},
            "required": ["query"],
        },
    },
    {
        "name": "fetch_url",
        "permission": "internet",
        "activity": "Reading a website",
        "description": "Fetch a public URL and return extracted text.",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "research_search",
        "permission": "internet",
        "activity": "Searching the internet",
        "description": "Search with the research browser.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "research_open",
        "permission": "internet",
        "activity": "Reading a website",
        "description": "Open a URL in the research browser.",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "inspect_project",
        "permission": "filesystem",
        "activity": "Inspecting project files",
        "description": "List authorized project files.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "list_dir",
        "permission": "filesystem",
        "activity": "Inspecting project files",
        "description": "List an authorized directory. Includes a README excerpt when present.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Relative or authorized absolute path"}},
        },
    },
    {
        "name": "read_file",
        "permission": "filesystem",
        "activity": "Inspecting project files",
        "description": "Read an authorized text file.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "permission": "filesystem",
        "activity": "Updating project files",
        "description": "Write an authorized text file.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
        },
    },
    {
        "name": "replace_text",
        "permission":"filesystem",
        "activity":"Applying exact code edit",
        "description":"Atomically replace exactly one matching source text in an authorized UTF-8 file; read_file first and preserve unrelated code.",
        "parameters":{"type":"object","properties":{"path":{"type":"string"},"old":{"type":"string"},"new":{"type":"string"}},"required":["path","old","new"]},
    },
    {
        "name": "run_command",
        "permission": "terminal",
        "activity": "Running a local command",
        "description": "Run a local command. On Windows use Python raw strings or forward slashes for paths.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "timeout_s": {"type": "integer"},
            },
            "required": ["command"],
        },
    },
    {
        "name": "image_status",
        "permission": None,
        "activity": "Checking image engines",
        "description": "Report local image engine status.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "image_generate",
        "permission": "image_generate",
        "activity": "Generating an image",
        "description": "Generate an image with Stable Diffusion.",
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "negative_prompt": {"type": "string"},
                "width": {"type": "integer"},
                "height": {"type": "integer"},
                "steps": {"type": "integer"},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "computer_observe",
        "permission": "computer_observe",
        "activity": "Observing the computer",
        "description": "Observe authorized desktop windows.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "voice_speak",
        "permission": None,
        "activity": "Synthesizing speech",
        "description": "Synthesize speech only when the user asks to hear the reply.",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "knowledge_search",
        "permission": "filesystem",
        "activity": "Searching local knowledge",
        "description": "Search local notes and project files.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "amcc_scan",
        "permission": "filesystem",
        "activity": "Running AMCC technical audit",
        "description": "Run real read-only AMCC static analysis of an authorized Ren'Py project or ZIP/APK/IPA/RPA; reports errors, warnings and modeled platform risks, not device execution. Use this for technical/mobile compatibility audits rather than guessing.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Authorized project directory or archive path; defaults to current workspace"},
                "platform": {"type": "string", "enum": ["all", "windows", "android", "ios"]},
                "renpy": {"type": "string", "description": "Ren'Py version, defaults to 8.4.1"},
                "kind": {"type": "string", "enum": ["auto", "mod", "full"]},
            },
        },
    },
    {
        "name":"media_analyze", "permission":"filesystem", "activity":"Analyzing local media",
        "description":"Analyze an authorized local image, audio or video using actual local OCR/vision/Whisper engines where available. No cloud. Report only returned observations and limitations.",
        "parameters":{"type":"object","properties":{"path":{"type":"string"},"upload_id":{"type":"string"}}, "required":[]},
    },
    {
        "name": "verify_result",
        "permission": "filesystem",
        "activity": "Verifying results",
        "description": "Verify files or command results.",
        "parameters": {
            "type": "object",
            "properties": {
                "criteria": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Each item needs type plus path or command. file_contains also needs text.",
                }
            },
            "required": ["criteria"],
        },
    },
    {
        "name": "list_plugins",
        "permission": None,
        "activity": "Listing plugins",
        "description": "List installed plugin manifests.",
        "parameters": {"type": "object", "properties": {}},
    },
]

_SPEC_BY_NAME = {item["name"]: item for item in TOOL_SPECS}

ACTIVITY_LABELS = {
    "en": {item["name"]: item["activity"] for item in TOOL_SPECS},
    "ru": {
        "web_search": "Поиск в интернете",
        "fetch_url": "Чтение сайта",
        "research_search": "Поиск в интернете",
        "research_open": "Чтение сайта",
        "inspect_project": "Просмотр файлов проекта",
        "list_dir": "Просмотр файлов проекта",
        "read_file": "Чтение файла",
        "write_file": "Запись файла",
        "run_command": "Выполнение команды",
        "image_status": "Проверка генераторов изображений",
        "image_generate": "Генерация изображения",
        "computer_observe": "Наблюдение за компьютером",
        "voice_speak": "Синтез речи",
        "knowledge_search": "Поиск в локальных знаниях",
        "amcc_scan": "Технический аудит AMCC",
        "verify_result": "Проверка результата",
        "list_plugins": "Список плагинов",
    },
    "ja": {
        "web_search": "インターネットを検索しています",
        "fetch_url": "ウェブサイトを読んでいます",
        "research_search": "インターネットを検索しています",
        "research_open": "ウェブサイトを読んでいます",
        "inspect_project": "プロジェクトファイルを確認しています",
        "list_dir": "プロジェクトファイルを確認しています",
        "read_file": "ファイルを読んでいます",
        "write_file": "ファイルを更新しています",
        "run_command": "コマンドを実行しています",
        "image_status": "画像エンジンを確認しています",
        "image_generate": "画像を生成しています",
        "computer_observe": "コンピューターを確認しています",
        "voice_speak": "音声を合成しています",
        "knowledge_search": "ローカル知識を検索しています",
        "amcc_scan": "AMCC技術検査",
        "verify_result": "結果を検証しています",
        "list_plugins": "プラグインを一覧しています",
    },
}


def chat_workspace() -> Path:
    roots = get_permissions().root_paths()
    if roots:
        return roots[0]
    fallback = get_config().data_dir / "projects" / "chat"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def list_tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": item["name"],
                "description": item["description"],
                "parameters": item["parameters"],
            },
        }
        for item in TOOL_SPECS
    ]


def tool_activity_label(name: str, language: str = "en") -> str:
    labels = ACTIVITY_LABELS.get(language) or ACTIVITY_LABELS["en"]
    return labels.get(name) or ACTIVITY_LABELS["en"].get(name) or name


def tool_permission(name: str) -> str | None:
    spec = _SPEC_BY_NAME.get(name)
    if spec is None:
        return None
    permission = spec.get("permission")
    return str(permission) if permission else None


def _linked(path: Path) -> bool:
    try:
        st = path.lstat()
        return path.is_symlink() or bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    except OSError:
        return True


def _knowledge_search(workspace: Path, query: str) -> dict[str, Any]:
    needle = query.strip().lower()
    notes = []
    for item in list_notes(limit=40):
        blob = " ".join(str(item.get(key) or "") for key in ("title", "excerpt", "source_url", "query")).lower()
        if needle and needle in blob:
            notes.append(
                {
                    "title": item.get("title"),
                    "source_url": item.get("source_url"),
                    "excerpt": str(item.get("excerpt") or "")[:240],
                }
            )
        if len(notes) >= 6:
            break
    files = []
    inspected = 0
    if workspace.is_dir() and needle:
        for current, dirs, names in os.walk(workspace, followlinks=False):
            dirs[:] = [name for name in dirs if name not in {".git", ".venv", "node_modules", "__pycache__"} and not _linked(Path(current) / name)]
            for name in names:
                path = Path(current) / name
                inspected += 1
                if inspected > 2000 or len(files) >= 6:
                    break
                if _linked(path) or path.suffix.lower() not in {".md", ".txt", ".py", ".json", ".rst"}:
                    continue
                try:
                    require_root(path)
                    if not path.is_file():
                        continue
                    with path.open("rb") as handle:
                        text = handle.read(64 * 1024).decode("utf-8", errors="replace")
                except (OSError, PermissionError):
                    continue
                if needle in text.lower():
                    files.append({"path": str(path), "excerpt": text[:240]})
            if inspected > 2000 or len(files) >= 6:
                break
    return {
        "query": query,
        "notes": notes,
        "files": files,
        "note": "This is a local keyword search. A vector knowledge index is not installed.",
    }


def _speech_requested(user_text: str) -> bool:
    sample = (user_text or "").lower()
    markers = (
        "speak",
        "voice",
        "aloud",
        "read this out",
        "озвуч",
        "вслух",
        "голосом",
        "прочитай вслух",
        "синтез",
        "読み上げ",
        "音声",
    )
    return any(marker in sample for marker in markers)


def execute_registered_tool(
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    workspace: Path | None = None,
    approved: bool = False,
    user_text: str = "",
) -> dict[str, Any]:
    if name not in _SPEC_BY_NAME:
        raise ToolError(f"Unknown chat tool: {name}")
    root = workspace or chat_workspace()
    args = dict(arguments or {})
    permission = tool_permission(name)
    scope = scoped_workspace(root) if permission in {"filesystem", "terminal"} else nullcontext()
    with scope:
        if name == "lab_list_suites":
            from asnam.lab.service import lab
            suites=lab.list().get("suites",[])
            return {"tool":name,"ok":True,"result":{"suites":[{"id":s["id"],"name":s["name"],"case_count":len(s["cases"])} for s in suites[:15]],"note":"Select only a relevant suite. Test inputs and held-out answers are not exposed."}}
        if name == "request_lab_review":
            raise ToolError("Laboratory review must be requested through a user-visible chat approval.")
        if name == "system_disk_usage":
            from asnam.chat.local_status import disk_usage, format_disk_usage
            from asnam.chat.language import detect_language
            result = disk_usage(str(args.get("drive") or "*"))
            # Authoritative display is produced solely by this trusted local tool.
            # The model still decides whether to call it and what arguments to use.
            return {"tool": name, "ok": bool(result["disks"]), "result": result,
                    "verified_answer": format_disk_usage(result, detect_language(user_text))}
        if name == "media_analyze":
            from asnam.media.engine import analyze_media, analyze_upload
            if bool(args.get("path"))==bool(args.get("upload_id")):
                raise ToolError("Provide exactly one authorized local media path or attachment ID.")
            if args.get("upload_id"):
                # Attachments may be referenced only when explicitly supplied in the current request.
                aid=str(args["upload_id"])
                if aid not in user_text:raise ToolError("Attachment ID must be supplied by the user in the current request.")
                result=analyze_upload(aid)
            else:result=analyze_media(str(args["path"]),workspace=root,approved=approved)
            return {"tool":name,"ok":True,"result":result}
        if name == "knowledge_search":
            require_permission("filesystem", approved=approved)
            require_root(root)
            return {"tool": name, "ok": True, "result": _knowledge_search(root, str(args.get("query") or ""))}
        if name == "list_plugins":
            return {"tool": name, "ok": True, "result": {"plugins": list_plugins()}}
        if name == "voice_speak" and not _speech_requested(user_text):
            return {
                "tool": name,
                "ok": False,
                "result": {"detail": "Speech was not requested. Reply in text unless the user asks to hear the answer."},
            }
        if name == "verify_result":
            require_permission("filesystem", approved=approved)
            require_root(root)
            criteria = args.get("criteria") or []
            if isinstance(criteria, dict):
                criteria = [criteria]
            try:
                normalized = [normalize_criterion(criterion) for criterion in criteria]
                # Chat verification may not bypass run_command's permission and safety checks.
                if any(c.get("type") in {"command_succeeds", "pytest"} for c in normalized):
                    raise ToolError("Run commands and tests using the dedicated run_command tool; verify_result checks file artifacts only.")
                result = verify_all(root, normalized)
            except VerificationError as exc:
                raise ToolError(str(exc)) from exc
            return {"tool": name, "ok": bool(result.get("ok")), "result": result}
        action = {**args, "action": name}
        return execute_tool(root, action, approved=approved)
