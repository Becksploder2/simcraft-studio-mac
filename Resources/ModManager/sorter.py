"""WPS SimSort – local Sims 4 Mods organizer."""
import os, re, json, stat, hashlib, datetime, threading, queue, uuid
from pathlib import Path
from dataclasses import dataclass
import tkinter as tk
import guard
from tkinter import ttk, filedialog, messagebox

APP = "WPS SimSort"
CATEGORIES = {
    "CAS - Hair": r"hair|hairstyle|braids?|ponytail|bangs|locs|wig|updo|dreads",
    "CAS - Clothing": r"clothes|clothing|shirts?|tshirts?|tops?|blouse|pants|jeans|skirts?|dress(?:es)?|outfits?|hoodie|jacket|sweater|shorts|swimwear|sleepwear|lingerie|bodysuit|uniform",
    "CAS - Shoes": r"shoes?|sneakers?|boots?|heels?|sandals?|footwear",
    "CAS - Accessories": r"accessor(?:y|ies)|glasses|earrings?|necklace|bracelet|rings?|piercings?|hats?|socks|tights|jewelry|jewellery|headband|watch",
    "CAS - Makeup": r"makeup|lipstick|lipgloss|eyeshadow|eyeliner|blush|mascara|lashes|cosmetics|highlighter",
    "CAS - Skin and Details": r"skin(?:blend|tone|details?)?|freckles|moles|birthmark|tattoos?|scars?|overlay|complexion|eyebrows?|brows",
    "CAS - Eyes and Teeth": r"eyes?|contacts?|teeth|braces|dentures",
    "CAS - Nails": r"nails?|manicure|pedicure",
    "CAS - Presets and Sliders": r"presets?|sliders?",
    "Build and Buy - Furniture": r"furniture|sofa|couch|chair|table|desk|bed|dresser|shelf|sofas|bookshelf|counter|cabinet|nightstand|crib",
    "Build and Buy - Decor": r"decor(?:ation)?|rug|curtain|painting|wallart|poster|plants?|vase|clutter|mirror|lamp|lighting|sculpture",
    "Build and Buy - Architecture": r"wallpaper|flooring|tiles?|windows?|doors?|roofs?|stairs?|fence|wallcovering|foundation|columns?|archway",
    "Build and Buy - Appliances": r"appliance|fridge|refrigerator|oven|stove|microwave|washer|dryer|dishwasher|toilet|shower|bathtub|sink",
    "Mods - Gameplay": r"gameplay|autonomy|tuning|overhaul|trait|aspiration|careers?|interaction|buff|lottrait",
    "Mods - UI": r"ui cheats|ui|interface|cas background|loading screen|main menu",
    "Mods - Poses and Animations": r"poses?|animations?|posepack",
    "CC - Pets": r"pets?|cat collar|dog collar|pet bed",
}
JOURNAL_DIR = ".WPS-SimSort"
UNKNOWN = "Needs review"
KEEP = "Protected"
def words(s):
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
def matched(s):
    w=words(s)
    return [c for c, pattern in CATEGORIES.items() if re.search(r"\b(?:"+pattern+r")\b", w)]
def guess(rel):
    # Existing explicitly named categories win; otherwise avoid ambiguous matches.
    for parent in reversed(rel.parts[:-1]):
        if parent in CATEGORIES: return parent, "Existing category"
    if re.search(r"\b(merged|merge|collection|bundle|all in one|aio|default replacement|override|dependencies|dependency|required|core|library)\b", words(rel.stem)):
        return UNKNOWN, "Possible bundle, replacement or dependency"
    hits = matched(rel.stem)
    if len(hits)==1: return hits[0], "Filename keyword"
    if len(hits)>1: return UNKNOWN, "Multiple category matches"
    for parent in reversed(rel.parts[:-1]):
        hits = matched(parent)
        if len(hits)==1: return hits[0], "Folder keyword"
        if len(hits)>1: return UNKNOWN, "Ambiguous folder name"
    return UNKNOWN, "No clear category"

def unsafe(p):
    st=p.lstat()
    return p.is_symlink() or bool(getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0))
def safe_path(root, rel):
    p=Path(rel)
    if p.is_absolute() or not p.parts or ".." in p.parts: raise ValueError("Unsafe path")
    cur=root
    for part in p.parts:
        cur=cur/part
        if cur.exists() or cur.is_symlink():
            if unsafe(cur): raise ValueError("Linked or redirected path: "+str(cur))
    return cur
