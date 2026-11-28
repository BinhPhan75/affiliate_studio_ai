"""Claim one private Supabase batch, run Kaggle bridge, import successful MP4s.
Use only an authorized personal account. No service-role key or stored password.
"""
import argparse, getpass, json, os, re, subprocess, sys, time, uuid, zipfile
from pathlib import Path
from urllib.parse import quote, urlparse
from datetime import datetime, timezone
import requests

HERE=Path(__file__).resolve().parent
p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--submit",action="store_true",help="Claim one batch and actually submit to Kaggle")
p.add_argument("--owner",default="binhphan75",help="Kaggle account slug")
args=p.parse_args()
url=(os.getenv("SUPABASE_URL") or input("Supabase Project URL: ")).strip().rstrip("/")
parsed=urlparse(url)
if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
    raise SystemExit("Use the HTTPS Supabase project URL, not a dashboard URL.")
key=os.getenv("SUPABASE_ANON_KEY") or getpass.getpass("Supabase anon/publishable key: ")
email=input("Animal Affiliate Studio login email: ").strip()
password=getpass.getpass("Animal Affiliate Studio password: ")
http=requests.Session()
def login(grant,body):
    resp=http.post(url+"/auth/v1/token",params={"grant_type":grant},headers={"apikey":key},json=body,timeout=30)
    if not resp.ok: raise RuntimeError("Supabase authentication failed: "+str(resp.status_code))
    return resp.json()
session=login("password",{"email":email,"password":password})
del password
owner=session["user"]["id"]
expires=time.monotonic()+int(session.get("expires_in",3600))
def api(method,path,**kwargs):
    global session,expires
    if time.monotonic()>expires-90:
        session=login("refresh_token",{"refresh_token":session["refresh_token"]})
        expires=time.monotonic()+int(session.get("expires_in",3600))
    headers={"apikey":key,"Authorization":"Bearer "+session["access_token"]}
    headers.update(kwargs.pop("headers",{}))
    resp=http.request(method,url+path,headers=headers,timeout=kwargs.pop("timeout",90),**kwargs)
    if not resp.ok: raise RuntimeError(f"Supabase {method} {path.split('?')[0]}: HTTP {resp.status_code} {resp.text[:250]}")
    return resp
def select(table,params):
    return api("GET","/rest/v1/"+table,params=params).json()
def update(batch_id,status,detail,expected="running"):
    rows=api("PATCH","/rest/v1/kaggle_batches",params={"id":"eq."+batch_id,"status":"eq."+expected},
             headers={"Prefer":"return=representation"},json={"status":status,"detail":detail[:1800],"updated_at":datetime.now(timezone.utc).isoformat()}).json()
    return len(rows)==1
rows=select("kaggle_batches",{"status":"eq.queued","owner_id":"eq."+owner,"order":"created_at.asc","limit":"1"})
if not rows:
    print("No queued batch.");sys.exit(0)
batch=rows[0]
batch_id=batch["id"]
short=uuid.UUID(batch_id).hex
payload=batch["payload"]
project_id=batch["project_id"]
assert payload["project_id"]==project_id and payload["schema"]==1 and payload["preset"]=="LTX_STD_8S_VERTICAL"
jobs=payload["jobs"]
assert isinstance(jobs,list) and 1<=len(jobs)<=100
assert len({j["scene_id"] for j in jobs})==len(jobs)
project=select("projects",{"id":"eq."+project_id,"owner_id":"eq."+owner,"select":"id,script"})
assert len(project)==1
scene_ids={s["scene_id"] for s in (project[0]["script"] or {}).get("scenes",[])}
for j in jobs:
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,60}",j["scene_id"]) and j["scene_id"] in scene_ids
    assert isinstance(j["prompt"],str) and 0<len(j["prompt"].strip())<=30000
    uuid.UUID(j["asset_id"])
print("Batch:",batch_id,"Scenes:",len(jobs))
if not args.submit:
    print("Preview only. Run again with --submit to claim and process one batch.")
    sys.exit(0)
ref=args.owner+"/animal-video-"+short
if not update(batch_id,"running","Claimed by Windows bridge. Kaggle ref: "+ref,expected="queued"):
    raise SystemExit("Already claimed or cancelled; no work submitted.")
