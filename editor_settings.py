"""Shared local preview/export settings, no GUI or AI dependencies."""
import json, math, os, uuid
from functools import lru_cache
from pathlib import Path
DEFAULT={"mode":"solid","path":"","vertical":False,"countdown":5,"font":"Arial","size":64,"auto_fit":False,"active":"#FFDD00","inactive":"#FFFFFF","x":50,"y":85,"outline":4,"shadow":1,"brightness":100,"interlude":12,"manual_interludes":[],"tone":0,"logo_enabled":True,"logo_size":16,"logo_opacity":90,"logo_animated":True,"logo_position":"right"}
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
    s["logo_enabled"]=bool(s["logo_enabled"])
    s["logo_animated"]=bool(s["logo_animated"])
    s["logo_opacity"]=max(0,min(100,int(s["logo_opacity"])))
    s["logo_size"]=max(8,min(30,int(s["logo_size"])))
    if s["logo_position"] not in ("left","right"): s["logo_position"]="right"
    s["x"]=50  # All lyric rows are horizontally centered.
    for k in ("active","inactive"):
        v=str(s[k])
        if len(v)!=7 or v[0]!="#" or any(c not in "0123456789abcdefABCDEF" for c in v[1:]): raise ValueError("Màu không hợp lệ.")
    s["manual_interludes"]=[list(x) for x in s["manual_interludes"] if isinstance(x,(list,tuple)) and len(x)==2 and all(isinstance(v,(int,float)) and math.isfinite(v) for v in x) and 0<=x[0]<x[1]] if isinstance(s["manual_interludes"],list) else []
    vocal=p/"htdemucs"/"source"/"vocals.wav"
    try:
        stat=vocal.stat()
        s["_vocal_gaps"]=vocal_gaps(str(vocal.resolve()),stat.st_mtime_ns,stat.st_size)
    except (OSError,ValueError): s["_vocal_gaps"]=[]
    return s
def save_settings(project,s):
    p=Path(project)/"editor_settings.json"
    tmp=p.with_name("settings_"+uuid.uuid4().hex+".tmp")
    try:
        tmp.write_text(json.dumps({k:v for k,v in s.items() if k in DEFAULT},ensure_ascii=False,indent=2),encoding="utf-8")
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

@lru_cache(maxsize=16)
def vocal_gaps(path,mtime,size):
    """Heuristic quiet intervals from separated vocal, not speech recognition."""
    import wave, audioop
    try:
        with wave.open(path,"rb") as f:
            if f.getsampwidth()!=2: return []
            step=max(1,round(f.getframerate()*.2))
            dt=step/f.getframerate(); levels=[]
            while True:
                data=f.readframes(step)
                if not data: break
                levels.append(audioop.rms(data,2))
    except (OSError,wave.Error): return []
    if not levels: return []
    loud=sorted(levels)[int(.85*(len(levels)-1))]
    if loud<100: return []
    threshold=max(45,loud*.10)
    # Bridge short isolated peaks (instrument bleed), but keep sustained singing.
    quiet=[v<=threshold for v in levels]
    i=0
    while i<len(quiet):
        if quiet[i]: i+=1; continue
        j=i
        while j<len(quiet) and not quiet[j]: j+=1
        if i>0 and j<len(quiet) and (j-i)*dt<=1.4 and all(v<=loud*.65 for v in levels[i:j]): quiet[i:j]=[True]*(j-i)
        i=j
    out=[]; start=None
    for i,is_quiet in enumerate(quiet+[False]):
        if is_quiet:
            if start is None: start=i
        elif start is not None:
            if start>0 and i<len(levels) and (i-start)*dt>=3:
                out.append((round(start*dt,2),round(i*dt,2)))
            start=None
    return out

