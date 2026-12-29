"""Playwright research engine with an isolated Chromium profile."""

from __future__ import annotations

import json
import os
import queue
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote_plus, urlparse

from asnam.agent.permissions import require_permission
from asnam.config import get_config
from asnam.core.database import session_factory
from asnam.core.models import ResearchNote
from asnam.security.guardian import audit, sanitize_untrusted_text

_lock = threading.Lock()
_playwright = None
_browser = None
_context = None
_page = None
_logs: list[dict[str, Any]] = []
_last_state: dict[str, Any] = {"open": False}
_visited: list[dict[str, Any]] = []
_jobs: queue.Queue[Any] = queue.Queue()
_worker: threading.Thread | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _log(message: str, **details: Any) -> None:
    entry = {"at": _now(), "message": message, "details": details}
    _logs.append(entry)
    del _logs[:-200]


def research_status() -> dict[str, Any]:
    config = get_config()
    return {
        "playwright_available": _playwright_importable(),
        "browser_open": _page is not None,
        "profile_dir": str(config.browser_profile_dir),
        "browsers_path": str(config.playwright_dir),
        "last_state": dict(_last_state),
        "visited": list(_visited[-30:]),
        "query": _last_state.get("query") or "",
        "logs": list(_logs[-40:]),
        "notes": list_notes(limit=20),
        "download_progress": dict(_last_state.get("download_progress") or {}),
    }


def _playwright_importable() -> bool:
    try:
        import playwright  # noqa: F401

        return True
    except ImportError:
        return False


def _worker_loop() -> None:
    while True:
        job = _jobs.get()
        if job is None:
            break
        fn, args, kwargs, done, box = job
        try:
            box["result"] = fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc
        finally:
            done.set()


