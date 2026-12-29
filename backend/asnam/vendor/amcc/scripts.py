"""Conservative Ren'Py source reader. Python AST is parsed, never executed."""
from __future__ import annotations
import ast,re,textwrap,zipfile,collections
from dataclasses import dataclass
from pathlib import PurePosixPath
from .resources import LITERAL_REF,check_ref
from .model import LimitError

@dataclass
class Block:
    file:str
    logical:str
    line:int
    priority:int
    tree:ast.Module
    kind:str

# Python suites in Ren'Py surface syntax, including named stores and early.
PY_HEADER=re.compile(r"^(\s*)(?:(init)(?:\s+([+-]?\d+))?\s+)?python(?:\s+(?:early|hide|in\s+\w+))*\s*:\s*(?:#.*)?$")
INIT_OFFSET=re.compile(r"^\s*init\s+offset\s*=\s*([+-]?\d+)\b")
PY2=re.compile(r"(?m)^\s*(?:from\s+__builtin__\s+import|import\s+__builtin__\b|except\s+[\w.]+\s*,\s*\w+\s*:)|(?<!\w)[uU][rR][\"']|\bxrange\s*\(|\braw_input\s*\(|\.(?:iteritems|iterkeys|itervalues)\s*\(")
PY3=re.compile(r"(?<![\w])(?:f|F|fr|rf|FR|RF)[\"']|(?m:^\s*async\s+(?:def|for|with)\b)|(?m:^\s*match\s+.+:\s*$)")
PATH_APIS=re.compile(r"\b(?:os|[\w]+_os)\.path\.(?:join|abspath|relpath|normpath|dirname|isabs|exists)\s*\(|\bconfig\.(?:gamedir|basedir|savedir)\b|\brenpy\.(?:file|open_file|loadable|loader\.listdirfiles)\s*\(")
PATH_ABSOLUTE=re.compile(r'''["'](?:[A-Za-z]:[\\/]|/(?:private|var|storage|data|home|Users)/)[^"']*["']''')
LABEL=re.compile(r"^\s*label\s+([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?):")
JUMP=re.compile(r"^\s*(?:jump|call)\s+([A-Za-z_]\w*)\s*(?:#.*)?$")
IMAGE=re.compile(r"^\s*image\s+([^=:]+?)\s*=")
DECL=re.compile(r"^\s*(define|default)\s+([A-Za-z_]\w*)\s*=\s*(.+)$")
DANGER=re.compile(r"\b(?:subprocess\.|os\.system\s*\(|os\.startfile\s*\(|ctypes\.|winreg\b|os\.chdir\s*\(|os\.getcwd\s*\()")
def stripped_code(line):
    # Mask comments without affecting strings. Avoid treating prose as Python.
    if line.lstrip().startswith("#"):return ""
    return line
def parse_fragment(code,file,logical,line,priority,kind,report):
    try:
        tree=ast.parse(code,filename=file)
        ast.increment_lineno(tree,line-1)
        return Block(file,logical,line,priority,tree,kind)
    except (SyntaxError,ValueError,RecursionError) as exc:
        # Only syntax of mapped Python suites; Ren'Py surface grammar requires SDK.
        if report.settings.renpy.startswith("8"):
            report.add("python-syntax","all","ERROR",file,line+(getattr(exc,"lineno",1) or 1)-1,
                       "Python 3 parse failed: "+str(getattr(exc,"msg",exc)),
                       "Check Python syntax for the target Ren'Py SDK.","high")
        else:report.add("python-syntax","all","UNVERIFIED",file,line+(getattr(exc,"lineno",1) or 1)-1,
                       "Host Python 3 could not parse block; Python 2 target may differ","Run target 7.x lint in isolation.","low")
        return None

def collect_expression(lines,j,head):
    """Continue bracketed Python expression across Ren'Py source lines."""
    code=head;end=j+1
    while end<len(lines) and end-j<=500:
        try:ast.parse(code);break
        except SyntaxError as exc:
            if not any(x in exc.msg for x in ("never closed","unexpected EOF","unterminated","incomplete input")):break
            candidate=lines[end]
            if candidate.strip() and not candidate[0].isspace() and not candidate.lstrip().startswith(("#",")","]","}")):break
            code+="\n"+candidate;end+=1
    return code,end