def interlude_ranges(settings):
    if not settings.get("interlude"): return []
    spans=[tuple(x) for x in settings.get("manual_interludes",[])]
    spans.extend((a,b) for a,b in settings.get("_vocal_gaps",[]) if b-a>=settings["interlude"])
    merged=[]
    for a,b in sorted(spans):
        if merged and a<=merged[-1][1]: merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else: merged.append((a,b))
    return merged

def playback_words(words,settings):
    """Exclude instrumental intervals without mutating saved timing.
    Words beginning inside a break are never carried forward to its end.
    """
    ranges=interlude_ranges(settings)
    if not ranges: return words
    out=[]
    for w in words:
        a,b=float(w["start"]),float(w["end"])
        for lo,hi in ranges:
            if lo<=a<hi:
                b=a; break
            if a<lo<b: b=lo
        if b>a: out.append(w if b==w["end"] else dict(w,end=b))
    return out

def lyric_groups(words):
    groups=[]
    for item in words:
        if not groups or item.get("line")!=groups[-1][-1].get("line") or (item.get("line") is None and (len(groups[-1])>=8 or float(item["start"])-float(groups[-1][-1]["end"])>1.5)):
            groups.append([])
        groups[-1].append(item)
    return groups

def section_settings(words,settings):
    s=dict(settings)
    anchors=[(float(w["section_previous_end"]),float(w["start"])) for w in words if w.get("section_start_id") and "section_previous_end" in w and float(w["section_previous_end"])<float(w["start"])]
    if not anchors: return s
    def overlaps(span):
        return any(span[0]<b and span[1]>a for a,b in anchors)
    # Explicit word-linked timing takes precedence over a previous vocal estimate.
    s["manual_interludes"]=[x for x in s.get("manual_interludes",[]) if not overlaps(x)]+[list(x) for x in anchors]
    s["_vocal_gaps"]=[x for x in s.get("_vocal_gaps",[]) if not overlaps(x)]
    if not s.get("interlude"): s["interlude"]=7
    return s

def lyric_schedule(words,settings):
    settings=section_settings(words,settings)
    groups=display_groups(playback_words(words,settings),settings)
    # Split even explicit lyric lines at an instrumental gap.
    ranges=interlude_ranges(settings)
    split=[]
    for g in groups:
        row=[]
        for w in g:
            if row and (any(row[-1]["end"]<=lo+.01 and w["start"]>=hi-.01 for lo,hi in ranges) or (settings.get("interlude",0)>0 and w["start"]-row[-1]["end"]>=settings["interlude"])):
                split.append(row); row=[]
            row.append(w)
        if row: split.append(row)
    groups=split
    starts=[round(float(g[0]["start"])*100) for g in groups]
    ends=[round(float(g[-1]["end"])*100) for g in groups]
    shows=[]; breaks=[]
    for i,start in enumerate(starts):
        restart=i==0 or bool(groups[i][0].get("section_start_id")) or (settings["interlude"]>0 and start-ends[i-1]>=settings["interlude"]*100) or (i>0 and any(ends[i-1]<=round(lo*100)+1 and start>=round(hi*100)-1 for lo,hi in ranges))
        show=max(0,start-max(4,settings["countdown"])*100)
        if i and not restart: show=min(show,starts[i-1])
        if i and restart: show=max(show,ends[i-1])
        if i>=2: show=max(show,ends[i-2])
        # Do not preview a later row across the start of a new section.
        if i and breaks[-1]: show=max(show,shows[-1])
        for lo,hi in ranges:
            if start>=round(hi*100) and show<round(hi*100):
                show=max(show,round(hi*100)-settings["countdown"]*100)
        shows.append(show); breaks.append(restart)
    out=[]
    for i,g in enumerate(groups):
        hold=max(ends[i],min(ends[i]+400,shows[i+2])) if i+2<len(groups) else ends[i]+200
        for lo,hi in ranges:
            if starts[i]<round(lo*100): hold=min(hold,round(lo*100))
        if i+1<len(groups) and breaks[i+1]: hold=ends[i]
        elif i+2<len(groups) and breaks[i+2]: hold=min(hold,ends[i+1])
        out.append((g,starts[i],ends[i],shows[i],hold,breaks[i]))
    return out