def signature(p):
    s=p.stat()
    return (s.st_size,s.st_mtime_ns)
def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()
@dataclass
class Item:
    rel: Path
    category: str
    reason: str
    size: int
    stamp: int
    destination: str = ""
    status: str = ""

def scan(root):
    files=[]; scripts=[]; warnings=[]
    def onerror(e): warnings.append(str(e))
    for base, dirs, names in os.walk(root, followlinks=False, onerror=onerror):
        b=Path(base)
        good=[]
        for d in dirs:
            try:
                if d!=JOURNAL_DIR and not d.startswith(".") and not unsafe(b/d): good.append(d)
            except OSError as e: warnings.append(str(e))
        dirs[:]=good
        for name in names:
            p=b/name
            if p.suffix.lower() not in (".package",".ts4script"): continue
            try:
                if unsafe(p) or not p.is_file(): continue
                rel=p.relative_to(root); files.append((rel,signature(p)))
                if p.suffix.lower()==".ts4script": scripts.append(rel)
            except OSError as e: warnings.append(str(e))
    # Preserve the entire top-level folder of a script mod, even nested companions.
    protected={s.parts[0].casefold() for s in scripts if len(s.parts)>1}
    roots=[words(s.stem) for s in scripts if len(s.parts)==1]
    rows=[]
    tracked=set()
    watch=root.parent/".WPS-ModWatch.json"
    if watch.is_file():
        try:
            if unsafe(watch):raise ValueError("Linked watchlist")
            data=json.loads(watch.read_text(encoding="utf-8"))
            if data.get("root")==str(root):
                tracked={str(Path(path)).casefold() for mod in data["mods"] for path in mod["hashes"]}
        except (ValueError,OSError,KeyError,TypeError) as e:warnings.append("Cannot verify ModWatch registry: "+str(e))
    for rel,(size,stamp) in files:
        if str(rel).casefold() in tracked: c,r=KEEP,"Tracked by ModWatch; keep registered components together"
        elif rel.suffix.lower()==".ts4script": c,r=KEEP,"Script mod – location unchanged"
        elif len(rel.parts)>1 and rel.parts[0].casefold() in protected: c,r=KEEP,"Folder contains a script mod"
        elif roots and len(rel.parts)==1: c,r=KEEP,"Root contains script mods; possible companion package"
        else: c,r=guess(rel)
        rows.append(Item(rel,c,r,size,stamp))
    return sorted(rows,key=lambda x:(x.category.casefold(),x.rel.name.casefold(),str(x.rel).casefold())),warnings

def plan(root, rows, alphabet):
    reserved=set()
    script_folders={r.rel.parts[0].casefold() for r in rows if r.rel.suffix.lower()==".ts4script" and len(r.rel.parts)>1}
    # Case-folded collision detection also on case-sensitive filesystems.
    existing={}
    for it in rows:
        existing[str(it.rel).casefold()]=it.rel
    for it in rows:
        it.destination=""; it.status=""
        if it.category not in CATEGORIES:
            it.status="Leave in place"; continue
        letter=it.rel.stem.lstrip(" [_-")[:1].upper()
        if not re.fullmatch("[A-Z]",letter): letter="0-9 and Other"
        dest=Path(it.category,*([letter] if alphabet else []),it.rel.name)
        if dest==it.rel: it.status="Already sorted"; continue
        it.destination=str(dest); key=str(dest).casefold()
        if dest.parts[0].casefold() in script_folders:
            it.status="Protected destination – skipped"; continue
        try:
            dp=safe_path(root,dest)
            if (dp.exists() or dp.is_symlink() or key in existing or key in reserved
              or (dp.parent.exists() and any(x.name.casefold()==dp.name.casefold() for x in dp.parent.iterdir()))):
                it.status="Name collision – skipped"; continue
        except (OSError,ValueError) as e: it.status="Unsafe destination – skipped"; continue
        reserved.add(key); it.status="Ready"
    return rows

def journal_path(root): return safe_path(root,Path(JOURNAL_DIR))
def record(path, data):
    with path.open("a",encoding="utf-8") as f:
        f.write(json.dumps(data,ensure_ascii=False)+"\n"); f.flush(); os.fsync(f.fileno())
