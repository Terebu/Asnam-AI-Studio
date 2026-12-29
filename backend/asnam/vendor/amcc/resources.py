"""Resource integrity checks and conservative cross-file reference analysis."""
from __future__ import annotations
import hashlib,json,re,struct,unicodedata,zlib,zipfile
from pathlib import PurePosixPath
from .model import LimitError

ASSET_EXT={".png",".jpg",".jpeg",".webp",".gif",".bmp",".svg",".avif",".tga",
".ogg",".opus",".mp3",".wav",".flac",".m4a",".aac",".webm",".mp4",".mkv",".ogv",".avi",
".ttf",".otf",".woff",".woff2",".json",".rpa",".rpy",".rpyc"}
KNOWN_MOBILE={".png",".jpg",".jpeg",".webp",".gif",".bmp",".ogg",".opus",".mp3",".wav",".flac",".webm",".ogv",".ttf",".otf",".json",".rpy",".rpyc",".rpa"}
MEDIA={".png",".jpg",".jpeg",".webp",".gif",".bmp",".svg",".avif",".tga",".ogg",".opus",".mp3",".wav",".flac",".m4a",".aac",".webm",".mp4",".mkv",".ogv",".avi",".ttf",".otf",".woff",".woff2"}
LITERAL_REF=re.compile(r'''(?P<q>["'])(?P<path>[^"'\r\n]{1,400}\.(?:png|jpe?g|webp|gif|bmp|svg|avif|tga|ogg|opus|mp3|wav|flac|m4a|aac|webm|mp4|mkv|ogv|avi|ttf|otf|woff2?|json|rpa))(?P=q)''',re.I)

def header_error(ext,head,size,tail=b""):
    if size==0:return "Empty file"
    if ext==".png":
        if not head.startswith(b"\x89PNG\r\n\x1a\n") or len(head)<24 or head[12:16]!=b"IHDR":return "Invalid PNG signature/IHDR"
        w,h=struct.unpack(">II",head[16:24])
        if not w or not h:return "Invalid PNG dimensions"
        if tail and not tail.endswith(b"IEND\xaeB\x60\x82"):return "PNG missing IEND"
    elif ext in (".jpg",".jpeg"):
        if not head.startswith(b"\xff\xd8\xff"):return "Invalid JPEG signature"
        if tail and not tail.endswith(b"\xff\xd9"):return "JPEG missing end-of-image marker"
    elif ext==".webp":
        if len(head)<12 or head[:4]!=b"RIFF" or head[8:12]!=b"WEBP":return "Invalid WebP signature"
        if struct.unpack("<I",head[4:8])[0]+8>size:return "Truncated WebP RIFF"
    elif ext==".wav":
        if len(head)<12 or head[:4] not in (b"RIFF",b"RF64") or head[8:12]!=b"WAVE":return "Invalid WAV header"
    elif ext in (".ogg",".opus",".ogv") and not head.startswith(b"OggS"):return "Invalid Ogg signature"
    elif ext==".mp3" and not (head.startswith(b"ID3") or len(head)>1 and head[0]==255 and head[1]&224==224):return "MP3 header not recognized"
    elif ext==".flac" and not head.startswith(b"fLaC"):return "Invalid FLAC signature"
    elif ext in (".webm",".mkv") and not head.startswith(b"\x1a\x45\xdf\xa3"):return "Invalid EBML header"
    elif ext in (".mp4",".m4a",".avif") and len(head)>=12 and head[4:8]!=b"ftyp":return "ISO BMFF ftyp not recognized"
    elif ext==".gif" and not head.startswith((b"GIF87a",b"GIF89a")):return "Invalid GIF header"
    elif ext==".bmp" and not head.startswith(b"BM"):return "Invalid BMP header"
    elif ext in (".ttf",".otf") and head[:4] not in (b"\x00\x01\x00\x00",b"OTTO",b"true",b"ttcf"):return "Invalid OpenType/TrueType header"
    elif ext in (".woff",".woff2") and head[:4] not in (b"wOFF",b"wOF2"):return "Invalid WOFF header"
    return None

def png_chunk_error(entry,budget):
    """Validate PNG chunk CRC without decoding pixels or allocating chunk sizes."""
    with entry.open() as f:
        if f.read(8)!=bytes((137,80,78,71,13,10,26,10)):return "Invalid PNG signature"
        seen=8;chunks=0
        while seen+12<=entry.size:
            budget.check();h=f.read(8)
            if len(h)!=8:return "Truncated PNG chunk header"
            length,kind=struct.unpack(">I4s",h);chunks+=1
            if chunks>100000 or length>entry.size-seen-12:return "Invalid PNG chunk length/count"
            crc=zlib.crc32(kind);remain=length
            while remain:
                budget.check();buf=f.read(min(remain,1024*1024))
                if not buf:return "Truncated PNG chunk"
                crc=zlib.crc32(buf,crc);remain-=len(buf)
            expected=f.read(4)
            if len(expected)!=4 or struct.unpack(">I",expected)[0]!=crc&0xffffffff:
                return "PNG chunk CRC mismatch: "+kind.decode("ascii",errors="replace")
            seen+=12+length
            if kind==b"IEND":return "Invalid PNG IEND length" if length else None if seen==entry.size else f"{entry.size-seen} trailing bytes after PNG IEND"
        return "PNG missing IEND"

