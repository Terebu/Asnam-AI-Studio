"""Read-only, bounded virtual file inventory. No archive extraction."""
from __future__ import annotations
import contextlib, io, os, pickle, pickletools, re, shutil, stat, tempfile, zipfile, zlib, struct
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Callable
from .model import Report, Budget, LimitError

class UnsafeArchive(ValueError): pass
class UnsupportedArchive(ValueError): pass

def safe_name(name):
    n=name.replace("\\","/")
    if not n or n.startswith("/") or re.match(r"^[A-Za-z]:",n) or "\x00" in n:
        raise UnsafeArchive("absolute, drive-qualified, or NUL path")
    parts=n.rstrip("/").split("/")
    if any(p in ("",".","..") or ":" in p or any(ord(c)<32 for c in p) for p in parts):
        raise UnsafeArchive("unsafe relative component")
    return "/".join(parts)

def is_reparse(st):
    return bool(getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400))

@dataclass
class Entry:
    logical: str
    source: str
    size: int
    opener: Callable
    mtime: float|None=None
    archived: bool=False
    def open(self):return self.opener()
    def read(self, limit):
        if self.size>limit: raise LimitError(f"Entry exceeds read limit: {self.logical}")
        with self.open() as f:data=f.read(limit+1)
        if len(data)>limit: raise LimitError("Read limit exceeded")
        if len(data)!=self.size: raise OSError("Truncated entry")
        return data

class SegmentReader(io.RawIOBase):
    def __init__(self, source, offset, length, prefix):
        self.source=source;self.offset=offset;self.length=length;self.prefix=prefix;self.pos=0
    def readable(self):return True
    def readinto(self,b):
        if self.pos>=len(self.prefix)+self.length:return 0
        n=0
        if self.pos<len(self.prefix):
            k=min(len(b),len(self.prefix)-self.pos)
            b[:k]=self.prefix[self.pos:self.pos+k];self.pos+=k;n+=k
        if n<len(b):
            self.source.seek(self.offset+self.pos-len(self.prefix))
            raw=self.source.read(min(len(b)-n,len(self.prefix)+self.length-self.pos))
            b[n:n+len(raw)]=raw;self.pos+=len(raw);n+=len(raw)
        return n

# No GLOBAL, STACK_GLOBAL, REDUCE, BUILD, NEWOBJ, PERSID, EXT, INST, OBJ.
_ALLOWED=set("""PROTO FRAME STOP MARK POP POP_MARK DUP NONE NEWTRUE NEWFALSE
INT BININT BININT1 BININT2 LONG LONG1 LONG4 STRING BINSTRING SHORT_BINSTRING
UNICODE BINUNICODE SHORT_BINUNICODE BINUNICODE8 BINBYTES SHORT_BINBYTES BINBYTES8
EMPTY_LIST LIST APPEND APPENDS EMPTY_TUPLE TUPLE TUPLE1 TUPLE2 TUPLE3
EMPTY_DICT DICT SETITEM SETITEMS PUT BINPUT LONG_BINPUT MEMOIZE GET BINGET LONG_BINGET""".split())
class PrimitiveUnpickler(pickle.Unpickler):
    def find_class(self,module,name): raise UnsafeArchive("RPA index contains class lookup")
    def persistent_load(self,pid): raise UnsafeArchive("RPA index contains persistent object")