def _on_browser_thread(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Playwright Sync API cannot run on a thread that already owns an asyncio loop."""
    global _worker
    if threading.current_thread().name == "asnam-research-browser":
        return fn(*args, **kwargs)
    if _worker is None or not _worker.is_alive():
        _worker = threading.Thread(target=_worker_loop, name="asnam-research-browser", daemon=True)
        _worker.start()
    done = threading.Event()
    box: dict[str, Any] = {}
    _jobs.put((fn, args, kwargs, done, box))
    done.wait()
    if "error" in box:
        raise box["error"]
    return box.get("result")


def _ensure_browser(*, headed: bool = False):
    global _playwright, _browser, _context, _page
    if _page is not None:
        return _page
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Playwright is not installed in the project virtual environment.") from exc
    config = get_config()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(config.playwright_dir)
    config.browser_profile_dir.mkdir(parents=True, exist_ok=True)
    config.playwright_dir.mkdir(parents=True, exist_ok=True)
    _playwright = sync_playwright().start()
    _context = _playwright.chromium.launch_persistent_context(
        user_data_dir=str(config.browser_profile_dir),
        headless=not headed,
        viewport={"width": 1280, "height": 800},
        accept_downloads=False,
        args=["--disable-extensions"],
    )
    _browser = _context.browser
    _page = _context.pages[0] if _context.pages else _context.new_page()
    _log("Opened isolated Chromium profile.", headed=headed)
    audit("research_browser", "Opened isolated research browser.")
    return _page


def close_browser() -> dict[str, Any]:
    return _on_browser_thread(_close_browser_impl)


def _close_browser_impl() -> dict[str, Any]:
    global _playwright, _browser, _context, _page
    with _lock:
        if _context is not None:
            _context.close()
        if _playwright is not None:
            _playwright.stop()
        _playwright = None
        _browser = None
        _context = None
        _page = None
        _last_state["open"] = False
        _log("Closed research browser.")
    return research_status()


def _capture(page) -> dict[str, Any]:
    config = get_config()
    shot = config.research_dir / "latest.png"
    try:
        page.screenshot(path=str(shot), full_page=False)
        screenshot = str(shot)
    except Exception:
        screenshot = ""
    text = ""
    try:
        text = page.inner_text("body")
    except Exception:
        text = ""
    sanitized = sanitize_untrusted_text(text, limit=6000)
    links: list[dict[str, str]] = []
    try:
        raw_links = page.eval_on_selector_all(
            ".mw-search-result-heading a, a.result__a, .result__title a",
            "els => els.slice(0, 16).map(e => ({href: e.href, text: (e.innerText || '').trim().slice(0, 120)}))",
        )
        if not raw_links:
            raw_links = page.eval_on_selector_all(
                "main a[href], #mw-content-text a[href], a[href]",
                "els => els.slice(0, 24).map(e => ({href: e.href, text: (e.innerText || '').trim().slice(0, 120)}))",
            )
        seen: set[str] = set()
        for item in raw_links or []:
            href = str(item.get("href") or "")
            if href.startswith("http") and href not in seen and "wikipedia.org/wiki/Special:" not in href:
                seen.add(href)
                links.append({"url": href, "text": str(item.get("text") or "")})
    except Exception as exc:
        _log("Could not extract page links.", error=str(exc))
        links = []
    state = {
        "open": True,
        "url": page.url,
        "title": page.title(),
        "excerpt": sanitized["text"],
        "links": links[:16],
        "injection_markers": sanitized["injection_markers"],
        "screenshot": screenshot,
        "untrusted": True,
    }
    _last_state.update(state)
    _visited.append({"url": state.get("url"), "title": state.get("title"), "at": _now()})
    del _visited[:-40]
    try:
        from asnam.preview.store import preview_store

        shot = Path(str(state.get("screenshot") or ""))
        image_bytes = shot.read_bytes() if shot.is_file() else None
        preview_store.update(
            "research",
            {"url": state.get("url"), "title": state.get("title"), "query": state.get("query"), "available": True},
            image_bytes=image_bytes,
        )
    except Exception:
        pass
    return state


def _validate_research_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Research can open only http and https URLs.")
    return url


def open_url(url: str, *, approved: bool = False, headed: bool = False) -> dict[str, Any]:
    require_permission("internet", approved=approved)
    safe = _validate_research_url(url)
    return _on_browser_thread(_open_url_impl, safe, headed)


def _open_url_impl(safe: str, headed: bool) -> dict[str, Any]:
    with _lock:
        page = _ensure_browser(headed=headed)
        page.goto(safe, wait_until="domcontentloaded", timeout=30000)
        state = _capture(page)
        _log("Opened URL.", url=safe)
        return state


def _search_blocked(state: dict[str, Any]) -> bool:
    excerpt = str(state.get("excerpt") or "").lower()
    title = str(state.get("title") or "").strip()
    links = state.get("links") or []
    return (not title and not links) or "anonymized error code" in excerpt or "please email us" in excerpt


def search(query: str, *, approved: bool = False, headed: bool = False) -> dict[str, Any]:
    require_permission("internet", approved=approved)
    url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
    state = open_url(url, approved=True, headed=headed)
    if _search_blocked(state):
        from asnam.net.research import web_search

        http = web_search(query, approved=True)
        results = list(http.get("results") or [])
        if results:
            state["results"] = results
            state["links"] = [
                {"url": str(item.get("url") or ""), "text": str(item.get("title") or "")}
                for item in results
                if str(item.get("url") or "").startswith("http")
            ]
            state["excerpt"] = str(http.get("excerpt") or state.get("excerpt") or "")
            state["search_fallback"] = "http"
            _log("Primary search page was blocked; using HTTP search results.", query=query, count=len(results))
        else:
            fallback = f"https://en.wikipedia.org/w/index.php?search={quote_plus(query)}"
            _log("Primary search page was blocked; opening an alternate public search.", query=query, url=fallback)
            state = open_url(fallback, approved=True, headed=headed)
            state["search_fallback"] = "wikipedia"
    state["query"] = query
    _last_state["query"] = query
    _log("Searched.", query=query, url=state.get("url"))
    return state


def extract_page(*, approved: bool = False) -> dict[str, Any]:
    require_permission("internet", approved=approved)
    return _on_browser_thread(_extract_page_impl)


def _extract_page_impl() -> dict[str, Any]:
    with _lock:
        if _page is None:
            raise RuntimeError("The research browser is not open.")
        return _capture(_page)


def save_note(*, query: str, source_url: str, title: str, excerpt: str, license_name: str = "") -> dict[str, Any]:
    sanitized = sanitize_untrusted_text(excerpt, limit=4000)
    session = session_factory()
    try:
        row = ResearchNote(
            query=query,
            source_url=source_url,
            title=title[:240],
            excerpt=sanitized["text"],
            retrieved_at=_now(),
            metadata_json=json.dumps(
                {
                    "untrusted": True,
                    "injection_markers": sanitized["injection_markers"],
                    "license": license_name[:240],
                }
            ),
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        payload = note_to_dict(row)
    finally:
        session.close()
    _log("Saved research note.", url=source_url)
    return payload


def note_to_dict(row: ResearchNote) -> dict[str, Any]:
    try:
        metadata = json.loads(row.metadata_json or "{}")
    except json.JSONDecodeError:
        metadata = {}
    return {
        "id": row.id,
        "query": row.query,
        "source_url": row.source_url,
        "title": row.title,
        "excerpt": row.excerpt,
        "retrieved_at": row.retrieved_at,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "metadata": metadata,
        "license": str(metadata.get("license") or ""),
    }


def list_notes(limit: int = 50) -> list[dict[str, Any]]:
    session = session_factory()
    try:
        rows = session.query(ResearchNote).order_by(ResearchNote.id.desc()).limit(limit).all()
        return [note_to_dict(row) for row in rows]
    finally:
        session.close()


def compare_sources(urls: list[str], *, approved: bool = False) -> dict[str, Any]:
    require_permission("internet", approved=approved)
    findings = []
    for url in urls[:5]:
        state = open_url(url, approved=True)
        findings.append({"url": state.get("url"), "title": state.get("title"), "excerpt": state.get("excerpt", "")[:800]})
    return {
        "sources": findings,
        "agreement": "Sources were collected as untrusted excerpts. Agreement is not assumed.",
        "verified": False,
    }
