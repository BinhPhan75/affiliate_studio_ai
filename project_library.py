"""V0.15 local project library and sequential batch export."""
import sys,json,os,uuid
from pathlib import Path
from editor_settings import load_settings,background

ROOT=Path(__file__).resolve().parent/"projects"
PRESETS=Path(__file__).resolve().parent/"personal_presets.json"
STYLE_KEYS=("font","size","active","inactive","x","y","outline","shadow","brightness","countdown","interlude","vertical")
def projects(root=ROOT):
    return sorted((p for p in Path(root).iterdir() if p.is_dir() and (p/"beat.wav").is_file() and (p/"words.json").is_file()),key=lambda p:p.stat().st_mtime,reverse=True) if Path(root).exists() else []
def read_presets():
    try: return json.loads(PRESETS.read_text(encoding="utf-8"))
    except FileNotFoundError: return {}
def atomic_json(path,data):
    path=Path(path); tmp=path.with_name(uuid.uuid4().hex+".tmp")
    try:
        tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
        os.replace(tmp,path)
    finally: tmp.unlink(missing_ok=True)
def save_preset(name,settings):
    data=read_presets(); data[name]={k:settings[k] for k in STYLE_KEYS}; atomic_json(PRESETS,data)
def batch(paths):
    from export_video import export
    errors=[]
    for i,p in enumerate(map(Path,paths),1):
        try:
            settings=load_settings(p); background(p,settings)
            target=p/("karaoke_vertical.mp4" if settings["vertical"] else "karaoke.mp4")
            if target.exists():
                print(f"[{i}/{len(paths)}] Bỏ qua file đã xuất: {p.name}",flush=True); continue
            print(f"[{i}/{len(paths)}] {p.name}",flush=True)
            export(p,target)
        except Exception as e:
            errors.append(f"{p.name}: {e}"); print(errors[-1],flush=True)
    if errors:
        print("\n".join(errors),flush=True); return 1
    return 0
if __name__=="__main__":
    sys.exit(batch(sys.argv[1:]))
