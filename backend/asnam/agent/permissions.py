"""Tri-state permission policy. Enforcement stays outside the language model."""

from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from asnam.config import get_config
from asnam.core.paths import PathValidationError, ensure_within_roots

PermissionLevel = Literal["deny", "ask", "allow_project"]

PERMISSION_KEYS = (
    "filesystem",
    "terminal",
    "internet",
    "downloads",
    "image_generate",
    "image_edit",
    "model_download",
    "training",
    "external_apps",
    "external_upload",
    "execute_downloaded",
    "computer_observe",
    "computer_control",
    "microphone",
)

EXPLICIT_AUTH_KEYS = {
    "internet",
    "downloads",
    "image_generate",
    "image_edit",
    "model_download",
    "external_apps",
    "external_upload",
    "execute_downloaded",
    "computer_observe",
    "computer_control",
    "microphone",
}

DEFAULT_LEVELS: dict[str, PermissionLevel] = {
    "filesystem": "allow_project",
    "terminal": "allow_project",
    "internet": "deny",
    "downloads": "deny",
    "image_generate": "deny",
    "image_edit": "deny",
    "model_download": "deny",
    "training": "deny",
    "external_apps": "deny",
    "external_upload": "deny",
    "execute_downloaded": "deny",
    "computer_observe": "deny",
    "computer_control": "deny",
    "microphone": "deny",
}

LEGACY_BOOL_MAP = {
    "read": "filesystem",
    "write": "filesystem",
    "create": "filesystem",
    "delete": "filesystem",
    "terminal": "terminal",
    "git": "filesystem",
    "git_commit": "filesystem",
    "network": "internet",
}


class PermissionDenied(PermissionError):
    """Raised when an agent action is outside the granted policy."""

    def __init__(self, detail: str, permission: str | None = None):
        super().__init__(detail)
        self.permission = permission


class PermissionAsk(PermissionError):
    """Raised when the user must approve an action."""

    def __init__(self, permission: str, detail: str) -> None:
        super().__init__(detail)
        self.permission = permission


@dataclass
class AgentPermissions:
    roots: list[str] = field(default_factory=list)
    levels: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_LEVELS))
    delete: bool = False
    git_commit: bool = False

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "roots": list(self.roots),
            "levels": dict(self.levels),
            "delete": self.delete,
            "git_commit": self.git_commit,
        }
        # Legacy booleans keep Phase 3 clients and tests working.
        payload.update(
            {
                "read": self.levels.get("filesystem") != "deny",
                "write": self.levels.get("filesystem") != "deny",
                "create": self.levels.get("filesystem") != "deny",
                "terminal": self.levels.get("terminal") != "deny",
                "git": self.levels.get("filesystem") != "deny",
                "network": self.levels.get("internet") == "allow_project",
            }
        )
        return payload

    def root_paths(self) -> list[Path]:
        return [Path(item).expanduser().resolve() for item in self.roots if item]


_permissions = AgentPermissions()
_loaded = False
_approvals: dict[str, bool] = {}
# Explicit chat approvals belong only to the requesting task context. A mutable
# set is shared with its asyncio.to_thread worker so consumption is observable.
_explicit: ContextVar[set[str] | None] = ContextVar("asnam_chat_approval", default=None)
_workspace_scope: ContextVar[Path | None] = ContextVar("asnam_workspace_scope", default=None)
_action_approvals: ContextVar[frozenset[str]] = ContextVar("asnam_action_approvals", default=frozenset())


def _permissions_path() -> Path:
    return get_config().data_dir / "agent-permissions.json"


def _normalize_level(value: Any) -> PermissionLevel:
    if value is True:
        return "allow_project"
    if value is False:
        return "deny"
    text = str(value).strip().lower()
    if text in {"deny", "denied"}:
        return "deny"
    if text in {"ask", "ask_every_time"}:
        return "ask"
    if text in {"allow", "allow_project", "always", "always_allow_within_project"}:
        return "allow_project"
    raise ValueError("Permission level must be deny, ask, or allow_project")


def _load_permissions() -> None:
    global _permissions, _loaded
    if _loaded:
        return
    path = _permissions_path()
    levels = dict(DEFAULT_LEVELS)
    roots: list[str] = []
    delete = False
    git_commit = False
    if path.is_file():
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            stored = {}
        roots = [str(item) for item in stored.get("roots") or []]
        delete = bool(stored.get("delete", False))
        git_commit = bool(stored.get("git_commit", False))
        stored_levels = stored.get("levels") or {}
        for key in PERMISSION_KEYS:
            if key in stored_levels:
                levels[key] = _normalize_level(stored_levels[key])
        for legacy, target in LEGACY_BOOL_MAP.items():
            if legacy in stored and target not in stored_levels:
                levels[target] = _normalize_level(stored[legacy])
    _permissions = AgentPermissions(roots=roots, levels=levels, delete=delete, git_commit=git_commit)
    _loaded = True


def get_permissions() -> AgentPermissions:
    _load_permissions()
    scoped = _workspace_scope.get()
    if scoped is not None:
        return replace(_permissions, roots=[str(scoped)])
    return _permissions