def check_ref(inv,report,ref,file,line,local=False,check="resource-reference",targets=None,base=None,context_logical=None):
    if not isinstance(ref,str) or not ref or "://" in ref or re.search(r"[%{}\[\]<>]",ref):return
    ref=ref.replace("\\","/")
    if ref.startswith("/") or re.match(r"^[A-Za-z]:",ref) or ".." in ref.split("/"):
        for target in targets or report.settings.targets:
            report.add(check,target,"ERROR",file,line,"Non-logical path: "+ref,"Use a path relative to the Ren'Py loader root.","high",{"path":ref})
        return
    candidates=[ref]
    if context_logical:
        candidates.append((PurePosixPath(context_logical).parent/ref).as_posix())
    if inv.mode=="mod" and re.match(r"^mods/[^/]+/",ref):
        stripped=ref.split("/",2)[2]
        if inv.get(stripped):
            report.add("legacy-resource-path","all","WARNING",file,line,
                       f"Legacy mod prefix {ref!r}; matching local asset {stripped!r}",
                       "Verify the custom resolver removes legacy prefixes; avoid hard-coded mod directory names.","medium")
            return
    if any(inv.get(x) for x in candidates) or (base and base.get(ref)):return
    matches=sorted(set(m for c in candidates for m in inv.case_matches(c))|set(base.case_matches(ref) if base else []))
    if matches:
        for target in targets or report.settings.targets:
            report.add("case-mismatch",target,"WARNING" if target=="windows" else "ERROR",file,line,
                       f"Reference {ref!r} differs in case from {matches}","Use the exact case of the asset name.","high",{"path":ref,"matches":matches})
        return
    sev="ERROR" if local and not inv.has_unreadable_archives and report.complete else "WARNING" if inv.mode=="full" and report.complete else "UNVERIFIED"
    report.add(check,"all",sev,file,line,f"Asset not present in supplied inventory: {ref}",
               "Add the missing mod asset or scan with the original game resources." if local else "Verify against original game/RPA; an add-on can use base assets.",
               "high" if sev=="ERROR" else "low",{"path":ref,"local_reference":local})

def walk_json(obj):
    stack=[obj]
    while stack:
        val=stack.pop()
        if isinstance(val,dict):
            for k,v in val.items():
                if isinstance(v,str) and k.lower() in ("path","file","filename","image","audio","font","sprite") and PurePosixPath(v).suffix.lower() in ASSET_EXT:yield v
                else:stack.append(v)
        elif isinstance(val,list):stack.extend(val)

