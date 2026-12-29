from dataclasses import dataclass, field, asdict
from pathlib import Path
from time import monotonic
from typing import Callable
import threading

LEVELS = ("CRITICAL", "ERROR", "WARNING", "INFO", "PASS", "UNVERIFIED")
PLATFORMS = ("windows", "android", "ios")

@dataclass(frozen=True)
class Finding:
    check: str
    platform: str
    severity: str
    file: str
    line: int | None
    reason: str
    recommendation: str
    confidence: str = "medium"
    evidence: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.severity not in LEVELS:
            raise ValueError("Invalid severity")

@dataclass
class Limits:
    max_files: int = 50000
    max_total_bytes: int = 8 * 1024**3
    max_entry_bytes: int = 2 * 1024**3
    max_text_bytes: int = 8 * 1024**2
    max_index_bytes: int = 32 * 1024**2
    max_seconds: float = 240.0
    max_ratio: int = 1500
    max_findings: int = 12000
    max_interpreter_steps: int = 300000

class LimitError(Exception):
    pass

@dataclass
class Settings:
    platform: str = "all"
    renpy: str = "8.4.1"
    kind: str = "auto"  # auto / mod / full
    verify_hashes: bool = True
    base_game: str | None = None
    limits: Limits = field(default_factory=Limits)
    sdk: str | None = None
    temp_dir: str | None = None  # optional local Studio scratch directory
    @property
    def targets(self):
        return PLATFORMS if self.platform == "all" else (self.platform,)

@dataclass
class Report:
    source: str
    settings: Settings
    findings: list[Finding] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    complete: bool = True
    _seen: set = field(default_factory=set, repr=False)
    def add(self, check, platform, severity, file, line, reason, recommendation, confidence="medium", evidence=None):
        k=(check, platform, severity, file, line, reason)
        if k in self._seen: return
        if len(self.findings)>=self.settings.limits.max_findings:
            self.complete=False
            return
        self._seen.add(k)
        self.findings.append(Finding(check,platform,severity,file,line,reason,recommendation,confidence,evidence or {}))
    def counts(self):
        return {level:sum(f.severity==level for f in self.findings) for level in LEVELS}
    def to_dict(self):
        return {"schema_version":1,"tool":"ASNAM Mobile Compatibility Checker","version":"0.1.0",
                "source":self.source,"settings":asdict(self.settings),"complete":self.complete,
                "counts":self.counts(),"stats":self.stats,"findings":[asdict(f) for f in self.findings],
                "log":self.log,"limitation":"Static analysis and modeled filesystem only. No physical iOS/Android execution or compatibility certification."}

class Budget:
    def __init__(self, limits: Limits, cancel: threading.Event | None=None):
        self.limits=limits
        self.start=monotonic()
        self.cancel=cancel or threading.Event()
        self.files=0
        self.bytes=0
    def check(self):
        if self.cancel.is_set(): raise LimitError("Cancelled")
        if monotonic()-self.start > self.limits.max_seconds: raise LimitError("Time limit exceeded")
    def add(self, size):
        self.check()
        self.files+=1;self.bytes+=size
        if self.files>self.limits.max_files or self.bytes>self.limits.max_total_bytes:
            raise LimitError("File count or aggregate byte limit exceeded")