def move_exclusive(src,dst):
    # No replacement even if destination appears after preview.
    if dst.exists() or dst.is_symlink() or any(p.name.casefold()==dst.name.casefold() for p in dst.parent.iterdir()): raise FileExistsError(str(dst))
    if os.name=="nt":
        os.rename(src,dst)
    else:
        os.link(src,dst,follow_symlinks=False)
        try: src.unlink()
        except OSError:
            # Both copies remain; journal records the attempted operation.
            raise

def apply(root,rows,progress=lambda *_:None):
    ready=[r for r in rows if r.status=="Ready"]
    if not ready: return None,0,[]
    fresh,warnings=scan(root)
    if warnings: raise ValueError("Unable to safely rescan the complete Mods folder. Resolve inaccessible folders before sorting.")
    protected={r.rel for r in fresh if r.category==KEEP}
    script_tops={r.rel.parts[0].casefold() for r in fresh if r.rel.suffix.lower()==".ts4script" and len(r.rel.parts)>1}
    if any(r.rel in protected or Path(r.destination).parts[0].casefold() in script_tops for r in ready):
        raise ValueError("Script mod locations changed since preview. Scan again before sorting.")
    history=journal_path(root); history.mkdir(exist_ok=True)
    log=history/(datetime.datetime.now().strftime("%Y%m%d-%H%M%S-")+uuid.uuid4().hex[:8]+".jsonl")
    record(log,{"event":"start","root":str(root),"version":1})
    count=0; errors=[]
    for i,it in enumerate(ready):
        progress(i+1,len(ready),it.rel.name)
        try:
            src=safe_path(root,it.rel); dest=safe_path(root,it.destination)
            if signature(src)!=(it.size,it.stamp): raise ValueError("File changed since preview")
            fp=digest(src)
            if signature(src)!=(it.size,it.stamp): raise ValueError("File changed while checking")
            dest.parent.mkdir(parents=True,exist_ok=True)
            safe_path(root,it.destination)
            entry={"event":"intent","source":str(it.rel),"destination":it.destination,"sha256":fp}
            record(log,entry)
            move_exclusive(src,dest)
            record(log,{**entry,"event":"moved"}); count+=1
        except (OSError,ValueError) as e:
            errors.append(f"{it.rel}: {e}")
            record(log,{"event":"error","source":str(it.rel),"message":str(e)})
    return log,count,errors

def history(root):
    d=journal_path(root)
    if not d.is_dir(): return []
    return sorted((p for p in d.glob("*.jsonl") if not unsafe(p)),reverse=True)
def undo(root,log,progress=lambda *_:None):
    if log.parent!=journal_path(root) or unsafe(log): raise ValueError("Invalid history file")
    entries=[]; undone=set()
    with log.open(encoding="utf-8") as f:
        for line in f:
            try: entry=json.loads(line)
            except json.JSONDecodeError: continue
            if entry.get("event")=="intent": entries.append(entry)
            if entry.get("event")=="undone": undone.add((entry["source"],entry["destination"]))
    count=0; errors=[]
    for i,e in enumerate(reversed(entries)):
        key=(e["source"],e["destination"])
        if key in undone: continue
        progress(i+1,len(entries),e["source"])
        try:
            src=safe_path(root,e["destination"]); dest=safe_path(root,e["source"])
            if dest.exists() and not src.exists(): continue # never moved, or previously restored
            if dest.exists() or dest.is_symlink(): raise FileExistsError("Original path is occupied; left both files alone")
            if not src.is_file() or digest(src)!=e["sha256"]: raise ValueError("Sorted file missing or changed")
            dest.parent.mkdir(parents=True,exist_ok=True)
            safe_path(root,e["source"])
            move_exclusive(src,dest)
            record(log,{**e,"event":"undone"}); count+=1
        except (OSError,ValueError) as exc: errors.append(f"{e['source']}: {exc}")
    return count,errors

def default_folder():
    home=Path.home()
    candidates=[home/"Documents"/"Electronic Arts"/"The Sims 4"/"Mods",
                home/"OneDrive"/"Documents"/"Electronic Arts"/"The Sims 4"/"Mods",
                home/"Library"/"Mobile Documents"/"com~apple~CloudDocs"/"Documents"/"Electronic Arts"/"The Sims 4"/"Mods"]
    return next((str(p) for p in candidates if p.is_dir()),str(candidates[0]))

