"""Shared local preview/export settings, no GUI or AI dependencies."""
import json, math, os, uuid
from pathlib import Path
DEFAULT={"mode":"solid","path":"","vertical":False,"countdown":5,"font":"Arial","size":64,"active":"#FFDD00","inactive":"#FFFFFF"}
VIDEO={".mp4",".mov",".mkv",".avi",".webm",".m4v"}
IMAGE={".jpg",".jpeg",".png",".bmp",".webp"}
def load_settings(project):
    p=Path(project)
    try: raw=json.loads((p/"editor_settings.json").read_text(encoding="utf-8"))
    except FileNotFoundError: raw={}
    if not isinstance(raw,dict): raise ValueError("Cấu hình không hợp lệ.")
    s={**DEFAULT,**{k:v for k,v in raw.items() if k in DEFAULT}}
    if s["mode"] not in ("solid","image","video","original"): raise ValueError("Chế độ nền không hợp lệ.")
    s["vertical"]=bool(s["vertical"])
    s["countdown"]=max(0,min(10,int(s["countdown"])))
    s["size"]=max(24,min(100,int(s["size"])))
    s["font"]="".join(c for c in str(s["font"]) if c not in ",\r\n{}\\")[:80] or "Arial"
    for k in ("active","inactive"):
        v=str(s[k])
        if len(v)!=7 or v[0]!="#" or any(c not in "0123456789abcdefABCDEF" for c in v[1:]): raise ValueError("Màu không hợp lệ.")
    return s
def save_settings(project,s):
    p=Path(project)/"editor_settings.json"
    tmp=p.with_name("settings_"+uuid.uuid4().hex+".tmp")
    try:
        tmp.write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding="utf-8")
        os.replace(tmp,p)
    finally: tmp.unlink(missing_ok=True)
def background(project,s):
    p=Path(project)
    if s["mode"]=="solid": return None
    if s["mode"]=="original":
        for n in ("source_video.mkv","source_video.mp4","source_video.webm"):
            if (p/n).is_file(): return (p/n).resolve()
        raise ValueError("Chưa có video gốc trong dự án. Hãy import video gốc đã được cấp phép.")
    f=Path(s["path"]).expanduser()
    if not f.is_absolute(): f=p/f
    if not f.is_file() or f.suffix.lower() not in (IMAGE if s["mode"]=="image" else VIDEO):
        raise ValueError("Thiếu hoặc sai định dạng file nền.")
    return f.resolve()
def countdown_intervals(start, seconds):
    """Clip partial first interval; no added audio delay."""
    start=max(0,round(float(start)*100))
    return [(max(0,start-n*100),start-(n-1)*100,n) for n in range(int(seconds),0,-1) if start-(n-1)*100>0]
def ass_color(value):
    return "&H00"+value[5:7]+value[3:5]+value[1:3]+"&"