def read_rpa_index(f, size, budget):
    head=f.read(40); v=head[:7]
    if v not in (b"RPA-2.0",b"RPA-3.0"):
        raise UnsupportedArchive("Only RPA-2.0 and RPA-3.0 indexes supported")
    try:
        index_offset=int(head[8:24],16)
        key=int(head[25:33],16) if v==b"RPA-3.0" else 0
    except ValueError as exc:raise UnsafeArchive("Malformed RPA header") from exc
    if not (24<=index_offset<size):raise UnsafeArchive("RPA index offset out of bounds")
    cap=budget.limits.max_index_bytes
    if size-index_offset>cap:raise LimitError("Compressed RPA index too large")
    f.seek(index_offset)
    dec=zlib.decompressobj();raw=dec.decompress(f.read(cap+1),cap+1)
    if len(raw)>cap or not dec.eof or dec.unconsumed_tail:raise LimitError("Oversized or incomplete RPA index")
    for count,(op,arg,pos) in enumerate(pickletools.genops(raw)):
        budget.check()
        if count>budget.limits.max_files*30:raise LimitError("RPA opcode limit")
        if op.name not in _ALLOWED:raise UnsafeArchive("Unsafe RPA opcode: "+op.name)
        if op.name in ("LONG_BINPUT","BINPUT","PUT","GET","BINGET","LONG_BINGET") and isinstance(arg,int) and not 0<=arg<=budget.limits.max_files*30:
            raise UnsafeArchive("RPA memo index exceeds safe limit")
    index=PrimitiveUnpickler(io.BytesIO(raw),encoding="bytes").load()
    if type(index) is not dict or len(index)>budget.limits.max_files:raise UnsafeArchive("Invalid RPA index")
    for name,records in index.items():
        budget.check()
        if type(name) is bytes:name=name.decode("utf-8")
        if type(name) is not str or type(records) not in (tuple,list) or len(records)!=1:
            raise UnsupportedArchive("Non-standard/multi-segment RPA index")
        name=safe_name(name);rec=records[0]
        if type(rec) not in (tuple,list) or len(rec) not in (2,3) or type(rec[0]) is not int or type(rec[1]) is not int:
            raise UnsafeArchive("Invalid RPA entry")
        offset,length=rec[0]^key,rec[1]^key;prefix=rec[2] if len(rec)==3 else b""
        if prefix is None:prefix=b""
        if type(prefix) is str:prefix=prefix.encode("latin-1")
        if type(prefix) is not bytes or len(prefix)>65536:raise UnsafeArchive("Invalid RPA prefix")
        if offset<24 or length<0 or offset+length>index_offset:raise UnsafeArchive("Invalid RPA offset or size")
        yield name,offset,length,prefix

