"""Source adapters. Never scrape gated downloads or leak API keys on redirects."""
import os, re, json, hashlib, urllib.request, urllib.parse, ipaddress, pathlib, socket
LIMIT=512*1024*1024
CF_API="https://api.curseforge.com/v1/"
def https_url(url):
    p=urllib.parse.urlparse(url)
    return p.scheme=="https" and bool(p.hostname) and not p.username and not p.password and p.port in (None,443)
def public_host(url):
    if not https_url(url): return False
    host=urllib.parse.urlparse(url).hostname
    try:
        return all(ipaddress.ip_address(x[4][0]).is_global for x in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM))
    except (OSError,ValueError):return False
def cf_cdn(url):
    if not https_url(url):return False
    host=urllib.parse.urlparse(url).hostname
    return host in {"edge.forgecdn.net","media.forgecdn.net","mediafilez.forgecdn.net","edge.curseforge.com"} or host.endswith(".forgecdn.net")
class StrictRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self,allowed):self.allowed=allowed
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not self.allowed(newurl):raise ValueError("Unexpected redirect")
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def get(url,allowed,headers=None,output=None,limit=LIMIT):
    if not allowed(url):raise ValueError("URL is not allowed")
    request=urllib.request.Request(url,headers={"User-Agent":"WPS-ModManager/0.2",**(headers or {})})
    with urllib.request.build_opener(StrictRedirect(allowed)).open(request,timeout=30) as r:
        if not allowed(r.geturl()):raise ValueError("Unexpected response URL")
        if output is None:
            b=r.read(limit+1)
            if len(b)>limit:raise ValueError("Response too large")
            return b
        total=0
        with open(output,"xb") as f:
            while True:
                b=r.read(1024*1024)
                if not b:break
                total+=len(b)
                if total>limit:raise ValueError("Download too large")
                f.write(b)
def cf_request(path,key):
    if not key:raise ValueError("Set your authorized CurseForge API key first")
    # No redirects for credential-bearing requests.
    url=CF_API+path
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):raise ValueError("API redirect refused")
    req=urllib.request.Request(url,headers={"x-api-key":key,"Accept":"application/json","User-Agent":"WPS-ModManager/0.2"})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=30) as r:
        b=r.read(8*1024*1024+1)
        if len(b)>8*1024*1024:raise ValueError("API response too large")
        return json.loads(b)["data"]
def cf_select(mod,project,installed,files):
    ident=int(mod["project"]); current=int(mod["version"])
    if int(project["id"])!=ident or int(installed["modId"])!=ident or int(installed["id"])!=current:raise ValueError("CurseForge project/file mismatch")
    if not re.fullmatch(mod["asset"],installed["fileName"],re.I):raise ValueError("Asset rule does not match installed release")
    candidates=[f for f in files if f.get("modId")==ident and f.get("releaseType")==1 and f.get("isAvailable") and re.fullmatch(mod["asset"],f.get("fileName",""),re.I) and int(f["id"])>current and f.get("fileDate","")>installed.get("fileDate","")]
    if not candidates:return {"tag":str(current),"reason":"No matching newer release"}
    # Don't blindly select from multiple variants released at the same time.
    candidates.sort(key=lambda f:(f["fileDate"],f["id"]),reverse=True)
    f=candidates[0]; tag=str(f["id"]); r={"tag":tag,"asset":f["fileName"],"game_versions":f.get("gameVersions",[]),"label":f.get("displayName",f["fileName"])}
    if len(candidates)>1 and candidates[1]["fileDate"]==f["fileDate"]:return {**r,"reason":"Multiple release variants"}
    if not project.get("allowModDistribution") or not f.get("downloadUrl"):return {**r,"reason":"Creator distribution restricted"}
    h=next((h["value"].lower() for h in f.get("hashes",[]) if h.get("algo")==1 and re.fullmatch(r"[0-9a-fA-F]{40}",h.get("value",""))),None)
    if not h:return {**r,"reason":"No source SHA-1 checksum"}
    if not cf_cdn(f["downloadUrl"]):return {**r,"reason":"Unrecognized CDN"}
    if pathlib.Path(f["fileName"]).suffix.lower() not in {".zip",".package",".ts4script"}:return {**r,"reason":"Unsupported archive"}
    if any(d.get("relationType")==3 for d in f.get("dependencies",[])):return {**r,"reason":"Required dependencies need review"}
    return {**r,"url":f["downloadUrl"],"checksum":h,"algorithm":"sha1","source":"curseforge"}
def curseforge_latest(mod,key):
    ident=int(mod["project"]); old=int(mod["version"])
    if ident<=0 or old<=0:raise ValueError("Invalid CurseForge IDs")
    project=cf_request(f"mods/{ident}",key); installed=cf_request(f"mods/{ident}/files/{old}",key)
    files=cf_request(f"mods/{ident}/files?pageSize=50",key)
    return cf_select(mod,project,installed,files)
def manifest_latest(mod):
    url=mod["manifest"]
    if not public_host(url):raise ValueError("Manifest URL must be public HTTPS")
    host=urllib.parse.urlparse(url).hostname
    allowed=lambda u:public_host(u) and urllib.parse.urlparse(u).hostname==host
    data=json.loads(get(url,allowed,limit=1024*1024))
    if data.get("schema")!=1 or data.get("id")!=mod["manifest_id"]:raise ValueError("Creator manifest identity mismatch")
    r={"tag":str(data["version"]),"game_versions":data.get("game_versions",[]),"asset":data.get("asset",""),"source":"manifest","origin":host}
    download=data.get("download_url",""); sha=data.get("sha256","")
    if not data.get("allow_auto_download") or not allowed(download) or not re.fullmatch(r"[0-9a-fA-F]{64}",sha):
        return {**r,"reason":"Creator has not supplied an authorized verified download"}
    if pathlib.Path(r["asset"]).suffix.lower() not in {".zip",".package",".ts4script"}:return {**r,"reason":"Unsupported archive"}
    return {**r,"url":download,"sha":sha.lower()}
def download(release,dst,github_fetch):
    if release.get("source")=="curseforge":get(release["url"],cf_cdn,output=dst)
    elif release.get("source")=="manifest":
        get(release["url"],lambda u:public_host(u) and urllib.parse.urlparse(u).hostname==release["origin"],output=dst)
    else:github_fetch(release["url"],dst)
def checksum(path,algorithm):
    h=hashlib.new(algorithm)
    with open(path,"rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()
def source_type(url):
    host=(urllib.parse.urlparse(url).hostname or "").lower()
    for domains,label in [(("modthesims.info",),"Mod The Sims"),(("patreon.com",),"Patreon"),(("thesimsresource.com",),"The Sims Resource"),(("simfileshare.net",),"SimFileShare"),(("curseforge.com",),"CurseForge"),(("github.com",),"GitHub")]:
        if any(host==d or host.endswith("."+d) for d in domains):return label
    return "Independent site"