def scan_resources(inv,report,budget,progress,base=None):
    hashes={};checked=0;header_checked=0;json_checked=0;rpyc=0;data_bytes=0;skipped_json=0
    total=len(inv.entries)
    for i,e in enumerate(inv.entries):
        budget.check()
        if i%50==0:progress("Resources",i,total)
        ext=PurePosixPath(e.logical).suffix.lower()
        if any(ord(c)>127 for c in e.logical):
            report.add("filename-unicode","all","WARNING",e.source,None,"Non-ASCII filename (Unicode)","Unicode can work; ensure NFC, exact name and package encoding.","medium")
        if unicodedata.normalize("NFC",e.logical)!=e.logical:
            report.add("filename-normalization","all","WARNING",e.source,None,"Filename is not NFC normalized","Normalize references and filenames consistently.")
        if re.search(r'[<>:"|?*\x00-\x1f]',e.logical) or any(t.endswith((" ",".")) or re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?",t) for t in e.logical.split("/")):
            report.add("filename-portability","windows","ERROR",e.source,None,"Filename contains Windows-reserved characters or name","Use a portable name and update references.","high")
        if "\\" in e.source and inv.source.is_file():
            report.add("path-separators","all","WARNING",e.source,None,"Archive name contains backslash","Use forward slashes.")
        if ext in MEDIA and ext not in KNOWN_MOBILE:
            for t in report.settings.targets:
                if t!="windows":report.add("media-format",t,"UNVERIFIED",e.source,None,f"{ext} decoder support depends on runtime/build","Prefer tested PNG/WebP, Ogg Vorbis, WebM, TTF/OTF; test actual codec.")
        try:
            if ext==".json" and e.size>budget.limits.max_text_bytes:
                skipped_json+=1
                report.add("json-limit","all","UNVERIFIED",e.source,None,f"JSON exceeds per-file text budget ({e.size} bytes)","Validate this JSON separately; scanning continues for other resources.","high")
            elif ext==".json":
                content=e.read(budget.limits.max_text_bytes).decode("utf-8-sig")
                try:obj=json.loads(content)
                except json.JSONDecodeError as ex:
                    report.add("json","all","ERROR",e.source,ex.lineno,f"Invalid JSON: {ex.msg}","Correct JSON syntax.","high");continue
                json_checked+=1
                for ref in walk_json(obj):check_ref(inv,report,ref,e.source,None,local=True,check="json-asset",base=base,context_logical=e.logical)
            if ext==".rpyc":
                rpyc+=1
                with e.open() as f:header=f.read(16)
                if not (header.startswith(b"RENPY RPC2") or header.startswith(b"\x78")):
                    report.add("rpyc-header","all","WARNING",e.source,None,"Unknown RPYC header","Recompile using the intended Ren'Py SDK; never unpickle untrusted RPYC.","medium")
                counterpart=inv.get(e.logical[:-1])
                if counterpart is None:report.add("orphan-rpyc","all","UNVERIFIED",e.source,None,"Compiled script has no matching source (may be intentional distribution)","Verify version and source history before deleting.")
                elif e.mtime and counterpart.mtime and counterpart.mtime>e.mtime+2:report.add("stale-rpyc","all","WARNING",e.source,None,"Source timestamp is newer than compiled script","Recompile in a copy with the target SDK; timestamps alone are not proof.")
            if ext in MEDIA or report.settings.verify_hashes:
                if ext==".rpa":continue
                digest=hashlib.sha256();head=b"";tail=b"";n=0
                with e.open() as f:
                    while True:
                        budget.check();chunk=f.read(1024*1024)
                        if not chunk:break
                        if not head:head=chunk[:64]
                        tail=(tail+chunk)[-32:];n+=len(chunk)
                        if n>e.size:raise OSError("Read exceeds declared size")
                        if report.settings.verify_hashes:digest.update(chunk)
                        if not report.settings.verify_hashes and not e.archived and inv.source.is_dir():break
                if report.settings.verify_hashes or not inv.source.is_dir() or e.archived:
                    if n!=e.size:raise OSError("Truncated file")
                    checked+=1;data_bytes+=n
                if ext in MEDIA:
                    header_checked+=1;err=header_error(ext,head,e.size,tail if n==e.size else b"")
                    if err:report.add("media-integrity","all","ERROR" if not err.endswith("not recognized") else "WARNING",e.source,None,err,"Re-export asset and verify decoder on target runtime.","high" if not err.endswith("not recognized") else "medium")
                    if ext==".png" and not err and report.settings.verify_hashes:
                        png_error=png_chunk_error(e,budget)
                        if png_error:report.add("png-crc","all","WARNING" if "trailing bytes" in png_error else "ERROR",e.source,None,png_error,"Re-export the PNG file; some decoders tolerate trailing data.","high")
                    if ext==".png" and len(head)>=24 and head.startswith(b"\x89PNG"):
                        w,h=struct.unpack(">II",head[16:24])
                        if max(w,h)>4096 or w*h*4>32*1024**2:
                            report.add("texture-memory","all","WARNING",e.source,None,f"{w}×{h}, estimated raw RGBA {w*h*4/1024**2:.1f} MiB","Review target GPU texture size and simultaneous layers.","medium")
                if report.settings.verify_hashes and n==e.size and e.size>0:
                    key=(e.size,digest.hexdigest())
                    if key in hashes and hashes[key]!=e.logical:report.add("duplicate-content","all","INFO",e.source,None,"Identical SHA-256 content: "+hashes[key],"Duplicates may be intentional; do not delete automatically.","high")
                    else:hashes[key]=e.logical
        except (OSError,ValueError,UnicodeError,LimitError,zlib.error,zipfile.BadZipFile) as exc:
            if isinstance(exc,LimitError):raise
            report.add("resource-read","all","ERROR",e.source,None,str(exc),"Repair or replace corrupt/unreadable file.","high")
    if skipped_json:report.complete=False
    report.stats["large_json_skipped"]=skipped_json
    progress("Resources",total,total)
    report.stats.update(files_streamed=checked,bytes_streamed=data_bytes,media_headers_checked=header_checked,json_validated=json_checked,rpyc_headers_checked=rpyc)
    report.add("resource-integrity","all","INFO",str(inv.source),None,f"Streamed {checked} entries; checked {header_checked} media headers, {json_checked} valid JSON documents.",
               "Header and CRC checks cannot certify full audio/video/image decoding.")
