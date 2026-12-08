"""WPS ModWatch: opt-in, local release tracker and updater."""
import os, re, json, hashlib, shutil, tempfile, zipfile, stat, datetime, uuid, threading, queue, webbrowser
from pathlib import Path, PurePosixPath
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlparse, quote
import tkinter as tk
import providers, catalog, guard
from tkinter import ttk, filedialog, messagebox, simpledialog

NAME="WPS ModWatch"
MOD_EXT={".package",".ts4script"}
LIMIT=512*1024*1024
CATALOG="https://scarletsrealm.com/the-mod-list/"
REPO=re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
def linked(p):
    s=p.lstat()
    return p.is_symlink() or bool(getattr(s,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0))
def safe(root,rel):
    p=Path(rel)
    if p.is_absolute() or not p.parts or ".." in p.parts: raise ValueError("Unsafe relative path")
    cur=root
    for part in p.parts:
        cur=cur/part
        if (cur.exists() or cur.is_symlink()) and linked(cur): raise ValueError("Linked path: "+str(cur))
    return cur
def get_root(value):
    p=Path(value).expanduser()
    if not p.is_dir() or p.name.casefold()!="mods" or linked(p): raise ValueError("Select the actual Sims 4 Mods folder.")
    return p.resolve()
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()
def atomic_json(p,data):
    if p.is_symlink() or (p.exists() and linked(p)): raise ValueError("Unsafe configuration path")
    fd,tmp=tempfile.mkstemp(prefix=".modwatch-",dir=p.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(data,f,indent=2); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def config_path(root): return root.parent/".WPS-ModWatch.json"
def load(root):
    p=config_path(root)
    if not p.exists(): return []
    if linked(p): raise ValueError("Linked configuration")
    data=json.loads(p.read_text(encoding="utf-8"))
    if data.get("root")!=str(root): raise ValueError("Watchlist belongs to another folder")
    return data["mods"]
def save(root,mods): atomic_json(config_path(root),{"root":str(root),"mods":mods})
def inventory(root):
    result=[]
    for base,dirs,files in os.walk(root,followlinks=False):
        b=Path(base)
        dirs[:]=[d for d in dirs if not d.startswith(".") and not linked(b/d)]
        for f in files:
            p=b/f
            if p.suffix.lower() in MOD_EXT and p.is_file() and not linked(p): result.append(str(p.relative_to(root)))
    return sorted(result,key=str.casefold)
def version(s):
    m=re.fullmatch(r"[vV]?(\d+(?:\.\d+){0,5})",s.strip())
    if not m: return None
    parts=tuple(map(int,m.group(1).split(".")))
    return parts+(0,)*(6-len(parts))
def compare(installed,latest):
    a,b=version(installed),version(latest)
    if a is None or b is None: return "Same release" if installed==latest else "Version review"
    return "Update available" if b>a else "Up to date" if b==a else "Installed newer"
def trusted(url):
    p=urlparse(url)
    return p.scheme=="https" and not p.username and not p.password and p.port in (None,443) and (p.hostname in {"api.github.com","github.com","objects.githubusercontent.com","release-assets.githubusercontent.com","github-releases.githubusercontent.com"})
class Redirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not trusted(newurl): raise ValueError("Untrusted redirect")
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def fetch(url,output=None,max_bytes=LIMIT):
    if not trusted(url): raise ValueError("Untrusted download URL")
    req=Request(url,headers={"User-Agent":"WPS-ModWatch/0.1","Accept":"application/vnd.github+json" if "api.github.com" in url else "application/octet-stream"})
    with build_opener(Redirect()).open(req,timeout=30) as r:
        if not trusted(r.geturl()): raise ValueError("Untrusted response")
        if output is None:
            data=r.read(max_bytes+1)
            if len(data)>max_bytes: raise ValueError("Response too large")
            return data
        total=0
        with open(output,"xb") as f:
            while True:
                chunk=r.read(1024*1024)
                if not chunk: break
                total+=len(chunk)
                if total>max_bytes: raise ValueError("Download too large")
                f.write(chunk)
def inspect_release(repo,asset_query,release):
    if not REPO.fullmatch(repo) or release.get("draft") or release.get("prerelease"): raise ValueError("Invalid or nonstable release")
    assets=[a for a in release.get("assets",[]) if re.fullmatch(asset_query,a.get("name",""),re.I)]
    if len(assets)!=1: return {"tag":release["tag_name"],"reason":"Asset missing or ambiguous"}
    a=assets[0]
    url=a.get("browser_download_url","")
    parsed=urlparse(url)
    if parsed.hostname!="github.com" or not trusted(url) or not parsed.path.casefold().startswith("/"+repo.casefold()+"/releases/download/"):
        raise ValueError("Release asset belongs to a different repository")
    digest=a.get("digest") or ""
    if not re.fullmatch(r"sha256:[0-9a-fA-F]{64}",digest): return {"tag":release["tag_name"],"reason":"Publisher asset has no SHA-256"}
    if Path(a["name"]).suffix.lower() not in MOD_EXT|{".zip"}: return {"tag":release["tag_name"],"reason":"Unsupported asset format"}
    return {"tag":release["tag_name"],"url":url,"sha":digest.split(":")[1].lower(),"asset":a["name"]}
def latest(mod,key=""):
    if mod.get("provider")=="curseforge":return providers.curseforge_latest(mod,key)
    if mod.get("provider")=="manifest":return providers.manifest_latest(mod)
    repo=mod.get("repo","")
    if not repo: return {"tag":"","reason":"Manual source"}
    if not REPO.fullmatch(repo): raise ValueError("Repository must be owner/name")
    data=json.loads(fetch("https://api.github.com/repos/"+repo+"/releases/latest",max_bytes=4*1024*1024))
    return inspect_release(repo,mod["asset"],data)
def validate_mod_file(p,suffix):
    if suffix==".package":
        with p.open("rb") as f:
            if f.read(4)!=b"DBPF": raise ValueError("Invalid package header")
    elif suffix==".ts4script":
        if not zipfile.is_zipfile(p): raise ValueError("Invalid script archive")
def stage(asset,asset_name,files,tmp):
    targets={}
    for rel in files:
        n=Path(rel).name.casefold()
        if n in targets: raise ValueError("Duplicate tracked filenames")
        targets[n]=rel
    result={}
    if Path(asset_name).suffix.lower() in MOD_EXT:
        if len(files)!=1 or Path(asset_name).suffix.lower()!=Path(files[0]).suffix.lower():
            raise ValueError("Single-file update doesn't match tracked files")
        validate_mod_file(asset,Path(files[0]).suffix.lower())
        return {files[0]:asset}
    with zipfile.ZipFile(asset) as z:
        total=0
        for i in z.infolist():
            name=i.filename.replace("\\","/")
            path=PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or ":" in name or stat.S_ISLNK(i.external_attr>>16): raise ValueError("Unsafe archive member")
            if i.is_dir() or "__MACOSX" in path.parts or path.name.startswith("._"): continue
            suffix=path.suffix.lower()
            if suffix not in MOD_EXT:
                if suffix in {".txt",".md",".pdf",".png",".jpg",".jpeg"} or path.name.lower() in {"license","readme"}: continue
                raise ValueError("Archive contains unsupported file: "+path.name)
            key=path.name.casefold()
            if key not in targets or targets[key] in result: raise ValueError("New, renamed or duplicate mod component: "+path.name)
            total+=i.file_size
            if total>LIMIT: raise ValueError("Expanded archive too large")
            dst=tmp/("component-"+str(len(result)))
            with z.open(i) as src,dst.open("xb") as out: shutil.copyfileobj(src,out)
            validate_mod_file(dst,suffix); result[targets[key]]=dst
    if set(result)!=set(files): raise ValueError("Release does not include every tracked mod component")
    return result
def install_state(root,mod):
    for rel,h in mod["hashes"].items():
        p=safe(root,rel)
        if not p.is_file() or sha(p)!=h: return False
    return True
def backup_base(root):
    p=root.parent/"WPS-ModWatch-Backups"
    if (p.exists() or p.is_symlink()) and linked(p): raise ValueError("Linked backup directory")
    return p
def replace_from(src,dst):
    fd,tmp=tempfile.mkstemp(prefix=".modwatch-",dir=dst.parent)
    os.close(fd)
    try:
        shutil.copy2(src,tmp)
        os.replace(tmp,dst)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def restore_transaction(root,folder,manifest):
    if manifest["root"]!=str(root): raise ValueError("Backup belongs to another Mods folder")
    # Preflight everything; refuse to overwrite changed files.
    for e in manifest["files"]:
        current=safe(root,e["rel"]); backup=safe(folder,e["backup"])
        if not current.is_file() or not backup.is_file() or sha(backup)!=e["old"]: raise ValueError("Missing or damaged backup/file")
        if sha(current) not in {e["old"],e["new"]}: raise ValueError("File changed since update: "+e["rel"])
    for e in manifest["files"]:
        current=safe(root,e["rel"])
        if sha(current)==e["new"]: replace_from(safe(folder,e["backup"]),current)
    manifest["state"]="rolled_back"; atomic_json(folder/"transaction.json",manifest)
def install(root,mod,release,fetcher=fetch):
    if compare(mod["version"],release["tag"])!="Update available": raise ValueError("Cannot safely compare release versions")
    if not (release.get("sha") or release.get("checksum")) or not release.get("url"): raise ValueError("No verified downloadable asset")
    if not install_state(root,mod): raise ValueError("Tracked file changed or moved; review and re-register")
    base=backup_base(root); base.mkdir(exist_ok=True)
    folder=base/(datetime.datetime.now().strftime("%Y%m%d-%H%M%S-")+uuid.uuid4().hex[:8]); folder.mkdir()
    with tempfile.TemporaryDirectory() as work:
        tmp=Path(work); asset=tmp/"download"
        if fetcher is fetch:providers.download(release,asset,fetch)
        else:fetcher(release["url"],asset)
        expected=release.get("sha") or release.get("checksum")
        if providers.checksum(asset,release.get("algorithm","sha256"))!=expected: raise ValueError("Download checksum mismatch")
        staged=stage(asset,release["asset"],list(mod["hashes"]),tmp)
        if not install_state(root,mod): raise ValueError("Files changed during download")
        entries=[]
        for n,(rel,source) in enumerate(staged.items()):
            orig=safe(root,rel); backup=folder/("original-"+str(n))
            shutil.copy2(orig,backup)
            old=mod["hashes"][rel]
            if sha(backup)!=old: raise ValueError("Backup verification failed")
            entries.append({"rel":rel,"backup":backup.name,"old":old,"new":sha(source)})
        manifest={"root":str(root),"id":mod["id"],"name":mod["name"],"before":mod["version"],"after":release["tag"],"state":"prepared","files":entries}
        atomic_json(folder/"transaction.json",manifest)
        try:
            for e in entries:
                dest=safe(root,e["rel"])
                if sha(dest)!=e["old"]: raise ValueError("File changed before replacement")
                replace_from(staged[e["rel"]],dest)
                if sha(dest)!=e["new"]: raise ValueError("Replacement verification failed")
            manifest["state"]="complete"; atomic_json(folder/"transaction.json",manifest)
        except Exception:
            restore_transaction(root,folder,manifest); raise
    mod["version"]=release["tag"]; mod["hashes"]={e["rel"]:e["new"] for e in entries}
    return folder
def backups(root):
    base=backup_base(root)
    if not base.exists(): return []
    return sorted([p for p in base.iterdir() if p.is_dir() and not linked(p) and (p/"transaction.json").is_file()],reverse=True)
def undo(root,mod,folder):
    p=safe(folder,"transaction.json"); m=json.loads(p.read_text(encoding="utf-8"))
    if m["id"]!=mod["id"] or m["state"] not in {"prepared","complete"}: raise ValueError("Invalid backup selection")
    if mod["version"] not in {m["before"],m["after"]}: raise ValueError("Undo more recent updates first")
    restore_transaction(root,folder,m)
    mod["version"]=m["before"]; mod["hashes"]={e["rel"]:e["old"] for e in m["files"]}
def default_folder():
    h=Path.home(); options=[h/"Documents/Electronic Arts/The Sims 4/Mods",h/"OneDrive/Documents/Electronic Arts/The Sims 4/Mods"]
    return str(next((p for p in options if p.is_dir()),options[0]))

class App:
    def __init__(self,w,embedded=False):
        self.w=w; self.root=None; self.mods=[]; self.releases={}; self.statuses={}; self.q=queue.Queue(); self.busy=False
        if not embedded: w.title(NAME+"  •  Sims 4 update center"); w.geometry("1080x700"); w.minsize(800,550)
        style=ttk.Style(); style.theme_use("clam")
        style.configure("TFrame",background="#111827"); style.configure("TLabel",background="#111827",foreground="#e5e7eb",font=("Helvetica",11))
        style.configure("TButton",padding=(10,8),background="#334155",foreground="white"); style.configure("Accent.TButton",background="#0f766e")
        style.configure("Treeview",background="#1e293b",fieldbackground="#1e293b",foreground="#e5e7eb",rowheight=30)
        style.configure("Treeview.Heading",background="#334155",foreground="white")
        style.map("Treeview",background=[("selected","#0f766e")]); w.configure(bg="#111827")
        outer=ttk.Frame(w,padding=20); outer.pack(fill="both",expand=True)
        ttk.Label(outer,text="WPS / MODWATCH",foreground="#5eead4",font=("Helvetica",11,"bold")).pack(anchor="w")
        ttk.Label(outer,text="Keep your mods up to date.",font=("Helvetica",23,"bold")).pack(anchor="w",pady=(6,3))
        ttk.Label(outer,text="Track releases • Verify downloads • Back up before replacing",foreground="#9ca3af").pack(anchor="w",pady=(0,15))
        row=ttk.Frame(outer); row.pack(fill="x")
        self.path=tk.StringVar(value=default_folder()); self.entry=ttk.Entry(row,textvariable=self.path); self.entry.pack(side="left",fill="x",expand=True,ipady=5)
        self.buttons=[]
        def button(parent,text,cmd,accent=False):
            b=ttk.Button(parent,text=text,command=cmd,style="Accent.TButton" if accent else "TButton"); b.pack(side="left",padx=4); self.buttons.append(b); return b
        button(row,"Browse",self.browse); button(row,"Scan Mods",self.scan,True)
        self.summary=tk.StringVar(value="Select your Mods folder."); ttk.Label(outer,textvariable=self.summary,foreground="#5eead4").pack(anchor="w",pady=10)
        bar=ttk.Frame(outer); bar.pack(fill="x",pady=5)
        button(bar,"Register mod",self.register); button(bar,"Import catalog",self.import_catalog); button(bar,"Check updates",self.check,True); button(bar,"Update selected",self.update_one); button(bar,"Check & auto-update opted-in",self.auto,True)
        cols=("name","installed","latest","status","auto","compatibility")
        self.tree=ttk.Treeview(outer,columns=cols,show="headings",selectmode="browse")
        for c,title,width in zip(cols,["Mod / file","Installed","Latest","Update status","Auto","Game compatibility"],[300,100,100,190,70,160]):
            self.tree.heading(c,text=title); self.tree.column(c,width=width,minwidth=65)
        self.tree.pack(fill="both",expand=True,pady=8); self.tree.tag_configure("available",foreground="#5eead4")
        row=ttk.Frame(outer); row.pack(fill="x")
        button(row,"Forget tracking",self.forget); button(row,"Install local update",self.local_update); button(row,"Toggle auto-update",self.toggle); button(row,"Open creator page",self.open_source); button(row,"Restore backup",self.restore); button(row,"Compatibility list",lambda:webbrowser.open(CATALOG))
        row2=ttk.Frame(outer); row2.pack(fill="x",pady=4)
        button(row2,"CurseForge API key",self.set_key); button(row2,"Set compatibility",self.set_compat); button(row2,"Import patch status CSV",self.import_status)
        self.note=tk.StringVar(value="Updates are not a guarantee of compatibility. Close the game before installing.")
        ttk.Label(outer,textvariable=self.note,wraplength=950).pack(anchor="w",pady=8)
        self.path.trace_add("write",lambda *_:self.clear())
        if not embedded:w.protocol("WM_DELETE_WINDOW",self.close)
        self.cf_key=os.environ.get("CURSEFORGE_API_KEY",""); w.after(100,self.poll)
    def close(self):
        if self.busy: messagebox.showinfo(NAME,"Wait for the operation to finish.")
        else: self.w.destroy()
    def clear(self):
        if not self.busy:
            self.root=None; self.mods=[]; self.releases={}; self.statuses={}; self.tree.delete(*self.tree.get_children())
    def browse(self):
        path=filedialog.askdirectory()
        if path:self.path.set(path)
    def scan(self):
        try:
            self.root=get_root(self.path.get()); self.mods=load(self.root); self.releases={}; self.statuses={}; self.render()
        except Exception as e: messagebox.showerror(NAME,str(e))
    def render(self):
        self.tree.delete(*self.tree.get_children()); tracked=set()
        for mod in self.mods:
            tracked.update(mod["hashes"]); r=self.releases.get(mod["id"],{}); s=self.statuses.get(mod["id"],"Not checked")
            self.tree.insert("","end",iid=mod["id"],values=(mod["name"],mod["version"],r.get("tag","—"),s,"On" if mod["auto"] else "Off",catalog.compatibility(mod,catalog.patch(self.root))),tags=("available" if s=="Update available" else "",))
        untracked=[f for f in inventory(self.root) if f not in tracked]
        for i,f in enumerate(untracked): self.tree.insert("","end",iid="unknown"+str(i),values=(f,"—","—","Unrecognized","—","Unknown"))
        self.summary.set(f"Game patch: {catalog.patch(self.root)}   •   {len(self.mods)} tracked mods   •   {len(untracked)} unrecognized files   •   {sum(x=='Update available' for x in self.statuses.values())} updates available")
    def selected(self):
        ids=self.tree.selection()
        return next((m for m in self.mods if ids and m["id"]==ids[0]),None)
    def register(self):
        if not self.root: self.scan()
        if not self.root:return
        files=filedialog.askopenfilenames(initialdir=self.root,title="Select ALL package/script files for one mod",filetypes=[("Sims mods","*.package *.ts4script"),("All files","*")])
        if not files:return
        try:
            rels=[]
            for f in files:
                p=Path(f)
                rel=str(p.relative_to(self.root)); safe(self.root,rel)
                if p.suffix.lower() not in MOD_EXT or any(rel.casefold() in {x.casefold() for x in m["hashes"]} for m in self.mods): raise ValueError("Unsupported or already tracked file")
                rels.append(rel)
            if messagebox.askyesno(NAME,"Register these files as one mod? Include every companion .package and .ts4script file."):
                name=simpledialog.askstring(NAME,"Mod name",initialvalue=Path(rels[0]).stem)
                if not name:return
                source=simpledialog.askstring(NAME,"Source: github / curseforge / manifest / manual",initialvalue="github")
                if source is None:return
                source=source.strip().lower()
                if source not in {"github","curseforge","manifest","manual"}:raise ValueError("Unknown source")
                ver=simpledialog.askstring(NAME,"Installed CurseForge file ID" if source=="curseforge" else "Installed version (e.g. 1.2.0)")
                if not ver:return
                m={"id":uuid.uuid4().hex,"name":name,"version":ver,"repo":"","asset":"","url":"","auto":False,"provider":source,"hashes":{r:sha(safe(self.root,r)) for r in rels}}
                if source=="github":
                    repo=simpledialog.askstring(NAME,"Official GitHub owner/repository")
                    if not repo or not REPO.fullmatch(repo):raise ValueError("Use owner/repository")
                    m.update(repo=repo,url="https://github.com/"+repo+"/releases")
                elif source=="curseforge":
                    project=simpledialog.askstring(NAME,"CurseForge project ID")
                    if not project or not project.isdigit() or not ver.isdigit():raise ValueError("Project and file IDs must be numeric")
                    m.update(project=project)
                    m["url"]=simpledialog.askstring(NAME,"Official CurseForge project URL") or ""
                elif source=="manifest":
                    m["manifest"]=simpledialog.askstring(NAME,"Creator HTTPS manifest URL") or ""
                    m["manifest_id"]=simpledialog.askstring(NAME,"Creator manifest mod ID") or ""
                    m["url"]=m["manifest"]
                    if not providers.https_url(m["manifest"]) or not m["manifest_id"]:raise ValueError("Manifest and ID required")
                else:
                    m["url"]=simpledialog.askstring(NAME,"Official creator page (Patreon, Mod The Sims, TSR, SimFileShare, independent)") or ""
                    m["provider_label"]=providers.source_type(m["url"])
                if source in {"github","curseforge"}:
                    pattern=simpledialog.askstring(NAME,"Asset name regex, e.g. Mod-v[0-9.]+[.]zip")
                    if not pattern:return
                    re.compile(pattern);m["asset"]=pattern
                if m["url"] and not providers.https_url(m["url"]):raise ValueError("Use HTTPS")
                self.mods.append(m)
                save(self.root,self.mods); self.render()
        except Exception as e: messagebox.showerror(NAME,str(e))
    def set_key(self):
        key=simpledialog.askstring(NAME,"Enter an authorized CurseForge API key (session only; not saved)",show="*")
        if key is not None:self.cf_key=key.strip()
    def set_compat(self):
        m=self.selected()
        if not m:return
        game=catalog.patch(self.root)
        if game=="Unknown":messagebox.showerror(NAME,"GameVersion.txt is missing or unreadable.");return
        value=simpledialog.askstring(NAME,f"Status for game {game}: compatible / broken / obsolete / updated / unknown")
        if value is None:return
        value=value.lower().strip()
        if value not in catalog.STATUSES:messagebox.showerror(NAME,"Invalid status");return
        m["compatibility"]={"patch":game,"status":value,"source":"Player-reviewed status","version":m.get("version")}
        save(self.root,self.mods);self.render()
    def import_status(self):
        if not self.root:return
        f=filedialog.askopenfilename(filetypes=[("CSV","*.csv")])
        if not f:return
        try:
            n=catalog.import_compatibility(self.mods,f,catalog.patch(self.root));save(self.root,self.mods);self.render();messagebox.showinfo(NAME,f"Imported {n} matching patch statuses.")
        except Exception as e:messagebox.showerror(NAME,str(e))
    def import_catalog(self):
        if not self.root:self.scan()
        if not self.root:return
        f=filedialog.askopenfilename(filetypes=[("JSON catalog","*.json")])
        if not f:return
        try:
            entries=json.loads(Path(f).read_text(encoding="utf-8"))["mods"]
            found=catalog.match_catalog(self.root,inventory(self.root),entries,sha,{r for m in self.mods for r in m["hashes"]})
            if not found:messagebox.showinfo(NAME,"No exact known fingerprints found.");return
            if not messagebox.askyesno(NAME,"Register exact matches? Verify the catalog is from a source you trust. Auto-update stays OFF.\n\n"+"\n".join(e["name"] for e,_ in found[:20])):return
            for e,paths in found:
                m={k:e[k] for k in ("name","version","provider","repo","project","asset","url","manifest","manifest_id") if k in e}
                m.update(id=uuid.uuid4().hex,hashes=paths,auto=False)
                m.setdefault("repo","");m.setdefault("asset","");m.setdefault("url","");m.setdefault("provider","manual")
                if m["url"] and not providers.https_url(m["url"]):continue
                self.mods.append(m)
            save(self.root,self.mods);self.render()
        except Exception as e:messagebox.showerror(NAME,str(e))
    def local_update(self):
        m=self.selected()
        if not m:return
        file=filedialog.askopenfilename(filetypes=[("Mod archive or component","*.zip *.package *.ts4script"),("All files","*")])
        if not file:return
        v=simpledialog.askstring(NAME,"New release version / CurseForge file ID")
        if not v:return
        if not self.confirm():return
        source=Path(file)
        def run():
            r={"tag":v,"url":"local-approved-file","asset":source.name,"sha":sha(source)}
            guard.require_closed(); install(self.root,m,r,lambda _,dst:shutil.copyfile(source,dst));save(self.root,self.mods);self.statuses[m["id"]]="Updated"
            return "Local update installed; original files backed up. File integrity checked, publisher authenticity not verified."
        self.launch(run)
    def forget(self):
        m=self.selected()
        if m and messagebox.askyesno(NAME,"Remove this entry from the watchlist? The actual mod files and backups will stay in place."):
            self.mods.remove(m); self.releases.pop(m["id"],None); self.statuses.pop(m["id"],None); save(self.root,self.mods); self.render()
    def toggle(self):
        mod=self.selected()
        if not mod:return
        if not mod["repo"] and mod.get("provider") not in {"curseforge","manifest"}:messagebox.showinfo(NAME,"Manual sources cannot auto-update."); return
        if not mod["auto"] and not messagebox.askyesno(NAME,"Opt into automatic replacement for this creator? Verify the repository is official. Auto-update does not guarantee game compatibility."):return
        mod["auto"]=not mod["auto"]; save(self.root,self.mods); self.render()
    def open_source(self):
        mod=self.selected()
        if mod and mod["url"]: webbrowser.open(mod["url"])
    def launch(self,fn):
        if self.busy or not self.root:return
        self.busy=True; self.entry.configure(state="disabled")
        for b in self.buttons:b.configure(state="disabled")
        self.note.set("Working…")
        def worker():
            try: self.q.put(("done",fn()))
            except Exception as e:self.q.put(("error",str(e)))
        threading.Thread(target=worker,daemon=True).start()
    def checks(self,auto=False):
        n=0; errors=[]
        for m in self.mods:
            k=m["id"]; self.q.put(("progress","Checking "+m["name"]))
            try:
                if not install_state(self.root,m):
                    self.statuses[k]="Files changed/moved"; continue
                r=latest(m,self.cf_key); self.releases[k]=r
                status=compare(m["version"],r["tag"]) if r["tag"] else "Manual review"
                if status=="Update available" and not (r.get("sha") or r.get("checksum")): status="Manual update"
                comp=catalog.compatibility(m,catalog.patch(self.root))
                if comp in {"Broken","Obsolete"}:status=comp+" – review"
                if status=="Update available" and r.get("game_versions") and catalog.patch(self.root) not in r["game_versions"]:status="Patch match unknown – review"
                self.statuses[k]=status
                if auto and m["auto"] and status=="Update available":
                    guard.require_closed(); install(self.root,m,r); save(self.root,self.mods); self.statuses[k]="Updated"; n+=1
            except Exception as e:
                self.statuses[k]="Check/update error"; errors.append(m["name"]+": "+str(e))
        return f"Check complete. {n} updated. {len(errors)} error(s)."+("\n"+"\n".join(errors[:5]) if errors else "")
    def check(self):
        if not self.root:self.scan()
        self.launch(self.checks)
    def confirm(self):
        try:guard.require_closed()
        except Exception as e:messagebox.showerror(NAME,str(e));return False
        return messagebox.askyesno(NAME,"The Sims 4 must be closed. Have you backed up your saves, and are you ready to replace files from the registered creator sources?")
    def auto(self):
        if self.root and self.confirm():self.launch(lambda:self.checks(True))
    def update_one(self):
        m=self.selected()
        if not m:return
        if self.statuses.get(m["id"])!="Update available":messagebox.showinfo(NAME,"Check updates first. Only verified matching newer releases can be installed.");return
        if self.confirm():
            def run():
                guard.require_closed()
                fresh=latest(m,self.cf_key)
                if fresh!=self.releases[m["id"]]:raise ValueError("Release changed since check; check again.")
                if catalog.compatibility(m,catalog.patch(self.root)) in {"Broken","Obsolete"}:raise ValueError("Reported broken or obsolete; manual review required.")
                if fresh.get("game_versions") and catalog.patch(self.root) not in fresh["game_versions"]:raise ValueError("Game patch match unknown; manual review required.")
                install(self.root,m,fresh);save(self.root,self.mods); self.statuses[m["id"]]="Updated"; return "Updated "+m["name"]+"; backup saved."
            self.launch(run)
    def restore(self):
        m=self.selected()
        if not self.root or not m:return
        choices=[]
        for f in backups(self.root):
            data=json.loads(safe(f,"transaction.json").read_text(encoding="utf-8"))
            if data["id"]==m["id"] and data["state"] in {"prepared","complete"}:choices.append((f,data))
        if not choices:messagebox.showinfo(NAME,"No backup available for this mod.");return
        f,data=choices[0]
        if not messagebox.askyesno(NAME,f"Restore {m['name']} to {data['before']}? Close the game first."):return
        def run():
            guard.require_closed(); undo(self.root,m,f);save(self.root,self.mods);self.statuses[m["id"]]="Restored";return "Restored "+m["name"]
        self.launch(run)
    def poll(self):
        try:
            while True:
                kind,msg=self.q.get_nowait()
                if kind=="progress":self.note.set(msg);continue
                self.busy=False; self.entry.configure(state="normal")
                for b in self.buttons:b.configure(state="normal")
                self.render(); self.note.set(msg)
                if kind=="error":messagebox.showerror(NAME,msg)
        except queue.Empty:pass
        self.w.after(100,self.poll)
if __name__=="__main__":
    w=tk.Tk(); App(w); w.mainloop()
