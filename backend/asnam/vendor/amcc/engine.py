from __future__ import annotations
from pathlib import Path
import contextlib, time, zipfile, traceback
from .model import Report, Settings, Budget, LimitError
from .inventory import Inventory, is_reparse
from .resources import scan_resources
from .scripts import read_scripts
from .platforms import scenarios,Loader
from .symbolic import Interpreter

class CompositeBase:
    def __init__(self, inventories):
        self.by_name={}
        self.inventories=inventories
        for inv in inventories:
            self.by_name.update(inv.by_name)
    def get(self,name):return self.by_name.get(name)
    def case_matches(self,name):return sorted({n for inv in self.inventories for n in inv.case_matches(name)})

def scan(source,settings=None,progress=None,cancel=None,traceback_text=None):
    """Public API for ASNAM AI Studio: accepts local paths, returns Report."""
    settings=settings or Settings()
    if settings.platform not in ("all","windows","android","ios") or settings.kind not in ("auto","mod","full"):
        raise ValueError("Invalid platform/project kind")
    report=Report(str(source),settings);budget=Budget(settings.limits,cancel)
    def notify(stage,i=0,total=1):
        if i==0 or i==total:report.log.append(f"{stage} {i}/{total}")
        if progress:progress(stage,i,total)
    start=time.monotonic()
    try:
        with contextlib.ExitStack() as stack:
            notify("Inventory")
            inv=stack.enter_context(Inventory(Path(source),report,budget,settings.kind))
            base_inventories=[]
            if settings.base_game:
                ext=stack.enter_context(Inventory(Path(settings.base_game),report,budget,"full"))
                base_inventories.append(ext);report.stats["base_game_entries"]=len(ext.entries)
            if settings.sdk:
                from .lint import sdk_info
                try:
                    sdk,_=sdk_info(settings.sdk);common=sdk/"renpy"/"common"
                    if common.is_dir():
                        if common.is_symlink() or is_reparse(common.lstat()) or not common.resolve().is_relative_to(sdk.resolve()):
                            raise ValueError("SDK common path escapes its approved root or is a link.")
                        ext=stack.enter_context(Inventory(common,report,budget,"full"))
                        base_inventories.append(ext);report.stats["sdk_common_entries"]=len(ext.entries)
                except (ValueError,OSError) as exc:report.add("sdk-common","all","UNVERIFIED",settings.sdk,None,str(exc),"Select a valid installed SDK.")
            base=CompositeBase(base_inventories) if base_inventories else None
            report.stats.update(inventory_entries=len(inv.entries),inventory_bytes=sum(e.size for e in inv.entries),project_kind=inv.mode,mod_name=inv.mod_name)
            notify("Inventory",1,1)
            scan_resources(inv,report,budget,notify,base)
            blocks,texts=read_scripts(inv,report,budget,notify,base)
            sc=scenarios(inv,settings.targets);sim=[]
            for i,s in enumerate(sc):
                budget.check();notify("Model "+s.name,i,len(sc))
                m=Interpreter(Loader(inv,s,base),report,budget)
                try:sim.append(m.run(blocks))
                except LimitError as exc:
                    report.complete=False;report.add("simulation-limit",s.platform,"UNVERIFIED",str(source),None,str(exc),"Use a smaller mod or adjust the symbolic/time budget.")
            report.stats["scenarios"]=sim
            for s in sim:
                report.add("platform-model",s["platform"],"PASS" if s["failed"]==0 and s["resolved"] else "INFO",str(source),None,
                    f"{s['scenario']}: {s['resolved']} modeled successful loads, {s['failed']} unresolved/invalid loads, {s['unknown']} unknown expressions.",
                    "This is a synthetic loader test, not device execution.","high")
            if traceback_text:
                from .traceback_parser import analyze_traceback
                analyze_traceback(traceback_text,inv,report,texts)
            notify("Complete",1,1)
    except (OSError,ValueError,LimitError,zipfile.BadZipFile,RuntimeError) as exc:
        report.complete=False
        report.add("scan-incomplete","all","UNVERIFIED" if isinstance(exc,LimitError) else "ERROR",str(source),None,str(exc),"Review input, budgets and available disk, then rerun.","high")
    for p in settings.targets:
        report.add("device-verification",p,"UNVERIFIED",str(source),None,"No actual device launch or full renderer/codec/SDK compatibility was tested by static scan.","Test a real device or isolated target runtime before release.","high")
    if not any(f.severity in ("CRITICAL","ERROR") for f in report.findings) and report.complete:
        report.add("static-completion","all","PASS",str(source),None,"No confirmed errors detected by implemented static checks.","Not a compatibility certificate; review warnings and UNVERIFIED items.")
    report.stats["elapsed_seconds"]=round(time.monotonic()-start,3)
    report.log.append(f"Finished in {report.stats['elapsed_seconds']} s; complete={report.complete}")
    return report
