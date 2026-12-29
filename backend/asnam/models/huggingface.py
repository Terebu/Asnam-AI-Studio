"""Public Hugging Face model weights, downloaded only after explicit user consent.

No repository cloning, dependency installation, pickle formats, or remote model code.
Metadata is fetched first; selection IDs are server-created and pin an immutable revision.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any, Iterator
from urllib.parse import quote, urljoin, urlsplit

import httpx

from asnam.agent.permissions import require_permission
from asnam.config import get_config
from asnam.image.catalog import scan_image_models
from asnam.security.guardian import audit, defender_scan
from asnam.storage.governor import storage_governor

HF = "https://huggingface.co"
REPO_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
FILE_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,180}")
SHARD_RX = re.compile(r"(.+)-(\d{5})-of-(\d{5})\.gguf", re.IGNORECASE)
SHA_RX = re.compile(r"[a-fA-F0-9]{64}")
REV_RX = re.compile(r"[a-fA-F0-9]{40,64}")
RESERVE_BYTES = 1024**3
MAX_BYTES = 80 * 1024**3
MAX_METADATA_BYTES = 5 * 1024**2
ACTIVE = {"queued", "downloading", "verifying", "cancelling"}
RECOMMENDED = [
    {"repo": "Qwen/Qwen2.5-7B-Instruct-GGUF", "kind": "llm", "suggestion": "Q4_K_M"},
    {"repo": "Qwen/Qwen2.5-3B-Instruct-GGUF", "kind": "llm", "suggestion": "Q4_K_M"},
    {"repo": "stable-diffusion-v1-5/stable-diffusion-v1-5", "kind": "image", "suggestion": "pruned-emaonly"},
]


def repo_id(value: str) -> str:
    value = value.strip()
    if value.startswith(HF + "/"):
        value = value[len(HF) + 1:].rstrip("/")
    if not REPO_RX.fullmatch(value) or ".." in value or any(p.endswith(".") for p in value.split("/")):
        raise ValueError("Enter a Hugging Face model repository: organization/model.")
    return value


def file_name(path: str) -> str:
    parts = path.split("/")
    if len(parts) > 8 or not all(FILE_RX.fullmatch(item) and not item.endswith(".") and
                                  item.split(".")[0].upper() not in
                                  {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                                   *(f"LPT{i}" for i in range(1, 10))}
                                  for item in parts):
        raise ValueError("Unsafe or unsupported filename.")
    return parts[-1]


def safe_url(url: str) -> None:
    p = urlsplit(url)
    host = p.hostname or ""
    if (p.scheme != "https" or p.username or p.password or p.port not in (None, 443) or
            not (host == "huggingface.co" or host.endswith(".huggingface.co") or
                 host == "hf.co" or host.endswith(".hf.co"))):
        raise ValueError("Hugging Face download redirected outside allowed HTTPS hosts.")


@contextmanager
def _stream(client: httpx.Client, url: str) -> Iterator[httpx.Response]:
    """Validate every redirect independently; credentials and cookies are never used."""
    for _ in range(8):
        safe_url(url)
        with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    raise ValueError("Hugging Face returned an incomplete redirect.")
                url = urljoin(url, location)
                continue
            if response.status_code in {401, 403}:
                raise ValueError("This model is gated or private. Only public, ungated repositories are supported.")
            if response.status_code == 404:
                raise ValueError("Model or selected revision not found on Hugging Face.")
            if response.status_code == 429:
                raise ValueError("Hugging Face rate limit exceeded. Try again later.")
            response.raise_for_status()
            yield response
            return
    raise ValueError("Too many redirects from Hugging Face.")


def _client() -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(connect=20, read=45, write=30, pool=10),
        follow_redirects=False, headers={"User-Agent": "ASNAM-AI-Studio/ModelManager"},
    )


def fetch_metadata(repo: str) -> dict[str, Any]:
    with _client() as client:
        with _stream(client, f"{HF}/api/models/{quote(repo, safe='/')}?blobs=true") as response:
            raw = bytearray()
            for chunk in response.iter_bytes(256 * 1024):
                raw.extend(chunk)
                if len(raw) > MAX_METADATA_BYTES:
                    raise ValueError("Model catalog is too large.")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Invalid Hugging Face response.")
    if data.get("private") or data.get("gated"):
        raise ValueError("This repository requires separate Hugging Face authorization; public ungated weights only.")
    return data


def build_catalog(repo: str, data: dict[str, Any]) -> dict[str, Any]:
    revision = str(data.get("sha", ""))
    if not REV_RX.fullmatch(revision):
        raise ValueError("Could not pin the repository to an immutable revision.")
    rows: dict[str, dict[str, Any]] = {}
    for entry in data.get("siblings", []):
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("rfilename") or "")
        if not path.lower().endswith((".gguf", ".safetensors")):
            continue
        try:
            name = file_name(path)
        except ValueError:
            continue
        lfs = entry.get("lfs") or {}
        if not isinstance(lfs, dict):
            continue
        digest = str(lfs.get("sha256") or lfs.get("oid") or "").removeprefix("sha256:")
        size = lfs.get("size", entry.get("size"))
        if not isinstance(size, int) or isinstance(size, bool) or not 1 <= size <= MAX_BYTES or not SHA_RX.fullmatch(digest):
            continue  # only verifiable metadata; no unknown-size downloads
        if entry.get("size") is not None and size != entry["size"]:
            continue
        rows[path] = {"path": path, "filename": name, "size_bytes": size, "sha256": digest.lower()}
    choices: list[dict[str, Any]] = []
    for path, row in rows.items():
        name = row["filename"]
        is_gguf = name.lower().endswith(".gguf")
        if is_gguf and name.lower().startswith("mmproj"):
            continue  # not a standalone language model
        if not is_gguf and ("/" in path or re.search(r"-\d{5}-of-\d{5}\.", name)):
            continue  # single-file checkpoint only, not Diffusers components or shards
        shard = SHARD_RX.fullmatch(name)
        files = [row]
        label = name
        if shard:
            stem, number, count = shard.group(1), int(shard.group(2)), int(shard.group(3))
            if number != 1 or not 2 <= count <= 100:
                continue
            folder = str(PurePosixPath(path).parent)
            prefix = "" if folder == "." else folder + "/"
            siblings = [rows.get(f"{prefix}{stem}-{i:05d}-of-{count:05d}.gguf") for i in range(1, count + 1)]
            if any(item is None for item in siblings):
                continue
            files = [item for item in siblings if item is not None]
            label = f"{stem} ({count} shards)"
        total = sum(item["size_bytes"] for item in files)
        if total > MAX_BYTES:
            continue
        choices.append({
            "id": hashlib.sha256(path.encode()).hexdigest()[:20], "label": label,
            "kind": "llm" if is_gguf else "image", "size_bytes": total,
            "files": files,
        })
    card = data.get("cardData")
    license_name = card.get("license") if isinstance(card, dict) else None
    return {"repo": repo, "revision": revision.lower(), "license": license_name,
            "choices": sorted(choices, key=lambda x: (x["kind"], x["size_bytes"], x["label"]))[:400]}


def validate_format(path: Path, kind: str) -> None:
    size = path.stat().st_size
    with path.open("rb") as handle:
        if kind == "llm":
            head = handle.read(24)
            if len(head) != 24 or head[:4] != b"GGUF" or int.from_bytes(head[4:8], "little") not in {2, 3}:
                raise ValueError("Downloaded file is not a supported GGUF model.")
            return
        raw_len = handle.read(8)
        if len(raw_len) != 8:
            raise ValueError("Truncated Safetensors file.")
        length = struct.unpack("<Q", raw_len)[0]
        if not 2 <= length <= min(32 * 1024**2, size - 8):
            raise ValueError("Invalid Safetensors header.")
        header = json.loads(handle.read(length))
    if not isinstance(header, dict):
        raise ValueError("Invalid Safetensors header.")
    tensor_names = []
    for name, info in header.items():
        if name == "__metadata__":
            continue
        offsets = info.get("data_offsets") if isinstance(info, dict) else None
        if (not isinstance(offsets, list) or len(offsets) != 2 or
                not all(isinstance(n, int) and not isinstance(n, bool) for n in offsets) or
                not 0 <= offsets[0] <= offsets[1] <= size - 8 - length):
            raise ValueError("Invalid tensor offsets in Safetensors checkpoint.")
        tensor_names.append(name)
    if not (any(key.startswith(("model.diffusion_model.", "model_ema.diffusion_model.")) for key in tensor_names)
            and any(key.startswith(("cond_stage_model.", "conditioner.")) for key in tensor_names)):
        raise ValueError("This is not a complete single-file Stable Diffusion checkpoint. Diffusers components, LoRA and VAE-only files are unsupported here.")


def _root(kind: str) -> Path:
    config = get_config()
    return (config.models_dir if kind == "llm" else config.data_dir / "models" / "image").resolve()


def _destination(plan: dict[str, Any], choice: dict[str, Any]) -> tuple[Path, Path, list[str]]:
    root = _root(choice["kind"])
    namespace, name = plan["repo"].split("/")
    repo_component = f"{namespace}--{name}--{plan['revision'][:10]}"
    if choice["kind"] == "llm":
        # Separate model revisions and quantizations; llama.cpp discovers recursive GGUF directories.
        final = root / "huggingface" / repo_component / choice["id"]
        filenames = [row["filename"] for row in choice["files"]]
        probe = final / filenames[0]
    else:
        single = choice["files"][0]["filename"]
        filename = f"hf-{repo_component}-{single}"
        if len(filename) > 230:
            filename = f"hf-{choice['id']}-{plan['revision'][:10]}.safetensors"
        final = root / filename
        filenames = [filename]
        probe = final
    if not final.resolve().is_relative_to(root):
        raise ValueError("Model destination escapes its configured root.")
    storage_governor.load_policy()
    storage_governor.assert_not_system_drive(probe)
    # On a near-full system drive, refuse explicitly even if the global policy has been relaxed.
    if os.name == "nt" and root.drive.upper() == os.environ.get("SystemDrive", "C:").upper():
        raise ValueError("Choose a non-system drive for model downloads.")
    return root, final, filenames


class ModelManager:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.plans: dict[str, dict[str, Any]] = {}
        self.jobs: dict[str, dict[str, Any]] = {}
        self.cancels: dict[str, threading.Event] = {}

    def inspect(self, value: str, *, approved: bool) -> dict[str, Any]:
        if not approved:
            raise PermissionError("Confirm the request to Hugging Face first.")
        repo = repo_id(value)
        require_permission("internet", approved=True)
        plan = build_catalog(repo, fetch_metadata(repo))
        pid = uuid.uuid4().hex
        with self.lock:
            self.plans[pid] = dict(plan, created=time.monotonic())
            self.plans = {key: item for key, item in self.plans.items() if time.monotonic() - item["created"] < 3600}
            while len(self.plans) > 30:
                self.plans.pop(next(iter(self.plans)))
        return dict(plan, plan_id=pid)

    def start(self, pid: str, choice_id: str, *, approved: bool) -> dict[str, Any]:
        if not approved:
            raise PermissionError("Confirm the exact model and download size first.")
        with self.lock:
            if any(job["status"] in ACTIVE for job in self.jobs.values()):
                raise RuntimeError("One model download at a time. Cancel or wait for the active download.")
            plan = self.plans.get(pid)
            if not plan or time.monotonic() - plan["created"] > 3600:
                raise ValueError("Model catalog expired. Refresh the repository first.")
            choice = next((item for item in plan["choices"] if item["id"] == choice_id), None)
            if choice is None:
                raise ValueError("Choose a model file from the inspected catalog.")
            root, final, names = _destination(plan, choice)
            if final.exists():
                raise FileExistsError("This model destination already exists. Existing files are not overwritten.")
            if _free_bytes(root) < choice["size_bytes"] + RESERVE_BYTES:
                raise OSError("Not enough disk space for this model (including a 1 GB safety reserve).")
            require_permission("internet", approved=True)
            require_permission("downloads", approved=True)
            require_permission("model_download", approved=True)
            root.mkdir(parents=True, exist_ok=True)
            jid = uuid.uuid4().hex
            cancel = threading.Event()
            self.cancels[jid] = cancel
            self.jobs[jid] = {
                "id": jid, "repo": plan["repo"], "label": choice["label"], "kind": choice["kind"],
                "status": "queued", "total_bytes": choice["size_bytes"], "downloaded_bytes": 0,
                "destination": str(final), "current_file": "", "error": None, "notes": [],
                "untrusted": True, "safe_to_execute": False,
            }
            while len(self.jobs) > 30:
                old = next(iter(self.jobs))
                self.jobs.pop(old)
                self.cancels.pop(old, None)
            thread = threading.Thread(target=self._download,
                                      args=(jid, plan, choice, root, final, names, cancel), daemon=True)
            thread.start()
            return dict(self.jobs[jid])

    def _update(self, jid: str, **patch: Any) -> None:
        with self.lock:
            self.jobs[jid].update(patch)

    def list(self) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(row) for row in reversed(list(self.jobs.values()))]

    def cancel(self, jid: str) -> dict[str, Any]:
        with self.lock:
            job = self.jobs.get(jid)
            if job is None:
                raise ValueError("Download not found.")
            if job["status"] in ACTIVE:
                self.cancels[jid].set()
                job["status"] = "cancelling"
            return dict(job)

    def _download(self, jid, plan, choice, root, final, names, cancel) -> None:
        # Keep .part staging files invisible to existing model catalogs. Remove only our own files.
        stage = root / f".asnam-stage-{jid}"
        staged: list[Path] = []
        completed = 0
        notes: list[str] = []
        installed = False
        stage_created = False
        try:
            with storage_governor.disk_section():
                stage.mkdir(exist_ok=False)
                stage_created = True
                with _client() as client:
                    for row, name in zip(choice["files"], names, strict=True):
                        if cancel.is_set():
                            raise InterruptedError()
                        if shutil.disk_usage(root).free < choice["size_bytes"] - completed + RESERVE_BYTES:
                            raise OSError("Not enough free space to safely complete model download.")
                        incoming = stage / f"{name}.part"
                        staged.append(incoming)
                        url = f"{HF}/{quote(plan['repo'], safe='/')}/resolve/{plan['revision']}/{quote(row['path'], safe='/')}"
                        digest = hashlib.sha256()
                        received = 0
                        self._update(jid, status="downloading", current_file=row["filename"])
                        with _stream(client, url) as response:
                            if response.headers.get("content-length") is not None and int(response.headers["content-length"]) != row["size_bytes"]:
                                raise ValueError("Server returned a different file size than the approved manifest.")
                            with incoming.open("xb") as handle:
                                for chunk in response.iter_bytes(1024 * 1024):
                                    if cancel.is_set():
                                        raise InterruptedError()
                                    received += len(chunk)
                                    if received > row["size_bytes"]:
                                        raise ValueError("Download exceeded the approved size.")
                                    if received % (64 * 1024**2) < len(chunk) and shutil.disk_usage(root).free < RESERVE_BYTES:
                                        raise OSError("Free disk space dropped below the safety reserve.")
                                    handle.write(chunk)
                                    digest.update(chunk)
                                    self._update(jid, downloaded_bytes=completed + received)
                                handle.flush()
                                os.fsync(handle.fileno())
                        self._update(jid, status="verifying")
                        if received != row["size_bytes"] or digest.hexdigest() != row["sha256"]:
                            raise ValueError("Model size or SHA-256 did not match Hugging Face metadata.")
                        validate_format(incoming, choice["kind"])
                        defender = defender_scan(incoming)
                        if defender.get("threat_suspected"):
                            raise ValueError("Security scan flagged the downloaded model. Installation refused.")
                        if not defender.get("scanned"):
                            notes.append(f"{row['filename']}: antivirus scan unavailable; size, SHA-256 and format checked only.")
                        audit("model_download", "Validated a data-only model weight; executable code is not allowed.",
                              details={"repo": plan["repo"], "revision": plan["revision"], "file": row["filename"],
                                       "sha256": digest.hexdigest(), "bytes": received, "defender": defender,
                                       "untrusted": True, "safe_to_execute": False})
                        completed += received
                if cancel.is_set():
                    raise InterruptedError()
                # Final commit happens after every shard has been validated. Never overwrite local models.
                if final.exists() or not final.resolve().is_relative_to(root):
                    raise FileExistsError("Model destination is no longer available.")
                if choice["kind"] == "llm":
                    for incoming, name in zip(staged, names, strict=True):
                        incoming.rename(stage / name)
                    final.parent.mkdir(parents=True, exist_ok=True)
                    stage.rename(final)
                else:
                    # Same-volume hard link creates destination only if it does not exist.
                    os.link(staged[0], final)
                    staged[0].unlink()
                installed = True
            self._update(jid, status="completed", downloaded_bytes=choice["size_bytes"], notes=notes, current_file="")
        except InterruptedError:
            self._update(jid, status="cancelled", error=None)
        except (httpx.HTTPError, OSError, ValueError, RuntimeError) as exc:
            # Avoid logging credential-like presigned redirect URLs. No raw network traceback in the UI.
            error = str(exc) if not isinstance(exc, httpx.HTTPError) else "Hugging Face connection failed or timed out. Check internet access and retry."
            self._update(jid, status="failed", error=error[:500], notes=notes)
        except Exception:
            self._update(jid, status="failed", error="Model download failed unexpectedly. Check the security audit.")
        finally:
            # Abort paths contain only files this job created; no recursive filesystem operations.
            if stage_created and stage.is_dir() and not stage.is_symlink() and stage.resolve().parent == root:
                for path in stage.iterdir():
                    if path.is_file() and (path.name in names or path.name in {f"{name}.part" for name in names}):
                        try:
                            path.unlink()
                        except OSError:
                            pass
                try:
                    stage.rmdir()
                except OSError:
                    pass


model_manager = ModelManager()


def _free_bytes(path: Path) -> int:
    while not path.exists() and path.parent != path:
        path = path.parent
    return shutil.disk_usage(path).free


def inventory() -> dict[str, Any]:
    config = get_config()
    return {
        "image": scan_image_models(config.data_dir)["checkpoint"],
        "recommended": RECOMMENDED,
        "destinations": {"llm": str(_root("llm")), "image": str(_root("image"))},
        "free_bytes": min(_free_bytes(_root("llm")), _free_bytes(_root("image"))),
        "downloads": model_manager.list(),
    }

