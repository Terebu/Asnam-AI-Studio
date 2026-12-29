"""Tiny, bounded AST abstract interpreter for pure path expressions.
No eval/exec, arbitrary import, file access or project-code invocation.
Unknown values stay unknown; unsupported branches are not guessed.
"""
from __future__ import annotations
import ast, dataclasses, re
from .model import LimitError

UNKNOWN=object()
@dataclasses.dataclass
class V:
    data:object=UNKNOWN
    origins:tuple=()
    @property
    def known(self):return self.data is not UNKNOWN

def val(x):return x if isinstance(x,V) else V(x)
def merge(*vs):
    out=[]
    for v in vs:
        for x in val(v).origins:
            if x not in out:out.append(x)
            if len(out)>=12:return tuple(out)
    return tuple(out)
class Returned(Exception):
    def __init__(self,value):self.value=value
class Guarded(Exception):pass

class Interpreter:
    def __init__(self,loader,report,budget):
        self.loader=loader;self.s=loader.scenario;self.report=report;self.budget=budget
        self.env={};self.aliases={"os":"os","posixpath":"posixpath","ntpath":"ntpath"}
        self.funcs={};self.block=None;self.steps=0;self.depth=0;self.resolved=0
        self.failed=0;self.unknown=0;self.evidence=[];self.definitions={}
    def tick(self):
        self.steps+=1
        if self.steps%1024==0:self.budget.check()
        if self.steps>self.budget.limits.max_interpreter_steps:raise LimitError("Symbolic step budget reached")
    def qname(self,n):
        if isinstance(n,ast.Name):return self.aliases.get(n.id,n.id)
        if isinstance(n,ast.Attribute):
            a=self.qname(n.value)
            return a+"."+n.attr if a else ""
        return ""
    def origin(self,n,op,inputs,result):
        return {"source_file":self.block.file,"line":getattr(n,"lineno",self.block.line),
                "operation":op,"inputs":inputs,"result":result}
    def issue(self,check,severity,n,reason,rec,confidence="high",evidence=None):
        e={"scenario":self.s.name,"gamedir":self.s.gamedir,"searchroot":self.s.searchroot}
        if evidence:e.update(evidence)
        self.report.add(check,self.s.platform,severity,self.block.file,getattr(n,"lineno",self.block.line),
            f"[{self.s.name}] "+reason,rec,confidence,e)
    def eval(self,n,env):
        self.tick()
        if n is None:return V(None)
        if isinstance(n,ast.Constant):
            return V(n.value) if type(n.value) in (str,int,bool,type(None),float) else V()
        if isinstance(n,ast.Name):return env.get(n.id,V())
        if isinstance(n,ast.Attribute):
            q=self.qname(n)
            if q=="config.gamedir":return V(self.s.gamedir)
            if q=="config.basedir":return V(self.s.path.dirname(self.s.gamedir))
            if q=="config.savedir":return V(self.s.path.join(self.s.searchroot,"saves"))
            if q in ("renpy.windows","renpy.android","renpy.ios","renpy.mobile"):
                return V(self.s.platform==q.split(".")[-1] if q!="renpy.mobile" else self.s.platform!="windows")
            return V()
        if isinstance(n,(ast.Tuple,ast.List,ast.Set)):
            if len(n.elts)>50000:return V()
            vs=[self.eval(x,env) for x in n.elts]
            if any(not v.known for v in vs):return V()
            try:return V((tuple if isinstance(n,ast.Tuple) else list if isinstance(n,ast.List) else set)(v.data for v in vs),merge(*vs))
            except (TypeError,ValueError):return V()
        if isinstance(n,ast.BinOp):
            a,b=self.eval(n.left,env),self.eval(n.right,env)
            if not (a.known and b.known):return V()
            try:
                if isinstance(n.op,ast.Add) and type(a.data)==type(b.data) and type(a.data) in (str,int,float,tuple,list):
                    if type(a.data) in (str,list,tuple) and len(a.data)+len(b.data)>65536:return V()
                    return V(a.data+b.data,merge(a,b))
                if isinstance(n.op,ast.Mod):return V()  # arbitrary printf widths can allocate unbounded memory
            except (ValueError,TypeError,OverflowError):pass
            return V()
        if isinstance(n,ast.Subscript):
            a=self.eval(n.value,env)
            if not a.known or type(a.data) not in (str,list,tuple,dict):return V()
            if isinstance(n.slice,ast.Slice):
                z=[self.eval(x,env) for x in (n.slice.lower,n.slice.upper,n.slice.step)]
                if any(not k.known for k in z):return V()
                ix=V(slice(*(k.data for k in z)))
            else:ix=self.eval(n.slice,env)
            if not ix.known:return V()
            try:return V(a.data[ix.data],merge(a,ix))
            except (TypeError,KeyError,IndexError,ValueError):return V()
        if isinstance(n,ast.Compare):
            a=self.eval(n.left,env)
            for op,x in zip(n.ops,n.comparators):
                b=self.eval(x,env)
                if not a.known or not b.known:return V()
                try:
                    if isinstance(op,ast.Eq):ok=a.data==b.data
                    elif isinstance(op,ast.NotEq):ok=a.data!=b.data
                    elif isinstance(op,ast.Is):ok=a.data is b.data
                    elif isinstance(op,ast.IsNot):ok=a.data is not b.data
                    elif isinstance(op,ast.In):ok=a.data in b.data
                    elif isinstance(op,ast.NotIn):ok=a.data not in b.data
                    elif isinstance(op,ast.Lt):ok=a.data<b.data
                    elif isinstance(op,ast.Gt):ok=a.data>b.data
                    elif isinstance(op,ast.LtE):ok=a.data<=b.data
                    elif isinstance(op,ast.GtE):ok=a.data>=b.data
                    else:return V()
                except TypeError:return V()
                if not ok:return V(False)
                a=b
            return V(True)
        if isinstance(n,ast.BoolOp):
            for x in n.values:
                r=self.eval(x,env)
                if not r.known:return V()
                if isinstance(n.op,ast.And) and not r.data:return r
                if isinstance(n.op,ast.Or) and r.data:return r
            return r
        if isinstance(n,ast.UnaryOp):
            x=self.eval(n.operand,env)
            if isinstance(n.op,ast.Not) and x.known:return V(not x.data)
            if isinstance(n.op,ast.USub) and type(x.data) is int:return V(-x.data)
            return V()
        if isinstance(n,ast.IfExp):
            test=self.eval(n.test,env)
            return self.eval(n.body if test.data else n.orelse,env) if test.known else V()
        if isinstance(n,ast.Call):return self.call(n,env)
        return V()
    def bind(self,target,value,env):
        if isinstance(target,ast.Name):env[target.id]=value
        elif isinstance(target,(ast.Tuple,ast.List)) and value.known and isinstance(value.data,(tuple,list)) and len(value.data)==len(target.elts):
            for k,v in zip(target.elts,value.data):self.bind(k,V(v,value.origins),env)
    def call(self,n,env):
        q=self.qname(n.func);args=[self.eval(x,env) for x in n.args]
        kwargs={x.arg:self.eval(x.value,env) for x in n.keywords if x.arg}
        all_known=all(x.known for x in args) and all(x.known for x in kwargs.values())
        a=[x.data for x in args];kw={k:v.data for k,v in kwargs.items()}
        sources=merge(*args,*kwargs.values())
        if q in ("renpy.file","renpy.open_file","renpy.loadable","renpy.loader.load") or q.startswith("im.") and q.split(".")[-1] in ("Scale","FactorScale","Image","Crop"):
            return self.sink(n,q,args)
        if q=="renpy.loader.listdirfiles":return V(self.loader.listdirfiles())
        if q=="renpy.list_files":return V(list(self.loader.names))
        if q=="os.getcwd":return V(self.s.cwd)
        if not all_known:return V()
        if q.startswith(("os.path.","posixpath.","ntpath.")):
            method=q.rsplit(".",1)[-1];p=self.s.path
            if method in ("join","normcase","normpath","dirname","basename","isabs","split","splitext","relpath","abspath"):
                try:
                    if not a or any(type(x) is not str for x in a) or any(type(v) is not str for v in kw.values()):return V()
                    if method=="abspath":result=p.normpath(p.join(self.s.cwd,a[0]))
                    elif method=="relpath":
                        start=a[1] if len(a)>1 else kw.get("start",self.s.cwd)
                        # Avoid host-CWD dependence for relative synthetic input.
                        result=p.relpath(p.join(self.s.cwd,a[0]),p.join(self.s.cwd,start))
                    else:result=getattr(p,method)(*a,**kw)
                    orig=self.origin(n,q,a,result)
                    if method=="relpath" and isinstance(result,str) and ".." in result.replace("\\","/").split("/"):
                        self.issue("physical-logical-root","WARNING",n,f"Computed relative path contains parent traversal: {result}",
                                   "Preserve the logical filename/prefix from the loader instead of deriving it from config.gamedir.",
                                   evidence={"origin":orig})
                    return V(result,merge(V(None,sources),V(None,(orig,))))
                except (ValueError,TypeError,OSError) as exc:
                    self.issue("path-computation","WARNING",n,f"Modeled {q} fails: {exc}","Do not derive loader paths from unrelated physical roots.","high")
                    return V()
        try:
            if q=="set" and not a:return V(set())
            if q=="len" and len(a)==1 and type(a[0]) in (str,list,tuple,set,dict):return V(len(a[0]),sources)
            if q=="iter" and len(a)==1 and type(a[0]) in (list,tuple,set):return V(tuple(a[0]),sources)
            if q=="next" and len(a)==1 and type(a[0]) is tuple and a[0]:return V(a[0][0],sources)
            if q=="str" and len(a)==1 and type(a[0]) in (str,int,float,bool):return V(str(a[0]),sources)
            if isinstance(n.func,ast.Attribute):
                receiver=self.eval(n.func.value,env);m=n.func.attr
                if receiver.known and type(receiver.data) is str and m in ("replace","split","rsplit","startswith","endswith","strip","rstrip","lstrip","lower","casefold","upper"):
                    if len(receiver.data)>65536 or any(type(x) not in (str,int,tuple) for x in a):return V()
                    if m=="replace" and len(a)>1 and isinstance(a[1],str) and len(a[1])*max(1,len(receiver.data))>1024**2:return V()
                    result=getattr(receiver.data,m)(*a,**kw)
                    return V(result,merge(receiver,*args))
                if receiver.known and type(receiver.data) is set and m=="add" and len(a)==1:
                    if len(receiver.data)<50000:receiver.data.add(a[0])
                    return V(None)
            if q in self.funcs and self.depth<8:
                func,block=self.funcs[q]
                names=[x.arg for x in func.args.args]
                if not func.args.vararg and not func.args.kwarg and len(a)<=len(names) and not any(k not in names for k in kw):
                    e=dict(self.env)
                    for k,v in zip(names,args):e[k]=v
                    for k,v in kwargs.items():e[k]=v
                    for k,default in zip(names[-len(func.args.defaults):] if func.args.defaults else [],func.args.defaults):
                        if k not in e:e[k]=self.eval(default,self.env)
                    old=self.block;self.block=block;self.depth+=1
                    try:self.run_nodes(func.body,e)
                    except Returned as ret:return ret.value
                    except Guarded:return V()
                    finally:self.depth-=1;self.block=old
        except (ValueError,TypeError,IndexError,KeyError,OverflowError):return V()
        return V()
    def sink(self,n,q,args):
        if not args or not args[0].known or not isinstance(args[0].data,str):
            self.unknown+=1
            if q in ("renpy.file","renpy.open_file"):
                names={x.id for x in ast.walk(n.args[0]) if isinstance(x,ast.Name)} if n.args else set()
                for name in sorted(names):
                    later=self.definitions.get(name)
                    if later is not None and later[0]>self.block.priority:
                        self.issue("init-order","WARNING",n,f"Path variable {name} has a later init priority ({later[0]})",
                            "Initialize path variables before consuming files.","medium",{"definition":later[1:]})
            return V()
        path=args[0].data
        if not path or len(path)>4096 or "://" in path:return V()
        status,match=self.loader.lookup(path)
        if "\\" in path:
            self.issue("loader-separators","WARNING",n,f"{q} uses backslashes: {path!r}","Use forward slashes for loader paths.","medium")
        if status=="case" and self.s.platform=="windows":
            self.issue("loader-case-mismatch","WARNING",n,f"{q}: case-insensitive Windows match: {path!r} vs {match!r}","Use exact inventory casing.")
        exact=status=="exact" or (status=="case" and self.s.platform=="windows")
        if exact:
            self.resolved+=1
            if q in ("renpy.file","renpy.open_file","renpy.loadable") and len(self.evidence)<30:
                self.evidence.append({"file":self.block.file,"line":n.lineno,"api":q,"path":path,"result":"found"})
        elif status=="invalid":
            self.failed+=1;candidate=self.loader.candidate(path)
            severity="CRITICAL" if q in ("renpy.file","renpy.open_file","renpy.loader.load") and self.block.kind=="init" else "ERROR" if q not in ("renpy.loadable",) else "WARNING"
            self.issue("loader-path-invalid",severity,n,f"{q} receives non-logical path {path!r}",
                "Use the loader's logical relative path; do not generate ../ or absolute paths from physical search roots.",
                evidence={"api":q,"computed_path":path,"logical_candidate":candidate,"logical_candidate_exists":bool(candidate),"origins":list(args[0].origins),"init_priority":self.block.priority})
        elif status=="case":
            self.failed+=1
            self.issue("loader-case-mismatch","ERROR" if self.s.platform!="windows" else "WARNING",n,f"{q}: exact-case mismatch: {path!r} vs {match!r}","Use exact inventory casing.",evidence={"path":path,"match":match})
        elif q!="renpy.loadable":
            self.failed+=1
            sev="ERROR" if self.loader.inv.mode=="full" and self.report.complete and not self.loader.inv.has_unreadable_archives else "UNVERIFIED"
            self.issue("loader-reference",sev,n,f"{q}: asset not found in modeled loader: {path!r}","Verify base game/archives or add the missing asset.","medium" if sev=="ERROR" else "low",{"path":path,"origins":list(args[0].origins)})
        if q=="renpy.loadable":return V(exact)
        return V()
    def run_nodes(self,nodes,env):
        for n in nodes:
            self.tick()
            if isinstance(n,ast.Import):
                for a in n.names:
                    if a.name in ("os","posixpath","ntpath"):self.aliases[a.asname or a.name]=a.name
            elif isinstance(n,ast.ImportFrom):
                if n.module in ("os","os.path","posixpath","ntpath"):
                    for a in n.names:self.aliases[a.asname or a.name]=n.module+"."+a.name
            elif isinstance(n,ast.Assign):
                v=self.eval(n.value,env)
                for k in n.targets:self.bind(k,v,env)
            elif isinstance(n,ast.AnnAssign):self.bind(n.target,self.eval(n.value,env),env)
            elif isinstance(n,ast.AugAssign) and isinstance(n.op,ast.Add):
                old=self.eval(n.target,env);v=self.eval(n.value,env)
                if type(old.data)==str and type(v.data)==str and len(old.data)+len(v.data)<65536:self.bind(n.target,V(old.data+v.data,merge(old,v)),env)
            elif isinstance(n,ast.Expr):self.eval(n.value,env)
            elif isinstance(n,ast.If):
                v=self.eval(n.test,env)
                if v.known:self.run_nodes(n.body if v.data else n.orelse,env)
            elif isinstance(n,ast.For):
                if any(isinstance(x,(ast.Break,ast.Continue)) for x in ast.walk(n)):continue
                v=self.eval(n.iter,env)
                if v.known and type(v.data) in (tuple,list,set) and len(v.data)<=50000:
                    for k in v.data:
                        self.bind(n.target,V(k,v.origins),env);self.run_nodes(n.body,env)
                    self.run_nodes(n.orelse,env)
            elif isinstance(n,ast.With):
                for e in n.items:
                    v=self.eval(e.context_expr,env)
                    if e.optional_vars:self.bind(e.optional_vars,v,env)
                # Body is only symbolic; unknown resource object never read.
                self.run_nodes(n.body,env)
            elif isinstance(n,ast.FunctionDef):
                if env is self.env:self.funcs[n.name]=(n,self.block)
            elif isinstance(n,ast.Return):raise Returned(self.eval(n.value,env))
            elif isinstance(n,ast.Raise):raise Guarded()
            # Loops with unknown semantics, arbitrary object attributes, try/except,
            # comprehensions, imports and arbitrary calls are intentionally skipped.
    def run(self,blocks):
        for b in blocks:
            if b.kind not in ("init","image"):continue
            for n in ast.walk(b.tree):
                if isinstance(n,ast.Assign):
                    for k in n.targets:
                        if isinstance(k,ast.Name):self.definitions.setdefault(k.id,(b.priority,b.file,n.lineno))
        for b in blocks:
            if b.kind not in ("init","image"):continue
            self.block=b
            try:self.run_nodes(b.tree.body,self.env)
            except Guarded:pass
            except Returned:pass
        # Runtime operations are not simulated as state transitions. Only pure
        # loader calls with already-known global or literal inputs are checked.
        for b in blocks:
            if b.kind!="runtime":continue
            self.block=b
            for n in ast.walk(b.tree):
                if isinstance(n,ast.Call) and self.qname(n.func) in ("renpy.file","renpy.open_file","renpy.loadable"):
                    self.eval(n,dict(self.env))
        return {"scenario":self.s.name,"platform":self.s.platform,"resolved":self.resolved,"failed":self.failed,
                "unknown":self.unknown,"steps":self.steps,"examples":self.evidence}
