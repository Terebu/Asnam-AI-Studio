"""Prepare an optional Windows Sandbox SDK lint job; never run game code on host."""
from __future__ import annotations
import os, shutil, subprocess, sys, tempfile, xml.etree.ElementTree as ET
from pathlib import Path
from .inventory import is_reparse

def sdk_info(sdk):
    sdk=Path(sdk).resolve()
    if not (sdk/"renpy.py").is_file() or not (sdk/"renpy").is_dir():
        raise ValueError("Select an installed Ren'Py SDK directory (renpy.py and renpy/ required)")
    candidates=[*sdk.glob("lib/py3-windows-*/python.exe"),*sdk.glob("lib/windows-*/python.exe"),*sdk.glob("lib/py2-windows-*/python.exe")]
    if not candidates:raise ValueError("No compatible Windows SDK Python executable found")
    return sdk,sorted(candidates)[0].relative_to(sdk)

def sandbox_executable():
    if sys.platform!="win32":return None
    p=Path(os.environ.get("SystemRoot",r"C:\Windows"))/"System32"/"WindowsSandbox.exe"
    return p if p.is_file() else None

def lint_status(sdk=None):
    if not sdk:return {"available":False,"reason":"No SDK selected; static scan only."}
    try:s,p=sdk_info(sdk)
    except ValueError as exc:return {"available":False,"reason":str(exc)}
    sandbox=sandbox_executable()
    return {"available":bool(sandbox),"sdk":str(s),"python":str(p),"sandbox":str(sandbox) if sandbox else None,
            "reason":"Windows Sandbox launcher detected; installation/boot not yet verified." if sandbox else "Windows Sandbox unavailable. Never run untrusted init on host."}

def prepare_lint(source,sdk,outdir,launch=False,max_bytes=8*1024**3):
    source=Path(source).resolve();sdk,python=sdk_info(sdk);outdir=Path(outdir).resolve()
    if not (source/"game").is_dir():raise ValueError("Provide complete game project folder with game/; a mod ZIP alone is not lintable.")
    if outdir.is_relative_to(source) or source.is_relative_to(outdir) or outdir.is_relative_to(sdk) or sdk.is_relative_to(outdir):
        raise ValueError("Lint output must be separate from input and SDK")
    # Refuse reparse points (including junctions) and over-budget mapped project.
    total=0;count=0
    for root,dirs,files in os.walk(source/"game",followlinks=False):
        for name in dirs+files:
            p=Path(root)/name;st=p.lstat()
            if p.is_symlink() or is_reparse(st):raise ValueError("Lint source includes a symlink/junction: "+str(p))
            if p.is_file():total+=st.st_size;count+=1
            if count>50000 or total>max_bytes:raise ValueError("Lint source exceeds copy budget")
    outdir.mkdir(parents=True,exist_ok=True)
    job=Path(tempfile.mkdtemp(prefix="amcc_lint_",dir=outdir))
    script=job/"run_lint.ps1"
    exe="C:\\AMCC_SDK\\"+str(python).replace("/","\\")
    # Values inside sandbox are fixed; only trusted SDK relative interpreter path used.
    if any(c in exe for c in "'\r\n"):raise ValueError("Unsafe SDK interpreter path")
    script.write_text(
        "$ErrorActionPreference='Stop'\n"
        "New-Item -ItemType Directory -Force C:\\AMCC_Work\\game | Out-Null\n"
        "robocopy C:\\AMCC_Input\\game C:\\AMCC_Work\\game /E /XJ /XD cache saves .git /R:0 /W:0 | Out-Host\n"
        "if ($LASTEXITCODE -ge 8) { throw 'Copy failed' }\n"
        f"$p=Start-Process -FilePath '{exe}' -ArgumentList @('C:\\AMCC_SDK\\renpy.py','C:\\AMCC_Work','lint','C:\\AMCC_Output\\lint.txt') -WorkingDirectory C:\\AMCC_Work -PassThru -WindowStyle Hidden\n"
        "if (-not $p.WaitForExit(300000)) { Stop-Process -Id $p.Id -Force; 'TIMEOUT' | Set-Content C:\\AMCC_Output\\status.txt; exit 124 }\n"
        "$p.ExitCode | Set-Content C:\\AMCC_Output\\status.txt\n",
        encoding="utf-8-sig")
    config=ET.Element("Configuration")
    for tag,value in {"Networking":"Disable","ClipboardRedirection":"Disable","PrinterRedirection":"Disable","AudioInput":"Disable","VideoInput":"Disable","vGPU":"Disable","MemoryInMB":"4096"}.items():
        ET.SubElement(config,tag).text=value
    maps=ET.SubElement(config,"MappedFolders")
    for host,sandbox,readonly in ((source,r"C:\AMCC_Input",True),(sdk,r"C:\AMCC_SDK",True),(job,r"C:\AMCC_Output",False)):
        m=ET.SubElement(maps,"MappedFolder");ET.SubElement(m,"HostFolder").text=str(host)
        ET.SubElement(m,"SandboxFolder").text=sandbox;ET.SubElement(m,"ReadOnly").text=str(readonly).lower()
    logon=ET.SubElement(config,"LogonCommand")
    ET.SubElement(logon,"Command").text=r"powershell.exe -NoProfile -File C:\AMCC_Output\run_lint.ps1"
    wsb=job/"AMCC_lint.wsb";ET.ElementTree(config).write(wsb,encoding="utf-8",xml_declaration=True)
    if launch:
        sb=sandbox_executable()
        if not sb:raise RuntimeError("Sandbox unavailable. Job prepared but not launched: "+str(wsb))
        # Open Microsoft sandbox only, not project executable.
        subprocess.Popen([str(sb),str(wsb)],cwd=str(job))
    return wsb
