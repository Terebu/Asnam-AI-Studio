"""Synthetic loader environments; never access these paths on the host."""
from dataclasses import dataclass
from pathlib import PurePosixPath
import ntpath,posixpath,re,uuid

@dataclass(frozen=True)
class Scenario:
    name:str
    platform:str
    gamedir:str
    searchroot:str
    prefix:str
    archived:bool=False
    @property
    def path(self):return ntpath if self.platform=="windows" else posixpath
    @property
    def cwd(self):return self.path.dirname(self.gamedir)

def scenarios(inv,targets):
    mod=inv.mod_name if inv.mode=="mod" else ""
    mod=re.sub(r"[/\\:]","_",mod) or ""
    wm=("mods/"+mod+"/") if mod else ""
    mm=(mod+"/") if mod else ""
    uid1=str(uuid.uuid5(uuid.NAMESPACE_URL,"amcc.ios.bundle")).upper()
    uid2=str(uuid.uuid5(uuid.NAMESPACE_URL,"amcc.ios.data")).upper()
    uid3=str(uuid.uuid5(uuid.NAMESPACE_URL,"amcc.ios.data.changed")).upper()
    s=[
        Scenario("Windows normal","windows",r"C:\Games\RenpyGame\game",r"C:\Games\RenpyGame\game",wm),
        Scenario("Windows portable D","windows",r"D:\VisualNovels\Game\game",r"D:\VisualNovels\Game\game",wm),
        Scenario("Windows alternative drive searchpath","windows",r"C:\Games\RenpyGame\game",r"D:\Mods\game",wm),
        Scenario("Android internal","android","/data/user/0/org.asnam.game/files/game","/data/user/0/org.asnam.game/files/game",mm),
        Scenario("Android external searchpath","android","/data/user/0/org.asnam.game/files/game","/storage/emulated/0/Android/data/org.asnam.game/files/game",mm),
        Scenario("Android archive","android","/data/user/0/org.asnam.game/files/game","/data/user/0/org.asnam.game/files/game",mm,True),
        Scenario("iOS Documents container","ios",f"/private/var/containers/Bundle/Application/{uid1}/Game.app/game",f"/private/var/mobile/Containers/Data/Application/{uid2}/Documents/game",mm),
        Scenario("iOS changed container UUID","ios",f"/private/var/containers/Bundle/Application/{uid1}/Game.app/game",f"/private/var/mobile/Containers/Data/Application/{uid3}/Documents/game",mm),
        Scenario("iOS archive","ios",f"/private/var/containers/Bundle/Application/{uid1}/Game.app/game",f"/private/var/mobile/Containers/Data/Application/{uid2}/Documents/game",mm,True),
    ]
    return [x for x in s if x.platform in targets]

class Loader:
    def __init__(self, inv, scenario, base=None):
        self.inv=inv;self.scenario=scenario;self.base=base
        self.names={scenario.prefix+e.logical:e for e in inv.entries}
        self.base_names=set(base.by_name) if base else set()
        self.folded={n.casefold():n for n in self.names}
    def listdirfiles(self):
        # Ren'Py loader returns (physical search directory, logical file name);
        # archive entries are represented by directory=None.
        return [(None if self.scenario.archived or e.archived else self.scenario.searchroot,n)
                for n,e in self.names.items()]
    def lookup(self,path):
        n=path.replace("\\","/")
        if n.startswith("/") or re.match(r"^[A-Za-z]:",n) or ".." in n.split("/"):
            return "invalid",None
        if n in self.names or n in self.base_names:return "exact",n
        if n.casefold() in self.folded:return "case",self.folded[n.casefold()]
        return "missing",None
    def candidate(self,path):
        n=path.replace("\\","/")
        # Derive a likely logical target only from actual inventory names.
        exact=[k for k in self.names if n.endswith("/"+k) or n==k]
        if len(exact)==1:return exact[0]
        if len(exact)>1:return max(exact,key=len)
        return None