def read_scripts(inv,report,budget,progress,base=None):
    blocks=[];texts={};labels={};jumps=[];images={};refs=0;apis=collections.Counter();text_bytes=0;ast_nodes=0
    scripts=[e for e in inv.entries if PurePosixPath(e.logical).suffix.lower()==".rpy"]
    if not scripts:
        report.add("source-unavailable","all","UNVERIFIED",str(inv.source),None,"No readable RPY source is present; RPYC is inspected only as opaque bytes.",
                   "Provide RPY source or run target SDK lint on a trusted isolated copy.","high")

    def append(block):
        nonlocal ast_nodes
        if block:
            ast_nodes+=sum(1 for _ in ast.walk(block.tree))
            if ast_nodes>500000:raise LimitError("Combined AST node budget reached")
            blocks.append(block)
    for ix,e in enumerate(scripts):
        budget.check();progress("Scripts",ix,len(scripts))
        try:s=e.read(budget.limits.max_text_bytes).decode("utf-8-sig")
        except (UnicodeError,OSError,zipfile.BadZipFile) as exc:
            report.add("script-read","all","ERROR",e.source,None,str(exc),"Use a readable UTF-8 RPY.");continue
        except LimitError as exc:
            report.complete=False;report.add("script-limit","all","UNVERIFIED",e.source,None,str(exc),"Split large script or raise text budget.");continue
        text_bytes+=e.size
        if text_bytes>64*1024**2:raise LimitError("Combined RPY text budget (64 MiB) reached")
        texts[e.logical]=s;lines=s.splitlines();j=0;offset=0
        # Asset literal scan on statements, not standalone quoted dialogue.
        for n,line in enumerate(lines,1):
            t=stripped_code(line)
            if not t:continue
            if PY2.search(t) and report.settings.renpy.startswith("8"):
                report.add("python2-api","all","ERROR",e.source,n,"Python 2 syntax/API found in Python 3 target","Use compatible imports, str, range and exception syntax.","high")
            if PY3.search(t) and report.settings.renpy.startswith("7"):
                report.add("python3-api","all","ERROR",e.source,n,"Potential Python 3-only syntax in Ren'Py 7.x","Use Python 2.7-compatible syntax or target Ren'Py 8.","medium")
            if PATH_ABSOLUTE.search(t):
                for platform in report.settings.targets:
                    report.add("absolute-path",platform,"WARNING",e.source,n,"Hard-coded absolute filesystem path","Use loader-relative virtual assets or documented save paths.","high")
            if DANGER.search(t):
                for platform in report.settings.targets:
                    if platform!="windows":report.add("platform-api",platform,"WARNING",e.source,n,"Desktop/process/native API or CWD-dependent path","Check mobile availability; guard by platform and avoid CWD assumptions.","medium")
            for m in PATH_APIS.finditer(t):apis[m.group(0).strip()]+=1
            if re.search(r"\brenpy\.loader\.listdirfiles\s*\(",t):
                report.add("internal-loader-api","all","WARNING",e.source,n,"Internal loader API used (directory + filename tuples)","Prefer documented renpy.list_files/loadable/file APIs; if tuples are used, retain the logical filename.","medium")
            m=LABEL.match(t)
            if m:
                name=m[1]
                if name in labels and not name.startswith("."):report.add("duplicate-label","all","ERROR",e.source,n,f"Duplicate label {name}; first: {labels[name]}","Use unique labels.","high")
                labels[name]=(e.source,n)
            m=JUMP.match(t)
            if m:jumps.append((e.source,n,m[1]))
            m=IMAGE.match(t)
            if m:
                name=m[1].strip()
                if name in images:report.add("duplicate-image","all","WARNING",e.source,n,f"Image {name} already defined at {images[name]}","Check intended override and init order.","medium")
                images[name]=(e.source,n)
            code_like=bool(re.search(r"(?:\bimage\s+|\bdefine\s+|\bdefault\s+|\bplay\s+(?:music|sound|ambience)|\bqueue\s+|\brenpy\.|\bfile\s*\(|\bloadable\s*\(|\bpath\s*\(|\bpath\s*=|=|\bim\.)",t))
            if code_like and not t.lstrip().startswith(("\"", "'")):
                matches=list(LITERAL_REF.finditer(t))
                # Ren'Py Frame/Image may take fallback asset lists.
                if re.search(r"\b(?:Frame|Image)\s*\(\s*\[",t) and any(inv.get(m["path"]) or (base and base.get(m["path"])) for m in matches):
                    matches=[m for m in matches if inv.get(m["path"]) or (base and base.get(m["path"]))]
                for m in matches:
                    ref=m["path"]
                    if "://" in ref or re.search(r"[%{}\[\]<>]",ref):continue
                    local=bool(re.search(r"\+\s*$",t[:m.start()]) or re.search(r"\b[\w]*(?:resolve_asset|asset_path|res_path|_path)\s*\(\s*$",t[:m.start()]))
                    # Concatenated basename may not be a complete logical path; simulator resolves it.
                    if local and inv.mode=="full":continue
                    check_ref(inv,report,ref,e.source,n,local=local,base=base)
                    refs+=1
        while j<len(lines):
            line=lines[j];n=j+1
            if m:=INIT_OFFSET.match(line):offset=int(m[1]);j+=1;continue
            m=PY_HEADER.match(line)
            if m:
                indent=len(m[1].expandtabs(8));i=j+1
                while i<len(lines):
                    l=lines[i]
                    if l.strip() and not l.lstrip().startswith("#") and len(l)-len(l.lstrip())<=indent:break
                    i+=1
                # Runtime suites are parsed but not simulated as init.
                kind="init" if m[2] or "python early" in line else "runtime"
                priority=int(m[3] or 0)+offset if m[2] else (-100000 if "python early" in line else 0)
                body=textwrap.dedent("\n".join("" if l.lstrip().startswith("#") and len(l)-len(l.lstrip())<=indent else l for l in lines[j+1:i]))
                if not body.strip():report.add("rpy-empty-suite","all","ERROR",e.source,n,"Python block has no body","Add a valid indented suite.")
                else:
                    block=parse_fragment(body,e.source,e.logical,n+1,priority,kind,report)
                    append(block)
                j=i;continue
            d=DECL.match(line)
            if d:
                code,end=collect_expression(lines,j,d[2]+" = "+d[3])
                block=parse_fragment(code,e.source,e.logical,n,offset,"init",report)
                append(block)
                j=end;continue
            elif m:=IMAGE.match(line):
                expr=line.split("=",1)[1].strip()
                if expr and not expr.endswith(":"):
                    code,end=collect_expression(lines,j,expr)
                    block=parse_fragment(code,e.source,e.logical,n,offset,"image",report)
                    append(block)
                    j=end;continue
            elif line.lstrip().startswith("$ "):
                block=parse_fragment(line.lstrip()[2:],e.source,e.logical,n,offset,"runtime",report)
                append(block)
            j+=1
    # Bound retained AST count before simulation.
        # Count per source, not only after the entire project.
        ast_nodes=sum(sum(1 for _ in ast.walk(b.tree)) for b in blocks) if ix==len(scripts)-1 else ast_nodes
    if ast_nodes>500000:raise LimitError("Combined AST node budget reached")
    for file,n,name in jumps:
        if name not in labels:
            report.add("label-reference","all","UNVERIFIED" if inv.mode=="mod" or inv.has_unreadable_archives else "WARNING",file,n,
                       f"Static jump/call target {name!r} not in parsed labels","Verify base game, compiled scripts, dynamic declarations or typo.","low")
    report.stats.update(rpy_files=len(scripts),python_blocks=len(blocks),static_references=refs,static_labels=len(labels),static_images=len(images),path_api_occurrences=sum(apis.values()),ast_nodes=ast_nodes,rpy_text_bytes=text_bytes)
    report.add("renpy-grammar","all","UNVERIFIED",str(inv.source),None,"RPY surface syntax checked heuristically; Python suites parsed using host AST.","Only target SDK lint can fully parse Ren'Py grammar and run init safely in isolation.","high")
    progress("Scripts",len(scripts),len(scripts))
    return sorted(blocks,key=lambda b:(b.priority,b.logical,b.line)),texts