def lyric_gap(settings,font_size):
    return max(22,round(font_size*1.15+2*settings["outline"]+settings["shadow"]))

def lyric_position(w,h,i,settings,font_size=None):
    fs=settings["size"] if font_size is None else font_size
    gap=lyric_gap(settings,fs)
    # Preserve the existing bottom-row anchor for saved projects.
    return round(w/2),round(h*settings["y"]/100)-(gap if i%2==0 else 0)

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

@lru_cache(maxsize=8192)
def text_width(text,font,size):
    """Measure bold text in output pixels using Windows GDI; portable fallback."""
    if os.name=="nt":
        import ctypes
        from ctypes import wintypes as wt
        gdi=ctypes.WinDLL("gdi32",use_last_error=True)
        gdi.CreateCompatibleDC.argtypes=[wt.HDC]
        gdi.CreateCompatibleDC.restype=wt.HDC
        gdi.CreateFontW.argtypes=[ctypes.c_int]*5+[wt.DWORD]*8+[wt.LPCWSTR]
        gdi.CreateFontW.restype=wt.HFONT
        gdi.SelectObject.argtypes=[wt.HDC,wt.HGDIOBJ]
        gdi.SelectObject.restype=wt.HGDIOBJ
        gdi.GetTextExtentPoint32W.argtypes=[wt.HDC,wt.LPCWSTR,ctypes.c_int,ctypes.POINTER(wt.SIZE)]
        gdi.GetTextExtentPoint32W.restype=wt.BOOL
        gdi.DeleteObject.argtypes=[wt.HGDIOBJ]
        gdi.DeleteDC.argtypes=[wt.HDC]
        dc=gdi.CreateCompatibleDC(None)
        if dc:
            handle=gdi.CreateFontW(-size,0,0,0,700,0,0,0,1,0,0,0,0,font)
            try:
                if handle:
                    old=gdi.SelectObject(dc,handle)
                    try:
                        result=wt.SIZE()
                        if gdi.GetTextExtentPoint32W(dc,text,len(text.encode("utf-16-le"))//2,ctypes.byref(result)):
                            return result.cx
                    finally:
                        if old: gdi.SelectObject(dc,old)
            finally:
                if handle: gdi.DeleteObject(handle)
                gdi.DeleteDC(dc)
    import unicodedata
    return size*sum(0 if unicodedata.combining(ch) else 0.35 if ch.isspace() else 1.05 if unicodedata.east_asian_width(ch) in ("W","F") else 0.70 for ch in unicodedata.normalize("NFC",text))

def safe_width(settings,width):
    return max(1,width-2*(40+settings.get("outline",4)+settings.get("shadow",1)))

def actual_font_size(words,settings,width):
    """Keep the requested size; only shrink for a single unbreakable word."""
    requested=max(24,min(160,int(settings["size"])))
    if not settings.get("auto_fit",False): return requested
    font=settings["font"]
    limit=safe_width(settings,width)
    longest=max((text_width(str(v["word"]).strip(),font,requested) for v in words),default=1)
    return max(1,min(requested,int(requested*limit/max(1,longest))))

def display_groups(words,settings):
    """Wrap at word boundaries, never modify stored lyrics or timestamps."""
    width=1080 if settings.get("vertical") else 1920
    fs=actual_font_size(words,settings,width)
    limit=safe_width(settings,width)
    font=settings["font"]
    out=[]
    for group in lyric_groups(words):
        row=[]
        for word in group:
            trial=row+[word]
            text=" ".join(str(v["word"]).strip() for v in trial)
            if row and text_width(text,font,fs)>limit:
                out.append(row)
                row=[word]
            else:
                row=trial
        if row: out.append(row)
    return out

uniform_font_size=actual_font_size