class Inventory:
    def __init__(self, source, report, budget, source_kind="auto"):
        self.source=Path(source);self.report=report;self.budget=budget
        self.stack=contextlib.ExitStack();self.entries=[];self.by_name={};self.folded={}
        self.mode="mod";self.mod_name=self.source.stem;self.forced_kind=source_kind
        self.has_unreadable_archives=False
    def __enter__(self):
        try:self._collect();return self
        except BaseException:self.stack.close();raise
    def __exit__(self,*args):self.stack.close()
    def issue(self,check,severity,file,reason,recommendation,confidence="high"):
        self.report.add(check,"all",severity,file,None,reason,recommendation,confidence)
    def _register(self,entry):
        self.budget.add(entry.size)
        if entry.size>self.budget.limits.max_entry_bytes:
            self.report.complete=False
            self.issue("entry-limit","UNVERIFIED",entry.source,"File exceeds per-entry budget","Increase limit only for a trusted large file.")
            return
        if entry.logical in self.by_name:
            self.issue("duplicate-path","WARNING",entry.source,"Multiple sources provide "+entry.logical,"Check archive/load order; keep the intended version.")
        self.entries.append(entry);self.by_name.setdefault(entry.logical,entry)
        self.folded.setdefault(entry.logical.casefold(),set()).add(entry.logical)
    def _collect(self):
        if self.source.is_dir():
            root=self.source
            if (root/"game").is_dir():
                child=root/"game"
                if child.is_symlink() or is_reparse(child.lstat()) or not child.resolve().is_relative_to(root.resolve()):
                    raise UnsafeArchive("The game root is a symlink, junction or escapes its project")
                root=child;self.mode="full"
            elif root.name.lower()=="game":self.mode="full"
            self.mod_name=self.source.name if self.mode=="mod" else ""
            base=root.resolve()
            for cur,dirs,files in os.walk(root,followlinks=False):
                self.budget.check();keep=[]
                for x in dirs:
                    p=Path(cur)/x
                    try:
                        if x in (".git",".idea","__pycache__","cache","saves") or p.is_symlink() or is_reparse(p.lstat()):continue
                        if not p.resolve().is_relative_to(base):continue
                        keep.append(x)
                    except OSError:continue
                dirs[:]=sorted(keep)
                for x in sorted(files):
                    p=Path(cur)/x
                    try:
                        st=p.lstat()
                        if p.is_symlink() or is_reparse(st) or not stat.S_ISREG(st.st_mode) or not p.resolve().is_relative_to(base):
                            self.issue("filesystem-link","UNVERIFIED",str(p),"Link, reparse point or non-regular file skipped","Provide an ordinary file within the project.");continue
                        logical=safe_name(p.relative_to(root).as_posix())
                        self._register(Entry(logical,str(p),st.st_size,lambda p=p:p.open("rb"),st.st_mtime))
                    except (OSError,UnsafeArchive) as exc:self.issue("unreadable","ERROR",str(p),str(exc),"Check file name and read permissions.")
        elif self.source.suffix.lower() in (".zip",".apk",".ipa"):self._zip()
        elif self.source.suffix.lower() in (".rpa",".rpy",".rpyc",".json") and self.source.is_file():
            st=self.source.stat();self._register(Entry(self.source.name,str(self.source),st.st_size,lambda:self.source.open("rb"),st.st_mtime))
        else:raise OSError("Unsupported source or path not found")
        if self.forced_kind!="auto":self.mode=self.forced_kind
        for e in tuple(self.entries):
            if PurePosixPath(e.logical).suffix.lower()==".rpa":self._rpa(e)
        for folded,names in self.folded.items():
            if len(names)>1:self.issue("case-collision","WARNING",", ".join(sorted(names)),"Names collide on case-insensitive filesystems","Use unique casing and exact logical references.")
        self.report.stats.update(inventory_entries=len(self.entries),inventory_bytes=self.budget.bytes,project_kind=self.mode,mod_name=self.mod_name)
    def _zip(self):
        # Bound central-directory allocation before zipfile parses it.
        with self.source.open("rb") as f:
            size=self.source.stat().st_size
            f.seek(max(0,size-65557))
            tail=f.read(65557)
        at=tail.rfind(bytes((80,75,5,6)))
        if at<0 or len(tail)-at<22:raise zipfile.BadZipFile("Missing ZIP end-of-central-directory")
        _,disk,cd_disk,disk_entries,count,cd_size,cd_offset,comment=struct.unpack_from("<4s4H2LH",tail,at)
        if disk or cd_disk or disk_entries!=count or count==65535 or cd_size==0xffffffff or cd_offset==0xffffffff:
            raise LimitError("Multi-volume or ZIP64 central directory not supported in v0.1")
        if count>self.budget.limits.max_files or cd_size>self.budget.limits.max_index_bytes or cd_offset+cd_size>size:
            raise LimitError("ZIP central directory exceeds safe bounds")
        z=self.stack.enter_context(zipfile.ZipFile(self.source));infos=z.infolist()
        if len(infos)>self.budget.limits.max_files:raise LimitError("ZIP central directory exceeds file limit")
        valid=[];total=0
        for info in infos:
            self.budget.check()
            try:
                n=safe_name(info.filename);mode=(info.external_attr>>16)&0xffff
                if stat.S_ISLNK(mode):raise UnsafeArchive("symlink member")
                if info.flag_bits&1:raise UnsupportedArchive("encrypted member")
                if info.is_dir():continue
                if info.file_size>self.budget.limits.max_entry_bytes:raise LimitError("entry too large")
                if info.file_size>1024*1024 and info.file_size/max(info.compress_size,1)>self.budget.limits.max_ratio:raise LimitError("compression ratio exceeds limit")
                total+=info.file_size
                if total>self.budget.limits.max_total_bytes:raise LimitError("ZIP expanded size exceeds budget")
                valid.append((info,n))
            except UnsafeArchive as exc:
                self.report.complete=False
                self.issue("archive-traversal","CRITICAL",info.filename,str(exc),"Rebuild archive with safe relative file names.")
            except (LimitError,UnsupportedArchive) as exc:
                self.report.complete=False;self.issue("archive-limit","UNVERIFIED",info.filename,str(exc),"Use an ordinary unencrypted archive within configured limits.")
        suffix=self.source.suffix.lower();game_prefixes=set()
        for _,n in valid:
            parts=n.split("/")
            for k,part in enumerate(parts[:-1]):
                if part in ("game","x-game") and (k==0 or suffix in (".apk",".ipa") or k<=1):
                    game_prefixes.add("/".join(parts[:k+1])+"/");break
        prefix=""
        if game_prefixes:
            candidates=sorted(game_prefixes,key=lambda p:(-sum(n.startswith(p) for _,n in valid),len(p),p))
            prefix=candidates[0];self.mode="full";self.mod_name=""
            if len(candidates)>1:self.issue("package-layout","UNVERIFIED",str(self.source),"Multiple candidate game roots; scanning largest","Inspect package layout or scan unpacked game folder.")
        elif valid:
            roots={n.split("/")[0] for _,n in valid if "/" in n}
            if len(roots)==1 and all("/" in n for _,n in valid):
                prefix=next(iter(roots))+"/";self.mod_name=prefix.rstrip("/")
            if suffix in (".apk",".ipa"):self.issue("package-layout","UNVERIFIED",str(self.source),"Game root not identified; inspecting available members","Provide unpacked game resources for a more complete scan.")
        for info,n in valid:
            if prefix and not n.startswith(prefix):continue
            logical=n[len(prefix):]
            if suffix==".apk" and "x-game/" in prefix:
                logical="/".join(t[2:] if t.startswith("x-") else t for t in logical.split("/"))
            if not logical:continue
            try:mtime=datetime(*info.date_time).timestamp()
            except (ValueError,OverflowError,OSError):mtime=None
            self._register(Entry(logical,n,info.file_size,lambda z=z,i=info:z.open(i,"r"),mtime,False))
    def _rpa(self,e):
        try:
            if self.source.is_dir() or self.source.suffix.lower()==".rpa":f=self.stack.enter_context(e.open())
            else:
                if e.size>512*1024**2:raise LimitError("Nested RPA exceeds 512 MiB random-access cap; scan RPA separately")
                temp_dir=self.report.settings.temp_dir or tempfile.gettempdir()
                if shutil.disk_usage(temp_dir).free<e.size+128*1024**2:raise LimitError("Not enough temporary disk space")
                f=self.stack.enter_context(tempfile.SpooledTemporaryFile(max_size=4*1024**2,dir=temp_dir))
                with e.open() as s:
                    while True:
                        self.budget.check();block=s.read(1024**2)
                        if not block:break
                        if f.tell()+len(block)>e.size:raise UnsafeArchive("RPA expands beyond declared size")
                        f.write(block)
                if f.tell()!=e.size:raise UnsafeArchive("Truncated nested RPA")
                f.seek(0)
            records=list(read_rpa_index(f,e.size,self.budget))
            for n,off,length,prefix in records:
                self._register(Entry(n,e.source+"!"+n,length+len(prefix),
                    lambda f=f,o=off,l=length,p=prefix:io.BufferedReader(SegmentReader(f,o,l,p)),e.mtime,True))
            self.issue("rpa-index","PASS",e.source,f"Validated RPA index ({len(records)} entries)","No extraction or object execution performed.")
        except (OSError,ValueError,EOFError,UnicodeError,pickle.UnpicklingError,zlib.error,zipfile.BadZipFile,LimitError) as exc:
            self.has_unreadable_archives=True;self.report.complete=False
            sev="CRITICAL" if isinstance(exc,UnsafeArchive) else "UNVERIFIED" if isinstance(exc,(UnsupportedArchive,LimitError)) else "ERROR"
            self.issue("rpa-index",sev,e.source,str(exc),"Inspect archive with a trusted extractor in an isolated environment.")
    def get(self,name):return self.by_name.get(name)
    def case_matches(self,name):return sorted(self.folded.get(name.casefold(),()))