base=HERE/"queue"/short
started=False
try:
    base.mkdir(parents=True,exist_ok=False)
    archive=base/"Kaggle_batch.zip"
    total=0
    with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_STORED) as z:
        prepared=[]
        for j in jobs:
            found=select("assets",{"id":"eq."+j["asset_id"],"project_id":"eq."+project_id,"owner_id":"eq."+owner,
                                  "scene_id":"eq."+j["scene_id"],"kind":"eq.image","approved":"eq.true"})
            if len(found)!=1: raise RuntimeError("Image no longer approved: "+j["scene_id"])
            path=found[0]["path"]
            if path.split("/")[0]!=owner: raise RuntimeError("Unexpected storage owner")
            ext=Path(path).suffix.lower()
            if ext not in (".png",".jpg",".jpeg",".webp"): raise RuntimeError("Unsupported input image")
            with api("GET","/storage/v1/object/authenticated/studio-media/"+quote(path,safe="/"),stream=True) as resp:
                data=bytearray()
                for chunk in resp.iter_content(65536):
                    data.extend(chunk)
                    if total+len(data)>150*1024*1024: raise RuntimeError("Batch images exceed 150 MB")
            if not data: raise RuntimeError("Empty image")
            total+=len(data)
            name=j["scene_id"]+"_input"+ext
            z.writestr(name,data)
            prepared.append({**j,"image":name})
        z.writestr("jobs.json",json.dumps({**payload,"jobs":prepared},ensure_ascii=False))
    started=True
    subprocess.run([sys.executable,str(HERE/"bridge.py"),str(archive),"--owner",args.owner,"--batch-id",short,"--submit"],check=True)
    out=HERE/"runs"/short/"output"
    report=json.loads((out/"batch-report.json").read_text(encoding="utf-8"))
    assert report["batch_id"]==short and report["project_id"]==project_id
    expected={j["scene_id"] for j in jobs}
    seen=set()
    imported=[]
    for j in report["jobs"]:
        scene=j["scene_id"]
        if scene not in expected or scene in seen: raise RuntimeError("Unexpected result scene")
        seen.add(scene)
        if j["status"]!="ok": continue
        name=scene+"_V01.mp4"
        if j["file"]!=name: raise RuntimeError("Unexpected output filename")
        file=out/name
        if not file.is_file() or not file.stat().st_size: raise RuntimeError("Missing output "+name)
        # Pick the next filename revision in this project/scene.
        existing=select("assets",{"project_id":"eq."+project_id,"scene_id":"eq."+scene,"kind":"eq.video","select":"path"})
        used={Path(x["path"]).name.upper() for x in existing}
        version=1
        while (scene+"_V"+str(version).zfill(2)+".mp4").upper() in used: version+=1
        name=scene+"_V"+str(version).zfill(2)+".mp4"
        path=owner+"/"+batch_id+"/"+name
        with file.open("rb") as stream:
            api("POST","/storage/v1/object/studio-media/"+quote(path,safe="/"),headers={"Content-Type":"video/mp4","x-upsert":"false"},data=stream,timeout=300)
        try:
            api("POST","/rest/v1/assets",headers={"Prefer":"return=minimal"},json={"project_id":project_id,"character_id":None,"scene_id":scene,"kind":"video","path":path,"approved":False})
        except Exception:
            # Do not delete blindly: insert may have committed despite lost response.
            raise RuntimeError("Storage uploaded but asset registration uncertain: "+path)
        imported.append(scene)
    state="completed" if len(imported)==len(jobs) else "needs_review"
    detail=f"Imported {len(imported)}/{len(jobs)}: {', '.join(imported)}. Videos require approval. Kaggle: {ref}. Local report: {out/'batch-report.json'}"
    if not update(batch_id,state,detail): raise RuntimeError("Batch status changed; inspect before retry")
    print(detail)
except BaseException as exc:
    detail=("Inspect existing Kaggle run; do not resubmit automatically. " if started else "No Kaggle submission attempted. ")+ref+" | "+str(exc)
    try: update(batch_id,"needs_review" if started else "failed",detail)
    except Exception as status_exc: print("Unable to update queue:",status_exc)
    raise
