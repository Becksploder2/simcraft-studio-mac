"""Local creator catalog and patch-scoped compatibility records."""
import csv, json, re
from pathlib import Path
STATUSES={"compatible":"Compatible","broken":"Broken","obsolete":"Obsolete","updated":"Reported updated","unknown":"Unknown"}
def patch(root):
    p=root.parent/"GameVersion.txt"
    try:
        b=p.read_bytes()[:4096]
        for enc in (("utf-16","utf-8-sig") if b.startswith((b"\xff\xfe",b"\xfe\xff")) else ("utf-8-sig","utf-16")):
            try:
                text=b.decode(enc).replace("\x00","")
                m=re.search(r"\d+\.\d+\.\d+(?:\.\d+)?",text)
                if m:return m.group()
            except UnicodeError:continue
    except OSError:pass
    return "Unknown"
def compatibility(mod,game):
    rec=mod.get("compatibility",{})
    if game=="Unknown" or rec.get("patch")!=game or rec.get("version",mod.get("version"))!=mod.get("version"):return "Unknown"
    return STATUSES.get(rec.get("status"),"Unknown")
def import_compatibility(mods,filename,game):
    if game=="Unknown":raise ValueError("Game version is unknown; cannot apply patch-specific statuses")
    n=0
    with open(filename,encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f)
        if not {"source_url","game_version","status"}<=set(reader.fieldnames or []):raise ValueError("CSV needs source_url, game_version, status")
        rows=list(reader)
    for m in mods:
        source=m.get("url","").rstrip("/")
        matches=[r for r in rows if source and r["source_url"].rstrip("/")==source and r["game_version"]==game and r["status"].lower() in STATUSES]
        states={r["status"].lower() for r in matches}
        if len(states)==1:
            m["compatibility"]={"patch":game,"status":states.pop(),"source":"Imported user-supplied CSV","version":m.get("version")};n+=1
    return n
def match_catalog(root,files,entries,hash_fn,existing):
    """Only exact known fingerprints; ambiguous matches or partial groups stay unrecognized."""
    byname={}
    for rel in files:byname.setdefault(Path(rel).name.casefold(),[]).append(rel)
    cache={}; results=[]
    for e in entries:
        if not isinstance(e,dict) or not e.get("name") or not e.get("version") or not isinstance(e.get("files"),dict) or not e["files"]:continue
        paths={}
        for name,hash_ in e["files"].items():
            if not re.fullmatch(r"[0-9a-fA-F]{64}",str(hash_)):break
            matches=[]
            for rel in byname.get(name.casefold(),[]):
                if rel in existing:continue
                if rel not in cache:cache[rel]=hash_fn(root/rel)
                if cache[rel]==hash_.lower():matches.append(rel)
            if len(matches)!=1:break
            paths[matches[0]]=hash_.lower()
        else:
            if len(paths)==len(e["files"]):results.append((e,paths))
    counts={}
    for _,paths in results:
        for rel in paths:counts[rel]=counts.get(rel,0)+1
    return [(e,p) for e,p in results if all(counts[r]==1 for r in p)]
