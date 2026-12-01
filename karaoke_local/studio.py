"""Local karaoke prototype. Python 3.11, FFmpeg with libass, Demucs, faster-whisper."""
import json, shutil, subprocess, sys, threading, queue, uuid, re
from urllib.parse import urlparse, parse_qs
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

ROOT = Path.home() / "KaraokeStudio" / "projects"
ROOT.mkdir(parents=True, exist_ok=True)
def run(args, cwd=None):
    subprocess.run([str(a) for a in args], cwd=cwd, check=True)
def has_video(path):
    result = subprocess.run(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=codec_type","-of","csv=p=0",str(path)],capture_output=True,text=True,check=True)
    return "video" in result.stdout.splitlines()
def ass_time(t):
    n = max(0, round(float(t)*100))
    return f"{n//360000}:{n//6000%60:02}:{n//100%60:02}.{n%100:02}"
def clean(s):
    return str(s).replace("{","(").replace("}",")").replace(chr(92),"/").replace("\n"," ")
def group_words(words, vertical):
    groups=[]; group=[]
    limit=7 if vertical else 10
    chars=28 if vertical else 52
    for item in words:
        text=clean(item["word"]).strip()
        if not text: continue
        gap=float(item["start"])-float(group[-1]["end"]) if group else 0
        length=sum(len(clean(x["word"]).strip())+1 for x in group)
        if group and (gap>=3.0 or length+len(text)>chars or len(group)>=limit or
                      (len(group)>=6 and (gap>=1.2 or clean(group[-1]["word"]).strip().endswith((".", "!", "?", ","))))):
            groups.append(group); group=[]
        group.append(item)
    if group: groups.append(group)
    return groups

def make_ass(words, path, vertical, lead=2.0, offset=0.0):
    w,h = (1080,1920) if vertical else (1920,1080)
    font=54 if vertical else 64
    margin=190 if vertical else 100
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Karaoke,Arial,{font},&H0000FFFF,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,4,1,2,45,45,{margin},1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    adjusted=[]
    for item in words:
        start=float(item["start"])+offset; end=float(item["end"])+offset
        if end<=0: continue
        adjusted.append(dict(item,start=max(0,start),end=end))
    groups=group_words(adjusted,vertical)
    rows=[]
    for i,group in enumerate(groups):
        start=float(group[0]["start"]); end=float(group[-1]["end"])
        mv=margin+(font+20 if i%2==0 else 0)
        # Keep a lane free until its previous phrase has finished.
        prior_end=float(groups[i-2][-1]["end"]) if i>=2 else 0
        show=max(0,start-lead,prior_end)
        plain=" ".join(clean(x["word"]).strip() for x in group)
        def event(a,b,text):
            if round(b*100)>round(a*100):
                rows.append(f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Karaoke,,0,0,{mv},,{text}")
        # Static white preview; the karaoke clock starts only at the first sung word.
        event(show,start,r"{\1c&HFFFFFF&}"+plain)
        chunks=[]
        for j,item in enumerate(group):
            a=round(float(item["start"])*100)
            b=round(float(item["end"])*100)
            next_start=round(float(group[j+1]["start"])*100) if j+1<len(group) else b
            duration=max(1,min(b,next_start)-a)
            chunks.append(r"{\kf"+str(duration)+"}"+clean(item["word"]).strip())
            pause=max(0,next_start-a-duration)
            if pause: chunks.append(r"{\k"+str(pause)+"}\h")
            elif j+1<len(group): chunks.append(" ")
        event(start,end,"".join(chunks))
    path.write_text(header+"\n".join(rows)+"\n",encoding="utf-8-sig")

def youtube_url(value):
    u=urlparse(value.strip())
    if u.scheme!="https" or u.username or u.password:
        raise ValueError("Chỉ hỗ trợ link HTTPS YouTube.")
    if u.hostname=="youtu.be":
        vid=u.path.strip("/")
    elif u.hostname in ("youtube.com","www.youtube.com","m.youtube.com","music.youtube.com"):
        vid=parse_qs(u.query).get("v",[""])[0] if u.path=="/watch" else (u.path.split("/")[2] if re.fullmatch(r"/(?:shorts|live)/[^/]+/?",u.path) else "")
    else:
        vid=""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}",vid):
        raise ValueError("Link video YouTube không hợp lệ.")
    return "https://www.youtube.com/watch?v="+vid

class Studio:
    def __init__(self, root):
        self.root=root; root.title("Karaoke AI Studio — Local V0.5"); root.geometry("780x800")
        self.source=tk.StringVar(); self.youtube=tk.StringVar(); self.bg=tk.StringVar(); self.mode=tk.StringVar(value="image"); self.video=tk.StringVar(); self.vertical=tk.BooleanVar(); self.rights=tk.BooleanVar()
        self.status=tk.StringVar(value="Chọn bài hát có quyền sử dụng.")
        self.project=None; self.events=queue.Queue(); self.busy=False
        frame=ttk.Frame(root,padding=20); frame.pack(fill="both",expand=True)
        ttk.Label(frame,text="KARAOKE AI STUDIO",font=("Arial",22,"bold")).pack(anchor="w")
        ttk.Label(frame,text="Link YouTube (ưu tiên nếu đã nhập)").pack(anchor="w",pady=(12,0))
        ttk.Entry(frame,textvariable=self.youtube).pack(fill="x")
        ttk.Label(frame,text="Chỉ tải khi chủ sở hữu và điều khoản nền tảng cho phép. Nếu không, dùng file được cấp phép.",wraplength=720).pack(anchor="w")
        for label,var,types in [("Nhạc nguồn",self.source,[("Media","*.mp3 *.wav *.m4a *.mp4 *.flac")]),("Hình nền (tùy chọn)",self.bg,[("Image","*.jpg *.jpeg *.png")])]:
            ttk.Label(frame,text=label).pack(anchor="w",pady=(12,0))
            row=ttk.Frame(frame); row.pack(fill="x")
            ttk.Entry(row,textvariable=var).pack(side="left",fill="x",expand=True)
            ttk.Button(row,text="Chọn",command=lambda v=var,t=types:v.set(filedialog.askopenfilename(filetypes=t) or v.get())).pack(side="right")
        ttk.Label(frame,text="Chế độ nền karaoke").pack(anchor="w",pady=(12,0))
        for title,value in [("Ảnh nền / nền trơn","image"),("Import video có sẵn","video"),("Dùng lại video gốc","original")]:
            ttk.Radiobutton(frame,text=title,value=value,variable=self.mode).pack(anchor="w")
        row=ttk.Frame(frame); row.pack(fill="x")
        ttk.Entry(row,textvariable=self.video).pack(side="left",fill="x",expand=True)
        def choose_video():
            f=filedialog.askopenfilename(filetypes=[("Video","*.mp4 *.mov *.mkv *.avi *.webm")])
            if f: self.video.set(f); self.mode.set("video")
        ttk.Button(row,text="Import video nền",command=choose_video).pack(side="right")
        ttk.Checkbutton(frame,text="Tôi có quyền xử lý nhạc, lời và hình nền",variable=self.rights).pack(anchor="w",pady=10)
        ttk.Checkbutton(frame,text="Video dọc 9:16 (bỏ chọn: 16:9)",variable=self.vertical).pack(anchor="w")
        self.offset=tk.StringVar(value="0")
        row=ttk.Frame(frame); row.pack(fill="x",pady=6)
        ttk.Label(row,text="Chỉnh thời điểm lời (giây; + trễ, - sớm)").pack(side="left")
        ttk.Entry(row,textvariable=self.offset,width=9).pack(side="left",padx=8)
        self.buttons=[]
        for title,fn in [("1. Tách beat và nhận diện lời",self.analyze),("2. Mở thư mục dự án / sửa words.json",self.open_folder),("3. Render karaoke MP4",self.render),("4. Render bản kiểm tra (giọng gốc)",lambda:self.render(preview=True))]:
            b=ttk.Button(frame,text=title,command=fn); b.pack(fill="x",pady=5); self.buttons.append(b)
        ttk.Label(frame,textvariable=self.status,wraplength=720).pack(anchor="w",pady=12)
        root.after(150,self.poll)
    def poll(self):
        try:
            while True:
                kind,msg=self.events.get_nowait(); self.status.set(msg)
                if kind=="done":
                    self.busy=False
                    for b in self.buttons: b.configure(state="normal")
        except queue.Empty: pass
        self.root.after(150,self.poll)
    def task(self,fn):
        if self.busy: return
        self.busy=True
        for b in self.buttons: b.configure(state="disabled")
        def worker():
            try: fn(); self.events.put(("done","Hoàn thành: "+str(self.project)))
            except Exception as e: self.events.put(("done","Lỗi: "+str(e)))
        threading.Thread(target=worker,daemon=True).start()
    def analyze(self):
        source=Path(self.source.get())
        link=self.youtube.get().strip()
        if not self.rights.get() or (not link and not source.is_file()):
            messagebox.showerror("Kiểm tra","Chọn file nhạc và xác nhận quyền sử dụng."); return
        try:
            link=youtube_url(link) if link else ""
        except ValueError as e:
            messagebox.showerror("Link YouTube",str(e)); return
        self.project=ROOT/uuid.uuid4().hex; self.project.mkdir()
        project=self.project
        def work():
            if not shutil.which("ffmpeg"): raise RuntimeError("Chưa cài FFmpeg hoặc chưa thêm PATH.")
            actual=source
            if link:
                self.events.put(("status","Đang lấy video và âm thanh YouTube được phép sử dụng..."))
                from yt_dlp import YoutubeDL
                opts={"format":"bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/bestvideo+bestaudio/best","merge_output_format":"mp4","noplaylist":True,"outtmpl":str(project/"download.%(ext)s"),"writeinfojson":False}
                with YoutubeDL(opts) as ydl:
                    info=ydl.extract_info(link,download=True)
                candidates=[x for x in project.glob("download.*") if x.suffix.lower() in (".mp4",".mkv",".webm",".mov",".m4a",".wav")]
                if len(candidates)!=1: raise RuntimeError("Không xác định được file nguồn đã tải.")
                actual=candidates[0]
                (project/"source.json").write_text(json.dumps({"url":link,"title":info.get("title"),"channel":info.get("channel"),"id":info.get("id")},ensure_ascii=False,indent=2),encoding="utf-8")
            if has_video(actual):
                run(["ffmpeg","-y","-i",actual,"-map","0:v:0","-an","-c:v","copy",project/"source_video.mkv"])
            self.events.put(("status","Đang tách beat bằng Demucs (CPU)..."))
            run(["ffmpeg","-y","-i",actual,"-vn","-ar","44100","-ac","2",project/"source.wav"])
            run([sys.executable,"-m","demucs","-n","htdemucs","--two-stems","vocals","-d","cpu","-o",project,project/"source.wav"])
            stems=project/"htdemucs"/"source"
            shutil.copyfile(stems/"no_vocals.wav",project/"beat.wav")
            self.events.put(("status","Đang nhận diện lời tiếng Việt..."))
            from faster_whisper import WhisperModel
            model=WhisperModel("small",device="cpu",compute_type="int8")
            segments,_=model.transcribe(str(stems/"vocals.wav"),language="vi",word_timestamps=True,condition_on_previous_text=False)
            words=[{"start":w.start,"end":w.end,"word":w.word} for s in segments for w in (s.words or []) if w.start is not None and w.end is not None]
            if not words: raise RuntimeError("Không nhận diện được lời; cần nhập words.json thủ công.")
            (project/"words.json").write_text(json.dumps(words,ensure_ascii=False,indent=2),encoding="utf-8")
        self.task(work)
    def open_folder(self):
        import os
        os.startfile(str(self.project or ROOT))
    def render(self, preview=False):
        p=self.project; vertical=self.vertical.get(); bg=self.bg.get(); mode=self.mode.get(); video=self.video.get()
        if not p or not (p/"words.json").is_file() or not (p/"beat.wav").is_file() or not self.rights.get():
            messagebox.showerror("Kiểm tra","Cần xử lý bài hát và xác nhận quyền trước khi render."); return
        if mode=="original" and not (p/"source_video.mkv").is_file():
            messagebox.showerror("Kiểm tra","Nguồn hiện tại không có video gốc. Hãy nhập nguồn video hoặc chọn video nền riêng."); return
        if mode=="video" and not Path(video).is_file():
            messagebox.showerror("Kiểm tra","Hãy chọn file video nền."); return
        try:
            import math
            offset=float(self.offset.get().replace(",","."))
            if not math.isfinite(offset) or abs(offset)>60: raise ValueError()
        except ValueError:
            messagebox.showerror("Kiểm tra","Nhập độ lệch từ -60 đến 60 giây."); return
        if preview and not (p/"source.wav").is_file():
            messagebox.showerror("Kiểm tra","Thiếu âm thanh gốc."); return
        def work():
            words=json.loads((p/"words.json").read_text(encoding="utf-8-sig"))
            previous=-1
            for item in words:
                a,b=float(item["start"]),float(item["end"])
                if not 0<=a<b or a<previous: raise ValueError("Timestamp không hợp lệ hoặc sai thứ tự.")
                previous=a
            if not words: raise ValueError("Lời bài hát trống.")
            make_ass(words,p/"lyrics.ass",vertical,offset=offset)
            w,h=(1080,1920) if vertical else (1920,1080)
            args=["ffmpeg","-y"]
            if mode in ("video","original"):
                visual=p/"source_video.mkv" if mode=="original" else Path(video).resolve()
                if not has_video(visual): raise ValueError("File nền không có luồng video.")
                if mode=="video": args+=["-stream_loop","-1"]
                args+=["-i",str(visual)]
            elif bg: args+=["-loop","1","-framerate","30","-i",str(Path(bg).resolve())]
            else: args+=["-f","lavfi","-i",f"color=c=0x172338:s={w}x{h}:r=30"]
            args+=["-i","source.wav" if preview else "beat.wav","-vf",f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps=30,tpad=stop_mode=clone:stop_duration=1,ass=lyrics.ass","-map","0:v","-map","1:a","-c:v","libx264","-preset","fast","-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-shortest","-movflags","+faststart", f"{'preview' if preview else 'karaoke'}_{mode}_{'vertical' if vertical else 'horizontal'}.mp4"]
            self.events.put(("status","Đang render video...")); run(args,cwd=p)
        self.task(work)
if __name__=="__main__":
    root=tk.Tk(); Studio(root); root.mainloop()
