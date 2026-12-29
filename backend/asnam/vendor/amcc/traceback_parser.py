"""Traceback evidence is separate from simulated findings."""
from __future__ import annotations
import re
from pathlib import PurePosixPath

FRAME=re.compile(r'^\s*File\s+["\'](.+?)["\']\s*,\s*line\s+(\d+)(?:\s*,\s*in\s+(.*))?',re.M)
EXCEPTION=re.compile(r"^\s*([A-Za-z_][\w.]*(?:Error|Exception|Interrupt|Exit)):\s*(.*)$",re.M)
IDENT=re.compile(r'\b[A-Za-z_]\w*\b')

def analyze_traceback(text,inv,report,texts):
    frames=[{"path":m[1],"line":int(m[2]),"function":m[3] or ""} for m in FRAME.finditer(text)]
    ex=list(EXCEPTION.finditer(text))
    if not ex:
        report.add("traceback","all","UNVERIFIED","traceback",None,"No recognizable exception line","Paste the complete plain-text Ren'Py traceback.")
        return
    exc=ex[-1][1];message=ex[-1][2]
    mapped=[]
    for f in frames:
        p=f["path"].replace("\\","/")
        possibilities=[n for n in texts if p==n or p.endswith("/"+n)]
        if len(possibilities)!=1:
            basename=PurePosixPath(p).name
            possibilities=[n for n in texts if PurePosixPath(n).name==basename]
        if len(possibilities)==1:mapped.append((f,possibilities[0]))
    file="traceback";line=None;code="";dependencies=[];related=[]
    if mapped:
        frame,logical=mapped[-1];e=inv.get(logical);file=e.source if e else logical;line=frame["line"]
        arr=texts[logical].splitlines()
        if 1<=line<=len(arr):code=arr[line-1].strip()
        names=set(IDENT.findall(code))
        for n,s in texts.items():
            for i,t in enumerate(s.splitlines(),1):
                m=re.match(r"^\s*(?:def\s+)?([A-Za-z_]\w*)\s*(?:=|\()",t)
                if m and m[1] in names and len(dependencies)<30 and not (n==logical and i==line):
                    dependencies.append({"file":n,"line":i,"code":t.strip()[:400]})
        related=[f for f in report.findings if f.file==file and f.line==line and f.check in ("loader-path-invalid","loader-reference","loader-case-mismatch")]
        for f in related:
            for origin in f.evidence.get("origins",[]):
                x={"file":origin["source_file"],"line":origin["line"],"code":origin["operation"],"result":origin["result"]}
                if x not in dependencies:dependencies.append(x)
    platform="ios" if "/Containers/Data/Application/" in text else "android" if "/data/user/" in text or "/storage/emulated/" in text else "all"
    recommendations={
        "FileNotFoundError":"Check the actual virtual filename and case; if a physical/../ path was produced, use loader-relative paths and renpy.loadable.",
        "ImportError":"Review engine version, bundled libraries and platform-specific imports.",
        "ModuleNotFoundError":"Check the target SDK includes the module and Python-version compatibility.",
        "SyntaxError":"Verify the indicated statement against Ren'Py syntax and the selected Python version.",
        "NameError":"Check definition and init priority of the referenced name.",
        "AttributeError":"Verify API availability in the target Ren'Py version.",
        "TypeError":"Check actual argument types and Python 2/3 differences."
    }
    note="Reported exception (not independently executed on a device): "+exc+": "+message
    if related:note+="; model found matching loader failure at this source line."
    report.add("traceback-observed",platform,"ERROR",file,line,note,
        recommendations.get(exc,"Inspect mapped frames, related definitions and target SDK traceback."),"high",
        {"exception":exc,"message":message,"frames":frames[-40:],"matched_source":code,"dependencies":dependencies,
         "related_simulated_findings":[{"check":f.check,"platform":f.platform,"reason":f.reason,"evidence":f.evidence} for f in related[:10]],
         "device_execution":False})
    report.stats["traceback"]={"exception":exc,"mapped_frames":len(mapped),"related":len(related)}
