"""Path validation helpers. All user-supplied paths must pass through here."""

from __future__ import annotations

from pathlib import Path


class PathValidationError(ValueError):
    """Raised when a path is unsafe or outside allowed roots."""


def resolve_existing_path(raw: str | Path) -> Path:
    path = Path(raw).expanduser()
    if not path.exists():
        raise PathValidationError(f"Path does not exist: {path}")
    return path.resolve()


def ensure_within_roots(path: Path, roots: list[Path]) -> Path:
    resolved = path.expanduser().resolve()
    for root in roots:
        try:
            resolved.relative_to(root.expanduser().resolve())
            return resolved
        except ValueError:
            continue
    allowed = ", ".join(str(root) for root in roots)
    raise PathValidationError(
        f"Path '{resolved}' is outside allowed directories: {allowed}"
    )


def validate_storage_path(raw: str | Path, roots: list[Path]) -> Path:
    candidate = Path(raw).expanduser()
    if ".." in candidate.parts:
        raise PathValidationError("Parent-directory traversal is not allowed.")
    resolved = candidate.resolve()
    return ensure_within_roots(resolved, roots)