class App:
    def __init__(self, win, embedded=False):
        self.w=win; self.rows=[]; self.root=None; self.worker=None; self.events=queue.Queue(); self.ids={}; self.busy=False
        if not embedded: win.title("WPS SimSort  •  Sims 4 CC & Mod Organizer"); win.geometry("1120x730"); win.minsize(850,560)
        win.configure(bg="#111827")
        style=ttk.Style(); style.theme_use("clam")
        style.configure(".",font=("Segoe UI" if os.name=="nt" else "Helvetica",10))
        style.configure("TFrame",background="#111827"); style.configure("TLabel",background="#111827",foreground="#e5e7eb")
        style.configure("TCheckbutton",background="#111827",foreground="#e5e7eb")
        style.configure("TButton",padding=(12,8),background="#334155",foreground="#ffffff")
        style.map("TButton",background=[("active","#475569"),("disabled","#263244")],foreground=[("disabled","#94a3b8")])
        style.configure("Accent.TButton",background="#0f766e",foreground="white")
        style.map("Accent.TButton",background=[("active","#0d9488"),("disabled","#263244")])
        style.configure("Treeview",background="#1e293b",fieldbackground="#1e293b",foreground="#e2e8f0",rowheight=29)
        style.configure("Treeview.Heading",background="#334155",foreground="white",padding=6)
        style.map("Treeview",background=[("selected","#0f766e")],foreground=[("selected","white")])
        outer=ttk.Frame(win,padding=20); outer.pack(fill="both",expand=True)
        ttk.Label(outer,text="WPS  /  SIMSORT",foreground="#5eead4",font=("Helvetica",11,"bold")).pack(anchor="w")
        ttk.Label(outer,text="Give your Mods folder a fresh start.",font=("Helvetica",23,"bold")).pack(anchor="w",pady=(6,3))
        ttk.Label(outer,text="Preview, categorize and organize CC without deleting or renaming your files.",foreground="#9ca3af").pack(anchor="w",pady=(0,16))
        bar=ttk.Frame(outer); bar.pack(fill="x")
        self.folder=tk.StringVar(value=default_folder())
        self.folder_entry=ttk.Entry(bar,textvariable=self.folder); self.folder_entry.pack(side="left",expand=True,fill="x",padx=(0,8),ipady=5)
        self.browse=ttk.Button(bar,text="Choose Mods folder",command=self.choose); self.browse.pack(side="left",padx=4)
        self.scanbtn=ttk.Button(bar,text="Scan & preview",style="Accent.TButton",command=self.start_scan); self.scanbtn.pack(side="left")
        opt=ttk.Frame(outer); opt.pack(fill="x",pady=10)
        self.az=tk.BooleanVar(value=False)
        self.azbtn=ttk.Checkbutton(opt,text="Create A–Z subfolders inside categories",variable=self.az,command=self.refresh_plan); self.azbtn.pack(side="left")
        self.summary=tk.StringVar(value="Choose your Mods folder to begin.")
        ttk.Label(outer,textvariable=self.summary,foreground="#5eead4",font=("Helvetica",12,"bold")).pack(anchor="w",pady=(4,10))
        toolbar=ttk.Frame(outer); toolbar.pack(fill="x",pady=(0,6))
        ttk.Label(toolbar,text="Search").pack(side="left"); self.search=tk.StringVar()
        ttk.Entry(toolbar,textvariable=self.search,width=25).pack(side="left",padx=6)
        self.search.trace_add("write",lambda *_:self.render())
        ttk.Label(toolbar,text="Show").pack(side="left",padx=(12,3)); self.filter=tk.StringVar(value="All files")
        filt=ttk.Combobox(toolbar,textvariable=self.filter,state="readonly",width=23,values=["All files","Ready","Needs review","Protected","Name collision","Already sorted"])
        filt.pack(side="left",padx=4); filt.bind("<<ComboboxSelected>>",lambda _:self.render())
        ttk.Label(toolbar,text="Assign selected").pack(side="left",padx=(12,4)); self.cat=tk.StringVar(value=UNKNOWN)
        self.combo=ttk.Combobox(toolbar,textvariable=self.cat,state="readonly",width=25,values=[UNKNOWN,*CATEGORIES]); self.combo.pack(side="left",padx=4)
        self.assignbtn=ttk.Button(toolbar,text="Assign",command=self.assign); self.assignbtn.pack(side="left")
        pane=ttk.Frame(outer); pane.pack(fill="both",expand=True)
        cols=("name","category","destination","status","reason")
        self.tree=ttk.Treeview(pane,columns=cols,show="headings",selectmode="extended")
        for col,title,width in zip(cols,["Original file","Category","Proposed location","Status","Why"],[295,185,240,150,200]):
            self.tree.heading(col,text=title,command=lambda c=col:self.sort_column(c))
            self.tree.column(col,width=width,minwidth=110)
        vs=ttk.Scrollbar(pane,orient="vertical",command=self.tree.yview); hs=ttk.Scrollbar(pane,orient="horizontal",command=self.tree.xview)
        self.tree.configure(yscrollcommand=vs.set,xscrollcommand=hs.set)
        self.tree.grid(row=0,column=0,sticky="nsew"); vs.grid(row=0,column=1,sticky="ns"); hs.grid(row=1,column=0,sticky="ew")
        pane.rowconfigure(0,weight=1); pane.columnconfigure(0,weight=1)
        self.tree.tag_configure("ready",foreground="#5eead4"); self.tree.tag_configure("review",foreground="#fbbf24")
        bottom=ttk.Frame(outer); bottom.pack(fill="x",pady=(12,0))
        self.status=tk.StringVar(value="Close The Sims 4 before organizing. Script mods are always protected.")
        ttk.Label(bottom,textvariable=self.status,wraplength=600).pack(side="left",fill="x",expand=True)
        self.undo_btn=ttk.Button(bottom,text="Undo a sort",command=self.choose_undo); self.undo_btn.pack(side="right",padx=5)
        self.apply_btn=ttk.Button(bottom,text="Apply approved moves",style="Accent.TButton",command=self.start_apply); self.apply_btn.pack(side="right")
        self.sortkey="category"; self.reverse=False
        self.folder.trace_add("write",lambda *_:self.invalidate())
        if not embedded: self.w.protocol("WM_DELETE_WINDOW",self.close)
        self.enable(); self.w.after(80,self.poll)
    def close(self):
        if self.busy: messagebox.showinfo(APP,"Please wait for the current operation to finish."); return
        self.w.destroy()
    def choose(self):
        d=filedialog.askdirectory(initialdir=self.folder.get() if Path(self.folder.get()).is_dir() else str(Path.home()))
        if d: self.folder.set(d)
    def invalidate(self):
        if self.busy: return
        self.rows=[]; self.root=None; self.summary.set("Scan this folder to preview changes."); self.render(); self.enable()
    def enable(self):
        for b in [self.browse,self.scanbtn,self.azbtn,self.assignbtn,self.undo_btn,self.folder_entry]:
            b.configure(state="disabled" if self.busy else "normal")
        self.apply_btn.configure(state="normal" if not self.busy and any(r.status=="Ready" for r in self.rows) else "disabled")
    def chosen_root(self):
        p=Path(self.folder.get()).expanduser()
        if not p.is_dir() or p.name.casefold()!="mods": raise ValueError("Select the actual Sims 4 Mods folder (named Mods), not Documents or The Sims 4.")
        if unsafe(p): raise ValueError("Choose a non-linked Mods folder.")
        return p.resolve()
    def launch(self,mode,fn):
        if self.busy: return
        self.busy=True; self.enable()
        def run():
            try: self.events.put(("done",mode,fn()))
            except Exception as e: self.events.put(("error",str(e)))
        threading.Thread(target=run,daemon=True).start()
    def progress(self,i,total,name): self.events.put(("progress",f"{i}/{total}  {name}"))
    def start_scan(self):
        try: root=self.chosen_root()
        except (OSError,ValueError) as e: messagebox.showerror(APP,str(e)); return
        self.root=root; self.status.set("Scanning existing packages and script mods…"); self.launch("scan",lambda:scan(root))
    def refresh_plan(self):
        if self.root and not self.busy:
            plan(self.root,self.rows,self.az.get()); self.render(); self.enable()
    def assign(self):
        if self.busy:return
        for iid in self.tree.selection():
            it=self.ids.get(iid)
            if it and it.category!=KEEP: it.category=self.cat.get(); it.reason="Manual choice"
        self.refresh_plan()
    def sort_column(self,c):
        self.reverse=not self.reverse if self.sortkey==c else False; self.sortkey=c; self.render()
    def render(self):
        self.tree.delete(*self.tree.get_children()); self.ids={}
        counts={c:sum(r.category==c for r in self.rows) for c in (UNKNOWN,KEEP)}
        if self.root: self.summary.set(f"{len(self.rows):,} files  •  {sum(r.status=='Ready' for r in self.rows):,} ready  •  {counts[UNKNOWN]:,} need review  •  {counts[KEEP]:,} protected")
        q=self.search.get().casefold(); f=self.filter.get()
        def allowed(r):
            text=" ".join([str(r.rel),r.category,r.destination,r.status,r.reason]).casefold()
            return q in text and (f=="All files" or f==r.category or r.status.startswith(f))
        def key(r):
            v={"name":r.rel.name,"category":r.category,"destination":r.destination,"status":r.status,"reason":r.reason}[self.sortkey]
            return (v.casefold(),r.rel.name.casefold(),str(r.rel).casefold())
        for idx,r in enumerate(sorted(filter(allowed,self.rows),key=key,reverse=self.reverse)):
            iid=str(idx); self.ids[iid]=r
            self.tree.insert("","end",iid=iid,values=(str(r.rel),r.category,r.destination or "—",r.status,r.reason),tags=("ready" if r.status=="Ready" else "review" if r.category==UNKNOWN else "",))
    def start_apply(self):
        try:
            if self.chosen_root()!=self.root: raise ValueError("Folder changed; scan again.")
        except (OSError,ValueError) as e: messagebox.showerror(APP,str(e)); return
        n=sum(r.status=="Ready" for r in self.rows)
        if not n: return
        if not messagebox.askyesno(APP,f"Move {n:,} approved package files?\n\nMake sure The Sims 4 is closed and you have backed up your Mods folder. Unknown files, scripts and name conflicts will not move."): return
        root=self.root; rows=list(self.rows)
        def work():guard.require_closed();return apply(root,rows,self.progress)
        self.launch("apply",work)
    def choose_undo(self):
        try:
            root=self.chosen_root(); logs=history(root)
        except (OSError,ValueError) as e: messagebox.showerror(APP,str(e)); return
        if not logs: messagebox.showinfo(APP,"No previous sort history was found."); return
        dialog=tk.Toplevel(self.w); dialog.title("Choose sort history"); dialog.geometry("540x340"); dialog.transient(self.w); dialog.grab_set()
        ttk.Label(dialog,text="Choose a sort to restore (newest first).",foreground="#5eead4",padding=12).pack(fill="x")
        lb=tk.Listbox(dialog,font=("Helvetica",11),bg="#1e293b",fg="#e2e8f0",selectbackground="#0f766e"); lb.pack(fill="both",expand=True,padx=12,pady=8)
        for log in logs: lb.insert("end",log.stem)
        lb.selection_set(0)
        def restore():
            if not lb.curselection(): return
            log=logs[lb.curselection()[0]]
            dialog.destroy()
            if not messagebox.askyesno(APP,"Restore files from the chosen sort? Existing or modified files will not be overwritten. Undo newer sorts first if possible."): return
            self.root=root
            def work():guard.require_closed();return undo(root,log,self.progress)
            self.launch("undo",work)
        ttk.Button(dialog,text="Restore selected sort",command=restore).pack(pady=10)
    def poll(self):
        try:
            while True:
                e=self.events.get_nowait()
                if e[0]=="progress": self.status.set(e[1])
                elif e[0]=="error":
                    self.busy=False; self.enable(); messagebox.showerror(APP,e[1]); self.status.set("Operation stopped. Review your files before trying again.")
                else:
                    self.busy=False; mode,result=e[1:]
                    if mode=="scan":
                        self.rows,warnings=result; self.refresh_plan()
                        self.status.set("Preview only. No files changed."+(f" {len(warnings)} scan warning(s)." if warnings else ""))
                    else:
                        if mode=="apply": _,count,errors=result; verb="Moved"
                        else: count,errors=result; verb="Restored"
                        msg=f"{verb} {count:,} files. {len(errors)} skipped/error(s)."
                        if errors: msg+="\n\n"+"\n".join(errors[:8])
                        messagebox.showinfo(APP,msg)
                        self.start_scan()
                    self.enable()
        except queue.Empty: pass
        self.w.after(80,self.poll)

if __name__=="__main__":
    win=tk.Tk(); App(win); win.mainloop()