@contextmanager
def scoped_workspace(workspace: Path):
    """Use a user-selected task workspace without overwriting global authority."""
    _load_permissions()
    resolved = workspace.expanduser().resolve()
    if not resolved.is_dir():
        raise PermissionDenied(f"Workspace does not exist: {resolved}")
    roots = get_permissions().root_paths()
    if roots:
        try:
            ensure_within_roots(resolved, roots)
        except PathValidationError as exc:
            raise PermissionDenied(str(exc)) from exc
    token = _workspace_scope.set(resolved)
    try:
        yield
    finally:
        _workspace_scope.reset(token)


def set_permissions(patch: dict[str, Any]) -> AgentPermissions:
    global _permissions
    _load_permissions()
    # Settings edits must never persist the temporary project scope.
    current = _permissions
    roots = list(current.roots)
    levels = dict(current.levels)
    delete = current.delete
    git_commit = current.git_commit

    if "roots" in patch:
        if not isinstance(patch["roots"], list):
            raise ValueError("roots must be a list of directories")
        resolved_roots: list[str] = []
        for raw in patch["roots"]:
            path = Path(str(raw)).expanduser()
            if not path.exists() or not path.is_dir():
                raise ValueError(f"Permission root does not exist: {path}")
            resolved_roots.append(str(path.resolve()))
        roots = resolved_roots
    if "levels" in patch:
        if not isinstance(patch["levels"], dict):
            raise ValueError("levels must be an object")
        for key, value in patch["levels"].items():
            if key not in PERMISSION_KEYS:
                raise ValueError(f"Unknown permission key: {key}")
            levels[key] = _normalize_level(value)
    if "delete" in patch:
        delete = bool(patch["delete"])
    if "git_commit" in patch:
        git_commit = bool(patch["git_commit"])
    for legacy, target in LEGACY_BOOL_MAP.items():
        if legacy in patch and "levels" not in patch:
            levels[target] = _normalize_level(patch[legacy])
    for key in PERMISSION_KEYS:
        if key in patch and key != "levels":
            levels[key] = _normalize_level(patch[key])

    _permissions = AgentPermissions(roots=roots, levels=levels, delete=delete, git_commit=git_commit)
    path = _permissions_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_permissions.to_dict(), indent=2), encoding="utf-8")
    return _permissions


def reset_permissions() -> None:
    global _permissions, _loaded, _approvals
    _permissions = AgentPermissions()
    _loaded = True
    _approvals = {}
    _explicit.set(None)
    _workspace_scope.set(None)
    _action_approvals.set(frozenset())


@contextmanager
def scoped_action_approvals(permissions: set[str]):
    """Allow only explicitly approved checks for one concrete tool invocation.

    The worker may recheck the same permission during one operation; nothing
    is granted in global policy or to another chat or later tool call.
    """
    unknown = permissions.difference(PERMISSION_KEYS)
    if unknown:
        raise ValueError(f"Unknown permission: {sorted(unknown)}")
    token = _action_approvals.set(frozenset(permissions))
    try:
        yield
    finally:
        _action_approvals.reset(token)


def grant_approval(permission: str) -> None:
    if permission not in PERMISSION_KEYS:
        raise ValueError(f"Unknown permission key: {permission}")
    _approvals[permission] = True


def grant_explicit_approval(permission: str) -> None:
    """One-shot Chat approval. The user authorized this action; policy files stay unchanged."""
    if permission not in PERMISSION_KEYS:
        raise ValueError(f"Unknown permission key: {permission}")
    _explicit.set({permission})


def clear_approval(permission: str) -> None:
    _approvals.pop(permission, None)
    explicit = _explicit.get()
    if explicit is not None:
        explicit.discard(permission)


def require_root(path: Path) -> Path:
    roots = get_permissions().root_paths()
    if not roots:
        raise PermissionDenied("No filesystem roots are configured for the agent.")
    try:
        return ensure_within_roots(path, roots)
    except PathValidationError as exc:
        raise PermissionDenied(str(exc)) from exc


def require_permission(name: str, *, approved: bool = False, consume_ask: bool = True) -> None:
    policy = get_permissions()
    if name not in PERMISSION_KEYS:
        raise PermissionDenied(f"Unknown permission '{name}'.")
    if name in _action_approvals.get():
        return
    explicit = _explicit.get()
    if explicit is not None and name in explicit:
        if consume_ask:
            explicit.discard(name)
        return
    if approved and _approvals.get(name):
        if consume_ask:
            _approvals.pop(name, None)
        return
    level = policy.levels.get(name, "deny")
    if level == "deny":
        raise PermissionDenied(f"Permission '{name}' is denied.", permission=name)
    if level == "allow_project":
        return
    if approved or _approvals.get(name):
        if consume_ask:
            _approvals.pop(name, None)
        return
    raise PermissionAsk(name, f"Permission '{name}' requires approval for this action.")


def require_flag(name: str) -> None:
    mapping = {
        "read": "filesystem",
        "write": "filesystem",
        "create": "filesystem",
        "terminal": "terminal",
        "git": "filesystem",
        "network": "internet",
        "delete": "filesystem",
        "git_commit": "filesystem",
    }
    if name == "delete" and not get_permissions().delete:
        raise PermissionDenied("Permission 'delete' is denied.")
    if name == "git_commit" and not get_permissions().git_commit:
        raise PermissionDenied("Permission 'git_commit' is denied.")
    require_permission(mapping.get(name, name))
