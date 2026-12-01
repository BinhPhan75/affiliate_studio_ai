"""Shared local preview/export settings, no GUI or AI dependencies."""
import json, math, os, uuid
from pathlib import Path
DEFAULT={"mode":"solid","path":"","vertical":False,"countdown":5,"font":"Arial","size":64,"auto_fit":False,"active":"#FFDD00","inactive":"#FFFFFF","x":50,"y":85,"outline":4,"shadow":1,"brightness":100,"interlude":12,"tone":0}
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
    s["size"]=max(24,min(160,int(s["size"])))
    s["auto_fit"]=bool(s["auto_fit"])
    s["font"]="".join(c for c in str(s["font"]) if c not in ",\r\n{}\\")[:80] or "Arial"
    for k,lo,hi in [("x",15,85),("y",25,95),("outline",0,12),("shadow",0,12),("brightness",20,150),("interlude",0,60),("tone",-6,6)]:
        s[k]=max(lo,min(hi,int(s[k])))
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

def lyric_groups(words):
    groups=[]
    for item in words:
        if not groups or item.get("line")!=groups[-1][-1].get("line") or (item.get("line") is None and (len(groups[-1])>=8 or float(item["start"])-float(groups[-1][-1]["end"])>1.5)):
            groups.append([])
        groups[-1].append(item)
    return groups

def lyric_schedule(words,settings):
    groups=lyric_groups(words)
    starts=[round(float(g[0]["start"])*100) for g in groups]
    ends=[round(float(g[-1]["end"])*100) for g in groups]
    shows=[]; breaks=[]
    for i,start in enumerate(starts):
        restart=i==0 or (settings["interlude"]>0 and start-ends[i-1]>=settings["interlude"]*100)
        show=max(0,start-max(4,settings["countdown"])*100)
        if i and not restart: show=min(show,starts[i-1])
        if i and restart: show=max(show,ends[i-1])
        if i>=2: show=max(show,ends[i-2])
        shows.append(show); breaks.append(restart)
    return [(g,starts[i],ends[i],shows[i],max(ends[i],min(ends[i]+400,shows[i+2])) if i+2<len(groups) else ends[i]+200,breaks[i]) for i,g in enumerate(groups)]

def lyric_gap(settings,font_size):
    return max(22,round(font_size*0.90+2*settings["outline"]+settings["shadow"]))

def lyric_position(w,h,i,settings,font_size=None):
    fs=settings["size"] if font_size is None else font_size
    gap=lyric_gap(settings,fs)
    # Preserve the existing bottom-row anchor for saved projects.
    return round(w*settings["x"]/100),round(h*settings["y"]/100)-(gap if i%2==0 else 0)

def countdown_y(h,settings,font_size):
    return max(70,lyric_position(0,h,0,settings,font_size)[1]-round(font_size*1.10)-12)

def countdown_for(start,show,seconds):
    return [(max(a,show),b,n) for a,b,n in countdown_intervals(start/100,seconds) if b>show]

def audio_filter(tone):
    if not tone: return "anull"
    ratio=2**(tone/12)
    return f"aresample=44100,asetrate={44100*ratio:.8f},aresample=44100,atempo={1/ratio:.9f}"

def export_text(words,folder):
    p=Path(folder)
    lrc=[]; srt=[]
    def stamp(cs):
        ms=cs*10
        return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"
    for i,g in enumerate(lyric_groups(words),1):
        a=round(float(g[0]["start"])*100); b=round(float(g[-1]["end"])*100)
        text=" ".join(w["word"].strip() for w in g)
        lrc.append(f"[{a//6000:02}:{a//100%60:02}.{a%100:02}]{text}")
        srt.append(f"{i}\n{stamp(a)} --> {stamp(b)}\n{text}\n")
    (p/"lyrics.lrc").write_text("\n".join(lrc)+"\n",encoding="utf-8")
    (p/"lyrics.srt").write_text("\n".join(srt)+"\n",encoding="utf-8")

def actual_font_size(words,settings,width):
    """Respect manual size; optionally fit all lyric lines to one shared size."""
    requested=max(24,min(160,int(settings["size"])))
    if not settings.get("auto_fit",False): return requested
    import unicodedata
    def weight(text):
        total=0.0
        for c in unicodedata.normalize("NFC",text):
            if unicodedata.combining(c): continue
            if c.isspace(): total+=0.38
            elif unicodedata.east_asian_width(c) in ("W","F"): total+=1.12
            else: total+=0.92
        return total
    longest=max((weight(" ".join(str(v["word"]).strip() for v in group)) for group in lyric_groups(words)),default=1.0)
    x=width*settings["x"]/100
    available=max(1,2*min(x,width-x)-80-2*settings.get("outline",4)-settings.get("shadow",1)*2)
    return max(1,min(requested,int(available/max(1,longest))))

# Compatibility for other callers.
uniform_font_size=actual_font_size
