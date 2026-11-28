"""Windows bridge. Uses existing Kaggle CLI authentication; no secrets in batch."""
import argparse, json, re, shutil, subprocess, sys, time, uuid, zipfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
p=argparse.ArgumentParser()
p.add_argument("batch",type=Path)
p.add_argument("--owner",default="binhphan75")
p.add_argument("--batch-id",help="Stable batch UUID (queue mode)")
p.add_argument("--submit",action="store_true",help="Actually upload and launch GPU job")
a=p.parse_args()
assert re.fullmatch(r"[a-zA-Z0-9_-]+",a.owner)
batch_id=a.batch_id or uuid.uuid4().hex[:12]
assert re.fullmatch(r"[a-f0-9]{12,32}",batch_id)
slug="animal-video-"+batch_id
base=HERE/"runs"/batch_id
data=base/"dataset"; kernel=base/"kernel"; output=base/"output"
for d in (data,kernel,output): d.mkdir(parents=True)
with zipfile.ZipFile(a.batch) as z:
    assert len(z.namelist())==len(set(z.namelist()))
    assert sum(i.file_size for i in z.infolist())<=155*1024*1024
    manifest=json.loads(z.read("jobs.json"))
    assert manifest["schema"]==1 and manifest["preset"]=="LTX_STD_8S_VERTICAL"
    jobs=manifest["jobs"]
    assert 1<=len(jobs)<=100
    assert len({j["scene_id"] for j in jobs})==len(jobs)
    for j in jobs:
        assert re.fullmatch(r"[A-Za-z0-9_-]{1,60}",j["scene_id"])
        name=j["image"]
        assert re.fullmatch(r"[A-Za-z0-9_-]+\.(png|jpe?g|webp)",name,re.I)
        assert isinstance(j["prompt"],str) and j["prompt"].strip()
        (data/name).write_bytes(z.read(name))
manifest["batch_id"]=batch_id
def write(path,obj): path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
write(data/"jobs.json",manifest)
write(data/"dataset-metadata.json",{"title":slug,"id":a.owner+"/"+slug,"licenses":[{"name":"other"}]})
ref=a.owner+"/"+slug
shutil.copyfile(HERE/"worker.py",kernel/"worker.py")
write(kernel/"kernel-metadata.json",{"id":ref,"title":slug,"code_file":"worker.py","language":"python","kernel_type":"script","is_private":True,"enable_gpu":True,"enable_internet":True,"enable_tpu":False,"dataset_sources":[ref],"competition_sources":[],"kernel_sources":[],"machine_shape":"NvidiaTeslaT4"})
cli=Path(sys.executable).parent/"kaggle.exe"
if not cli.exists(): cli=shutil.which("kaggle")
if not cli: raise RuntimeError("Kaggle CLI not found")
def run(*args):
    cmd=[str(cli),*map(str,args)]
    print(">",*cmd,flush=True)
    return subprocess.check_output(cmd,text=True,stderr=subprocess.STDOUT,encoding="utf-8",errors="replace")
print("Prepared",len(jobs),"scenes:",base)
if not a.submit:
    print("Dry run only. Add --submit to upload private dataset and start GPU run.")
    sys.exit(0)
print(run("datasets","create","-p",data))
for _ in range(60):
    status=run("datasets","status",ref); print(status)
    if re.search(r"\bready\b",status,re.I): break
    if re.search(r"\b(error|failed)\b",status,re.I): raise RuntimeError(status)
    time.sleep(10)
else: raise RuntimeError("Dataset not ready; inspect Kaggle before retry")
print(run("kernels","push","-p",kernel,"--accelerator","NvidiaTeslaT4"))
print("Submitted:",ref)
print("Do not submit again if status is uncertain.")
for _ in range(360):
    status=run("kernels","status",ref); print(status,flush=True)
    if re.search(r"\b(complete|completed|success)\b",status,re.I): break
    if re.search(r"\b(error|failed|cancelled|canceled)\b",status,re.I): raise RuntimeError(status)
    time.sleep(30)
else: raise RuntimeError("Polling ended; use kernels status/output manually")
print(run("kernels","output",ref,"-p",output))
report=json.loads((output/"batch-report.json").read_text(encoding="utf-8"))
assert report["batch_id"]==batch_id and report["project_id"]==manifest["project_id"]
print("Output:",output)
print(json.dumps(report,ensure_ascii=False,indent=2))
