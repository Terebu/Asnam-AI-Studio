"""Modular local speech. CPU synthesis is preferred. Large models are not downloaded automatically."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any

from asnam.config import get_config

ENGINE_ORDER = ("piper", "silero", "kokoro", "voicevox", "windows_sapi")


class VoiceEngine:
    def status(self) -> dict[str, Any]:
        engines = [self._engine_status(name) for name in ENGINE_ORDER]
        return {
            "engines": engines,
            "preferred": next((item["id"] for item in engines if item["available"]), None),
            "stt": self._stt_status(),
            "cache_dir": str(get_config().voice_cache_dir),
            "gpu_preferred": False,
            "note": "Speech stays local. Large voice models are not downloaded without approval.",
        }

    def _engine_status(self, name: str) -> dict[str, Any]:
        config = get_config()
        if name == "piper":
            exe = _first_existing(
                [
                    config.engines_dir / "piper" / "piper.exe",
                    config.engines_dir / "piper-venv" / "Scripts" / "piper.exe",
                    Path(shutil.which("piper") or ""),
                ]
            )
            models = list((config.voice_dir / "piper").glob("*.onnx")) if (config.voice_dir / "piper").exists() else []
            return {
                "id": name,
                "available": bool(exe and models),
                "path": str(exe) if exe else "",
                "models": [str(item) for item in models],
                "license": "Current Piper runtime is GPL-3.0. Voice files keep their own model-card licenses.",
            }
        if name == "silero":
            models = list((config.voice_dir / "silero").glob("*")) if (config.voice_dir / "silero").exists() else []
            runtime = (config.engines_dir / "silero").exists()
            return {"id": name, "available": bool(models and runtime), "models": [str(item) for item in models], "license": "BSD-style Silero license; verify before redistribution"}
        if name == "kokoro":
            models = list((config.voice_dir / "kokoro").glob("*")) if (config.voice_dir / "kokoro").exists() else []
            runtime = (config.engines_dir / "kokoro").exists()
            return {"id": name, "available": bool(models and runtime), "models": [str(item) for item in models], "license": "Apache-2.0 for Kokoro weights when obtained from the official source"}
        if name == "voicevox":
            exe = config.engines_dir / "voicevox" / "VOICEVOX.exe"
            return {"id": name, "available": exe.is_file(), "path": str(exe), "license": "VOICEVOX terms; optional and not bundled"}
        return {
            "id": "windows_sapi",
            "available": os.name == "nt",
            "license": "Windows system component",
            "note": "Built-in CPU fallback when dedicated TTS engines are not installed.",
        }

    def _stt_status(self) -> dict[str, Any]:
        config = get_config()
        exe = _first_existing(
            [
                config.engines_dir / "whisper.cpp" / "whisper-cli.exe",
                config.engines_dir / "whisper.cpp" / "main.exe",
            ]
        )
        models = list((config.models_dir / "whisper").glob("*.bin")) if (config.models_dir / "whisper").exists() else []
        return {
            "id": "whisper.cpp",
            "available": bool(exe and models),
            "path": str(exe) if exe else "",
            "models": [str(item) for item in models],
            "license": "MIT",
        }

    def synthesize(
        self,
        text: str,
        *,
        language: str = "auto",
        voice: str = "",
        rate: int = 0,
        fmt: str = "wav",
    ) -> dict[str, Any]:
        cleaned = text.strip()
        if not cleaned:
            raise ValueError("Text is required for speech synthesis.")
        profiles = self.profiles()
        if language == "auto" and not bool(profiles.get("native_language_mode", True)):
            language = str(profiles.get("default_language") or "en")
        detected = language if language != "auto" else _detect_language(cleaned)
        if (not voice or voice == "default") and bool(profiles.get("character_voice_mode")):
            characters = profiles.get("characters") or {}
            if isinstance(characters, dict) and characters:
                voice = str(next(iter(characters.values())) or "")
        if not voice or voice == "default":
            voice = self._voice_for_language(detected)
        cache_key = hashlib.sha256(f"{cleaned}|{detected}|{voice}|{rate}|{fmt}".encode("utf-8")).hexdigest()
        cache_path = get_config().voice_cache_dir / f"{cache_key}.{fmt}"
        if cache_path.is_file():
            return {"path": str(cache_path), "cached": True, "language": detected, "engine": "cache"}
        status = self.status()
        engine_id = status["preferred"]
        if engine_id == "piper":
            self._piper(cleaned, cache_path.with_suffix(".wav"), voice)
        elif engine_id == "silero":
            self._silero(cleaned, cache_path.with_suffix(".wav"), detected, voice)
        elif engine_id == "kokoro":
            self._kokoro(cleaned, cache_path.with_suffix(".wav"), detected, voice)
        elif engine_id == "voicevox":
            self._voicevox(cleaned, cache_path.with_suffix(".wav"), voice)
        elif engine_id == "windows_sapi":
            self._sapi(cleaned, cache_path.with_suffix(".wav"), rate)
        else:
            raise RuntimeError("No local speech engine is ready. Install Piper or another approved engine first.")
        wav_path = cache_path.with_suffix(".wav")
        info = wav_info(wav_path)
        if int(info.get("frames") or 0) <= 0:
            wav_path.unlink(missing_ok=True)
            raise RuntimeError("Speech synthesis produced an empty audio file.")
        if fmt == "ogg":
            ogg_path = cache_path.with_suffix(".ogg")
            _wav_to_ogg(wav_path, ogg_path)
            final = ogg_path
        else:
            final = wav_path
        return {"path": str(final), "cached": False, "language": detected, "engine": engine_id, "voice": voice or "default"}

    def _piper(self, text: str, dest: Path, voice: str) -> None:
        info = self._engine_status("piper")
        model = voice or (info["models"][0] if info["models"] else "")
        if not info["path"] or not model:
            raise RuntimeError("Piper is not installed.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [info["path"], "--model", model, "--output_file", str(dest)],
            input=text,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=60,
        )

    def _voice_for_language(self, language: str) -> str:
        profiles = self.profiles()
        voices = profiles.get("voices") or {}
        configured = str(voices.get(language) or "")
        if configured and configured != "default" and Path(configured).is_file():
            return configured
        folder = get_config().voice_dir / "piper"
        if folder.is_dir():
            matches = sorted(folder.glob(f"{language}_*-*.onnx")) + sorted(folder.glob(f"{language}-*.onnx"))
            if language == "en":
                matches = sorted(folder.glob("en_*-*.onnx")) + matches
            if language == "ru":
                matches = sorted(folder.glob("ru_*-*.onnx")) + matches
            if matches:
                return str(matches[0])
        return configured if configured != "default" else ""

    def _silero(self, text: str, dest: Path, language: str, voice: str) -> None:
        raise RuntimeError("Silero is not installed. CPU speech stays on Piper or Windows until an approved Silero runtime is present.")

    def _kokoro(self, text: str, dest: Path, language: str, voice: str) -> None:
        raise RuntimeError("Kokoro is not installed. CPU speech stays on Piper or Windows until an approved Kokoro runtime is present.")

    def _voicevox(self, text: str, dest: Path, voice: str) -> None:
        info = self._engine_status("voicevox")
        if not info.get("available"):
            raise RuntimeError("VOICEVOX is not installed.")
        import httpx

        speaker = int(voice or 1)
        query = httpx.post("http://127.0.0.1:50021/audio_query", params={"text": text, "speaker": speaker}, timeout=30.0)
        query.raise_for_status()
        audio = httpx.post("http://127.0.0.1:50021/synthesis", params={"speaker": speaker}, json=query.json(), timeout=60.0)
        audio.raise_for_status()
        dest.write_bytes(audio.content)

    def _sapi(self, text: str, dest: Path, rate: int) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        safe = text.replace("'", "''")
        dest_ps = str(dest).replace("'", "''")
        command = (
            "Add-Type -AssemblyName System.Speech; "
            "$speak = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$speak.Rate = {int(rate)}; "
            f"$speak.SetOutputToWaveFile('{dest_ps}'); "
            f"$speak.Speak('{safe}'); "
            "$speak.Dispose();"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", command], check=True, timeout=60, capture_output=True)

    def narrate(self, text: str, *, language: str = "auto", voice: str = "", rate: int = 0) -> dict[str, Any]:
        chunks = [part.strip() for part in text.replace("\r", "").split("\n") if part.strip()]
        if not chunks:
            raise ValueError("Document text is required for narration.")
        parts = [self.synthesize(chunk, language=language, voice=voice, rate=rate, fmt="wav") for chunk in chunks[:40]]
        dest = get_config().voice_cache_dir / f"narration-{hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]}.wav"
        _concat_wavs([Path(item["path"]) for item in parts], dest)
        return {"path": str(dest), "parts": len(parts), "language": parts[0]["language"], "engine": parts[0]["engine"]}

    def save_profiles(self, payload: dict[str, Any]) -> dict[str, Any]:
        path = get_config().voice_dir / "profiles.json"
        current = self.profiles()
        current.update(payload)
        path.write_text(json.dumps(current, indent=2), encoding="utf-8")
        return current

    def profiles(self) -> dict[str, Any]:
        path = get_config().voice_dir / "profiles.json"
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass
        payload = {
            "default_language": "auto",
            "native_language_mode": True,
            "character_voice_mode": False,
            "voices": {"en": "default", "ru": "default", "ja": "default"},
            "characters": {},
        }
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return payload


def _first_existing(paths: list[Path]) -> Path | None:
    for path in paths:
        if path and path.is_file():
            return path
    return None


def _detect_language(text: str) -> str:
    if any("а" <= char.lower() <= "я" or char.lower() == "ё" for char in text):
        return "ru"
    if any("\u3040" <= char <= "\u30ff" or "\u4e00" <= char <= "\u9faf" for char in text):
        return "ja"
    return "en"


def _wav_to_ogg(source: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        import soundfile as sf

        data, rate = sf.read(str(source), always_2d=False)
        sf.write(str(dest), data, rate, format="OGG", subtype="VORBIS")
        if dest.is_file() and dest.read_bytes()[:4] == b"OggS":
            return
        dest.unlink(missing_ok=True)
    except Exception:
        dest.unlink(missing_ok=True)
    ffmpeg = get_config().playwright_dir / "ffmpeg-1011" / "ffmpeg-win64.exe"
    if not ffmpeg.is_file():
        raise RuntimeError("OGG export needs a general-purpose audio encoder. WAV export is still available.")
    try:
        completed = subprocess.run(
            [str(ffmpeg), "-hide_banner", "-y", "-i", str(source), "-c:a", "libvorbis", str(dest)],
            check=False,
            timeout=30,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("OGG export timed out. WAV export is still available.") from exc
    header = dest.read_bytes()[:4] if dest.is_file() else b""
    if completed.returncode != 0 or header != b"OggS":
        dest.unlink(missing_ok=True)
        raise RuntimeError(
            "OGG export is unavailable. The installed ffmpeg only supports browser screenshots, not speech audio. "
            "WAV export still works. A general-purpose encoder will not be downloaded without approval."
        )


def _concat_wavs(paths: list[Path], dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    frames: list[bytes] = []
    params = None
    for path in paths:
        with wave.open(str(path), "rb") as handle:
            current = handle.getparams()
            if params is None:
                params = current
            frames.append(handle.readframes(handle.getnframes()))
    if params is None:
        raise RuntimeError("No narration audio was produced.")
    with wave.open(str(dest), "wb") as handle:
        handle.setparams(params)
        for chunk in frames:
            handle.writeframes(chunk)


def wav_info(path: Path) -> dict[str, Any]:
    with wave.open(str(path), "rb") as handle:
        return {"channels": handle.getnchannels(), "rate": handle.getframerate(), "frames": handle.getnframes()}


voice_engine = VoiceEngine()
