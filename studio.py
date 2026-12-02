"""Local karaoke prototype. Python 3.11, FFmpeg with libass, Demucs, faster-whisper."""
import json, shutil, subprocess, sys, threading, queue, uuid, re, os, wave, traceback, time, math
from urllib.parse import urlparse, parse_qs
from pathlib import Path
from editor_settings import save_settings, load_settings, background, countdown_intervals, ass_color, VIDEO, lyric_schedule, lyric_position, countdown_for, audio_filter, export_text, actual_font_size, countdown_y
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from lyrics_align import align_text, timed_words
from alignment_guard import assess, issue_text, recover

ROOT = Path(__file__).resolve().parent / "projects"
ROOT.mkdir(parents=True, exist_ok=True)
def safe_project_name(name):
    name=re.sub(r'[<>:"/\\|?*\x00-\x1f]'," ",str(name))
    name=" ".join(name.split()).strip(" .")[:80].rstrip(" .")
    if not name: name="Bài hát"
    if name.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}:
        name="_"+name
    return name

def unique_project_path(parent,name):
    base=safe_project_name(name)
    p=parent/base; i=2
    while p.exists():
        p=parent/f"{base} ({i})"; i+=1
    return p

def run(args, cwd=None, on_line=None):
    args=[str(a) for a in args]
    with subprocess.Popen(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace", bufsize=1,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as proc:
        for line in proc.stdout:
            if on_line: on_line(line.strip())
        if proc.wait(): raise subprocess.CalledProcessError(proc.returncode,args)

def duration(path):
    with wave.open(str(path),"rb") as audio:
        return audio.getnframes()/audio.getframerate()

class QueueWriter:
    def __init__(self, emit): self.emit=emit
    def write(self, text):
        if text.strip(): self.emit(text.strip())
        return len(text)
    def flush(self): pass
    def isatty(self): return False

class DownloadLogger:
    def __init__(self, emit): self.emit=emit
    def debug(self,msg): self.emit(msg)
    def warning(self,msg): self.emit("WARNING: "+msg)
    def error(self,msg): self.emit("ERROR: "+msg)
def ass_time(t):
    n = max(0, round(float(t)*100))
    return f"{n//360000}:{n//6000%60:02}:{n//100%60:02}.{n%100:02}"
def clean(s):
    return str(s).replace("{","(").replace("}",")").replace(chr(92),"/").replace("\n"," ")
def normalize_words(words, total):
    if not isinstance(words,list) or not words: raise ValueError("Lời bài hát trống hoặc sai cấu trúc.")
    limit=int(total*100)
    if limit<len(words): raise ValueError("Quá nhiều từ so với thời lượng nhạc.")
    result=[]; previous=0; changed=0
    for i,item in enumerate(words):
        a,b=float(item["start"]),float(item["end"])
        if not math.isfinite(a) or not math.isfinite(b): raise ValueError(f"Timestamp không hữu hạn tại từ {i+1}.")
        # Preserve lyric order; reserve at least one centisecond for each remaining word.
        upper=limit-(len(words)-i)
        start=min(upper,max(previous,round(a*100),0))
        end=min(upper+1,max(start+1,round(b*100)))
        if abs(start/100-a)>0.005001 or abs(end/100-b)>0.005001: changed+=1
        result.append(dict(item,start=start/100,end=end/100))
        previous=end
    return result,changed

def suspicious_first_word(words):
    if len(words)<4 or words[0].get("timing_source") in ("manual","asr_opening_repair"): return False
    a,b=words[:2]
    length=float(a["end"])-float(a["start"])
    gap=float(b["start"])-float(a["end"])
    score=float(a.get("score",1))
    return (length>3 and (score<0.2 or length>8)) or (score<0.2 and gap>3)

def repair_first_word(words, raw):
    """Only use a uniquely corroborated ASR opening; never shift other words."""
    if not suspicious_first_word(words): return words, "not_needed"
    from lyrics_align import key
    expected=[key(x["word"]) for x in words[:4]]
    if not all(expected): return words, "unresolved"
    # Require an exact opening sequence and independent timing agreement on
    # the following three words. Never invent a timestamp from a fixed offset.
    candidates=[]
    for i in range(len(raw)-3):
        block=raw[i:i+4]
        try:
            if [key(x["word"]) for x in block]!=expected: continue
            if any(abs(float(block[j]["start"])-float(words[j]["start"]))>0.8 for j in (1,2,3)): continue
            a,b=float(block[0]["start"]),float(block[0]["end"])
            next_start=float(words[1]["start"])
            if not (math.isfinite(a) and math.isfinite(b) and 0<=a<b<=next_start and 0.08<=b-a<=3 and next_start-a<=4): continue
            candidates.append((a,b))
        except (KeyError,TypeError,ValueError): continue
    if len(candidates)!=1: return words, "unresolved"
    a,b=candidates[0]
    result=[dict(x) for x in words]
    result[0].update(start=a,end=b,timing_source="asr_opening_repair",original_start=words[0]["start"],original_end=words[0]["end"])
    return result,"repaired"

def check_opening(project, words, log):
    if not suspicious_first_word(words): return words,"not_needed"
    # Prefer the original Whisper recognition, then the optional VietLyrics result.
    for name in ("words.json","words.vietlyrics.json"):
        try:
            raw=json.loads((project/name).read_text(encoding="utf-8-sig"))
            repaired,status=repair_first_word(words,raw)
            if status=="repaired":
                log(f"Chỉ sửa chữ đầu: {words[0]['start']:.2f}s → {repaired[0]['start']:.2f}s (đối chiếu {name}).")
                return repaired,status
        except (OSError,ValueError,TypeError,KeyError): pass
    log("Cảnh báo: chữ đầu có timestamp bất thường; chưa tìm được mốc đối chiếu đủ tin cậy. Chỉnh riêng chữ đầu bằng trình timing.")
    return words,"unresolved"

def make_ass(words, path, vertical, settings=None):
    from editor_settings import DEFAULT
    settings={**DEFAULT,**(settings or {})}
    active=ass_color(settings["active"]); inactive=ass_color(settings["inactive"])
    font=settings["font"]; size=settings["size"]; outline=settings["outline"]; shadow=settings["shadow"]
    w,h = (1080,1920) if vertical else (1920,1080)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Karaoke,{font},{size},{active},{inactive},&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},{shadow},2,70,70,150,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    rows=[]
    fs=actual_font_size(words,settings,w)
    for i,(group,start,end,show,hold,restart) in enumerate(lyric_schedule(words,settings)):
        x,y=lyric_position(w,h,i,settings,fs)
        plain=" ".join(clean(x["word"]).strip() for x in group)
        # Use one shared font size for the entire song.
        prefix=r"{\an2\pos("+str(x)+","+str(y)+r")\fs"+str(fs)+"}"
        if show<start:
            rows.append(f"Dialogue: 0,{ass_time(show/100)},{ass_time(start/100)},Karaoke,,0,0,0,,"+prefix+r"{\1c"+inactive+"}"+plain)
        chunks=[]
        for j,item in enumerate(group):
            word_start=round(float(item["start"])*100)
            word_end=round(float(item["end"])*100)
            if j: chunks.append(" ")
            # Absolute centiseconds relative to this dialogue; independent of gaps.
            chunks.append(r"{\kt"+str(word_start-start)+r"\kf"+str(max(1,word_end-word_start))+"}"+clean(item["word"]).strip())
        rows.append(f"Dialogue: 0,{ass_time(start/100)},{ass_time(hold/100)},Karaoke,,0,0,0,,"+prefix+"".join(chunks))
        if restart and start>0:
            for tick,stop,count in countdown_for(start,show,settings["countdown"]):
                rows.append(f"Dialogue: 1,{ass_time(tick/100)},{ass_time(stop/100)},Karaoke,,0,0,0,,"+r"{\an2\pos("+str(x)+","+str(countdown_y(h,settings,fs))+r")\fs64\1c"+active+"}"+str(count))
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
        self.root=root; root.title("Karaoke AI Studio — Local V0.15.18"); root.geometry("900x810"); root.minsize(760,650)
        self.song_name=tk.StringVar(); self.source=tk.StringVar(); self.youtube=tk.StringVar(); self.bg=tk.StringVar(); self.vertical=tk.BooleanVar(); self.rights=tk.BooleanVar(); self.youtube_video=tk.BooleanVar(value=False)
        self.status=tk.StringVar(value="Chọn bài hát có quyền sử dụng.")
        self.project=None; self.lyric_kind="txt"; self.events=queue.Queue(); self.busy=False; self.started=0; self.stage_started=0; self.stage_name=""; self.log_path=None
        # Compact responsive dashboard; the processing engine and project format stay unchanged.
        style=ttk.Style(root); style.theme_use("clam")
        bg="#252b30"; panel="#30373d"; fg="#e0e5e9"; muted="#b5bec6"; accent="#3e6259"
        root.configure(bg=bg)
        import tkinter.font as tkfont
        for name in ("TkDefaultFont","TkTextFont","TkMenuFont","TkHeadingFont","TkCaptionFont","TkSmallCaptionFont","TkIconFont","TkTooltipFont"):
            # Named fonts differ across Windows/Tk versions.
            if name in tkfont.names(root=root):
                try: tkfont.nametofont(name,root=root).configure(family="Segoe UI",size=12)
                except tk.TclError: pass
        root.option_add("*Font", "TkDefaultFont")
        style.configure(".",font=("Segoe UI",12),background=panel,foreground=fg)
        style.configure("TFrame",background=panel)
        style.configure("TLabel",background=panel,foreground=fg)
        style.configure("TButton",background="#414b52",foreground=fg,bordercolor="#525d65",lightcolor="#414b52",darkcolor="#414b52",padding=6)
        style.map("TButton",background=[("active","#505d65"),("disabled","#343a40")],foreground=[("disabled","#929ba3")])
        style.configure("Dash.TFrame",background=bg)
        style.configure("Panel.TFrame",background=panel)
        style.configure("Dash.TLabel",background=bg,foreground=fg,font=("Segoe UI",12))
        style.configure("Panel.TLabel",background=panel,foreground=fg,font=("Segoe UI",12))
        style.configure("Muted.TLabel",background=panel,foreground=muted,font=("Segoe UI",11))
        style.configure("Heading.TLabel",background=panel,foreground="#a8c9be",font=("Segoe UI",12,"bold"))
        style.configure("Brand.TLabel",background=bg,foreground=fg,font=("Segoe UI",20,"bold"))
        style.configure("Dash.TButton",background="#414b52",foreground=fg,borderwidth=0,padding=(8,6),font=("Segoe UI",12))
        style.map("Dash.TButton",background=[("disabled","#263442"),("active","#505d65")],foreground=[("disabled","#8392a2")])
        style.configure("Primary.TButton",background=accent,foreground="white",borderwidth=0,padding=(8,8),font=("Segoe UI",12,"bold"))
        style.map("Primary.TButton",background=[("disabled","#28443e"),("active","#50776c")],foreground=[("disabled","#9aaea9")])
        style.configure("Dash.TCheckbutton",background=panel,foreground=fg,font=("Segoe UI",12))
        style.map("Dash.TCheckbutton",background=[("active",panel)],foreground=[("disabled",muted)])
        style.configure("Dash.TEntry",fieldbackground="#262d33",foreground=fg,insertcolor=fg,padding=7,bordercolor="#58636c",lightcolor="#58636c",darkcolor="#58636c")
        style.map("Dash.TEntry",bordercolor=[("focus","#91b3a8")],lightcolor=[("focus","#91b3a8")],darkcolor=[("focus","#91b3a8")])
        style.configure("Dash.Horizontal.TProgressbar",background="#83b5a3",troughcolor="#262d33",borderwidth=0,thickness=12)
        root.geometry("1200x740"); root.minsize(760,480)
        outer=ttk.Frame(root,style="Dash.TFrame",padding=12); outer.pack(fill="both",expand=True)
        header=ttk.Frame(outer,style="Dash.TFrame"); header.pack(fill="x",pady=(0,8))
        ttk.Label(header,text="KARAOKE AI STUDIO",style="Brand.TLabel").pack(side="left")
        ttk.Label(header,text="LOCAL  •  V0.15.18",style="Dash.TLabel").pack(side="right")
        # Footer is allocated before the flexible body: progress never disappears below the viewport.
        footer=ttk.Frame(outer,style="Panel.TFrame",padding=10); footer.pack(side="bottom",fill="x",pady=(8,0))
        self.status_label=ttk.Label(footer,textvariable=self.status,style="Panel.TLabel",wraplength=700); self.status_label.pack(anchor="w",fill="x")
        self.progress=ttk.Progressbar(footer,mode="determinate",maximum=100,style="Dash.Horizontal.TProgressbar"); self.progress.pack(fill="x",pady=5)
        line=ttk.Frame(footer,style="Panel.TFrame"); line.pack(fill="x")
        self.progress_text=tk.StringVar(value="Chưa xử lý"); self.elapsed=tk.StringVar(value="")
        ttk.Label(line,textvariable=self.progress_text,style="Muted.TLabel").pack(side="left")
        ttk.Label(line,textvariable=self.elapsed,style="Muted.TLabel").pack(side="right")
        body=ttk.Panedwindow(outer,orient="vertical"); body.pack(fill="both",expand=True)
        # The upper panel scrolls independently on small displays or high DPI.
        upper=ttk.Frame(body,style="Dash.TFrame"); body.add(upper,weight=3)
        canvas=tk.Canvas(upper,bg=bg,highlightthickness=0); canvas.pack(side="left",fill="both",expand=True)
        vbar=ttk.Scrollbar(upper,orient="vertical",command=canvas.yview); vbar.pack(side="right",fill="y")
        canvas.configure(yscrollcommand=vbar.set)
        content=ttk.Frame(canvas,style="Dash.TFrame"); window=canvas.create_window((0,0),window=content,anchor="nw")
        content.bind("<Configure>",lambda e:canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",lambda e:canvas.itemconfigure(window,width=e.width))
        def wheel(e):
            canvas.yview_scroll(-int(e.delta/120) if e.delta else 0,"units")
        def wheel_scope(widget):
            widget.bind("<MouseWheel>",wheel,add="+")
            for child in widget.winfo_children(): wheel_scope(child)
        self.buttons=[]
        def button(parent,label,command,primary=False):
            b=ttk.Button(parent,text=label,command=command,style="Primary.TButton" if primary else "Dash.TButton")
            self.buttons.append(b); return b
        sources=ttk.Frame(content,style="Panel.TFrame",padding=12); sources.grid(row=0,column=0,sticky="nsew",padx=(0,6))
        actions=ttk.Frame(content,style="Panel.TFrame",padding=12); actions.grid(row=0,column=1,sticky="nsew")
        content.columnconfigure(0,weight=5); content.columnconfigure(1,weight=4)
        ttk.Label(sources,text="01  /  NGUỒN & DỰ ÁN",style="Heading.TLabel").pack(anchor="w",pady=(0,8))
        def field(label,var,types=None):
            ttk.Label(sources,text=label,style="Panel.TLabel").pack(anchor="w",pady=(5,2))
            row=ttk.Frame(sources,style="Panel.TFrame"); row.pack(fill="x")
            ttk.Entry(row,textvariable=var,style="Dash.TEntry").pack(side="left",fill="x",expand=True)
            if types: button(row,"Chọn…",lambda v=var,t=types:v.set(filedialog.askopenfilename(filetypes=t) or v.get())).pack(side="right",padx=(5,0))
        field("Link YouTube (ưu tiên nếu đã nhập)",self.youtube)
        ttk.Label(sources,text="Chỉ tải nguồn được phép sử dụng và tải xuống.",style="Muted.TLabel",wraplength=440).pack(anchor="w",pady=2)
        ttk.Checkbutton(sources,text="Dùng video YouTube gốc làm nền",variable=self.youtube_video,style="Dash.TCheckbutton").pack(anchor="w",pady=2)
        field("Tên bài hát / dự án",self.song_name)
        field("Nhạc nguồn",self.source,[("Media","*.mp3 *.wav *.m4a *.mp4 *.flac *.mov *.mkv *.webm")])
        field("Ảnh nền (tùy chọn)",self.bg,[("Image","*.jpg *.jpeg *.png")])
        ttk.Checkbutton(sources,text="Tôi có quyền xử lý nhạc, lời và hình ảnh",variable=self.rights,style="Dash.TCheckbutton").pack(anchor="w",pady=(8,2))
        ttk.Checkbutton(sources,text="Video dọc 9:16 (mặc định 16:9)",variable=self.vertical,style="Dash.TCheckbutton").pack(anchor="w")
        ttk.Label(actions,text="02  /  QUY TRÌNH SẢN XUẤT",style="Heading.TLabel").pack(anchor="w",pady=(0,8))
        for title,fn in [("1. Tách beat & nhận diện lời",self.analyze),("2. Nhập lời chuẩn & đồng bộ",self.lyrics_editor),("3. Mở Studio timeline",self.open_timeline),("4. Duyệt & xuất karaoke MP4",self.render)]:
            button(actions,title,fn,True).pack(fill="x",pady=3)
        ttk.Label(actions,text="KIỂM TRA & CHỈNH SỬA",style="Heading.TLabel").pack(anchor="w",pady=(10,4))
        def pair(parent,items):
            row=ttk.Frame(parent,style="Panel.TFrame"); row.pack(fill="x",pady=2)
            for j,(title,fn) in enumerate(items):
                row.columnconfigure(j,weight=1,uniform="pair")
                button(row,title,fn).grid(row=0,column=j,sticky="ew",padx=(0,3) if j==0 else (3,0))
        pair(actions,[("Nghe nhạc gốc",self.listen_original),("Chỉnh timing",self.timing_editor)])
        pair(actions,[("Tạo preview",lambda:self.render(preview=True)),("Mở preview",self.open_preview)])
        button(actions,"Lấy video gốc cho dự án cũ",self.fetch_original_video).pack(fill="x",pady=3)
        ttk.Label(actions,text="QUẢN LÝ DỰ ÁN",style="Heading.TLabel").pack(anchor="w",pady=(10,4))
        button(actions,"Thư viện dự án / xuất hàng loạt",self.library).pack(fill="x",pady=3)
        pair(actions,[("Mở dự án",self.reopen),("Đổi tên",self.rename_project)])
        button(actions,"Xuất bản / tài khoản V1.2",self.publication).pack(fill="x",pady=3)
        button(actions,"Mở thư mục dự án",self.open_folder).pack(fill="x",pady=3)
        wheel_scope(content)
        logs=ttk.Frame(body,style="Panel.TFrame",padding=8); body.add(logs,weight=1)
        loghead=ttk.Frame(logs,style="Panel.TFrame"); loghead.pack(fill="x",pady=(0,4))
        ttk.Label(loghead,text="03  /  NHẬT KÝ XỬ LÝ",style="Heading.TLabel").pack(side="left")
        button(loghead,"Mở thư mục",self.open_folder).pack(side="right")
        scroll=ttk.Scrollbar(logs); scroll.pack(side="right",fill="y")
        self.log=tk.Text(logs,height=5,wrap="word",state="disabled",yscrollcommand=scroll.set,bg="#262d33",fg="#c4d4e4",insertbackground=fg,relief="flat",font=("Consolas",11),padx=6,pady=5)
        self.log.pack(fill="both",expand=True); scroll.config(command=self.log.yview)
        def resize_status(e): self.status_label.configure(wraplength=max(250,e.width-24))
        footer.bind("<Configure>",resize_status)
        def maximize():
            try: root.state("zoomed")
            except tk.TclError: pass
        root.after_idle(maximize)
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(150,self.poll)
    def close(self):
        if self.busy:
            messagebox.showinfo("Đang xử lý","Hãy hoàn tất công đoạn hiện tại trước khi đóng phần mềm.")
        else: self.root.destroy()
    def emit(self,msg):
        self.events.put(("log",str(msg)))
        if self.log_path:
            try:
                with self.log_path.open("a",encoding="utf-8") as f: f.write(str(msg)+"\n")
            except OSError: pass
    def stage(self,name):
        self.events.put(("stage",name)); self.emit(name)
    def percent(self,value):
        self.events.put(("percent",max(0,min(100,float(value)))))
    def command(self,args,cwd=None,mode="",total=0):
        def line(msg):
            if not msg: return
            if mode=="demucs":
                m=re.search(r"(?<!\d)(\d{1,3})%\|",msg)
                if m: self.percent(int(m.group(1)))
            if mode=="render" and total>0 and msg.startswith("out_time_us="):
                try: self.percent(int(msg.split("=",1)[1])/1000000/total*100)
                except ValueError: pass
            self.emit(msg)
        run(args,cwd=cwd,on_line=line)
    def isolated_ai(self,method,audio,project):
        output=project/("ai_worker_"+uuid.uuid4().hex+".json")
        python=Path(sys.executable).with_name("python.exe")
        script=Path(__file__).resolve().parent/"ai_worker.py"
        def line(msg):
            if msg.startswith("STUDIO_PROGRESS="):
                try: self.percent(float(msg.split("=",1)[1]))
                except ValueError: pass
            else: self.emit(msg)
        try:
            run([python,"-X","faulthandler","-u",script,method,audio,project/"reference_lyrics.worker.txt",output],on_line=line)
            return json.loads(output.read_text(encoding="utf-8"))
        except subprocess.CalledProcessError as e:
            code=e.returncode & 0xffffffff
            raise RuntimeError(f"Tiến trình AI dừng (mã {e.returncode}, 0x{code:08X}). Xem processing.log; giao diện và kết quả cũ vẫn được giữ.") from e
        finally:
            output.unlink(missing_ok=True)
            Path(str(output)+".tmp").unlink(missing_ok=True)
    def download_hook(self,d):
        if d.get("status")=="downloading":
            total=d.get("total_bytes") or d.get("total_bytes_estimate")
            if total: self.percent(d.get("downloaded_bytes",0)/total*100)
        elif d.get("status")=="finished":
            self.stage("Chuyển đổi âm thanh tải về")
    def poll(self):
        try:
            for _ in range(200):
                kind,msg=self.events.get_nowait()
                if kind=="log":
                    self.log.configure(state="normal")
                    self.log.insert("end",msg+"\n")
                    if int(self.log.index("end-1c").split(".")[0])>1500: self.log.delete("1.0","301.0")
                    self.log.see("end"); self.log.configure(state="disabled")
                elif kind=="song_name":
                    self.song_name.set(msg)
                elif kind=="stage":
                    self.stage_name=msg; self.stage_started=time.monotonic()
                    self.status.set(msg); self.progress.stop(); self.progress.configure(mode="indeterminate",value=0); self.progress.start(12)
                    self.progress_text.set("Đang xử lý — chưa xác định %")
                elif kind=="percent":
                    self.progress.stop(); self.progress.configure(mode="determinate",value=msg)
                    self.progress_text.set(f"{self.stage_name}: {msg:.1f}%")
                elif kind in ("done","error"):
                    self.status.set(msg); self.progress.stop()
                    self.progress.configure(mode="determinate",value=100 if kind=="done" else 0)
                    self.progress_text.set("Hoàn thành" if kind=="done" else "Có lỗi — xem nhật ký bên dưới")
                    self.busy=False
                    for b in self.buttons: b.configure(state="normal")
        except queue.Empty: pass
        if self.busy:
            self.elapsed.set(f"Thời gian đã chạy: {int(time.monotonic()-self.started)} giây")
        self.root.after(150,self.poll)
    def task(self,fn):
        if self.busy: return
        self.busy=True; self.started=time.monotonic()
        self.log_path=self.project/"processing.log"
        self.log.configure(state="normal"); self.log.delete("1.0","end"); self.log.configure(state="disabled")
        for b in self.buttons: b.configure(state="disabled")
        def worker():
            try: fn(); self.emit("Hoàn thành"); self.events.put(("done","Hoàn thành: "+str(self.project)))
            except Exception as e:
                self.emit(traceback.format_exc()); self.events.put(("error","Lỗi: "+str(e)))
        threading.Thread(target=worker,daemon=True).start()
    def analyze(self):
        source=Path(self.source.get())
        link=self.youtube.get().strip()
        if not self.rights.get() or (not link and not source.is_file()):
            messagebox.showerror("Kiểm tra","Nhập link YouTube hoặc chọn file nhạc, và xác nhận quyền sử dụng."); return
        try:
            link=youtube_url(link) if link else ""
        except ValueError as e:
            messagebox.showerror("Link YouTube",str(e)); return
        use_video=self.youtube_video.get(); vertical=self.vertical.get()
        manual_name=self.song_name.get().strip()
        initial_name=manual_name or ("YouTube "+link.split("=")[-1] if link else source.stem)
        self.project=unique_project_path(ROOT,initial_name); self.project.mkdir()
        project=self.project
        def work():
            nonlocal project
            if not shutil.which("ffmpeg"): raise RuntimeError("Chưa cài FFmpeg hoặc chưa thêm PATH.")
            self.stage("Kiểm tra môi trường và nguồn nhạc")
            actual=source
            if link:
                self.stage("Tải video và âm thanh YouTube" if use_video else "Tải âm thanh YouTube")
                from yt_dlp import YoutubeDL
                opts={"format":"bestaudio/best","noplaylist":True,"outtmpl":str(project/"download.%(ext)s"),"postprocessors":[{"key":"FFmpegExtractAudio","preferredcodec":"wav"}],"writeinfojson":False,"logger":DownloadLogger(self.emit),"progress_hooks":[self.download_hook],"quiet":True,"noprogress":True}
                if use_video:
                    opts.update(format="bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best[height<=1080]",merge_output_format="mp4")
                    opts.pop("postprocessors",None)
                with YoutubeDL(opts) as ydl:
                    info=ydl.extract_info(link,download=True)
                if use_video:
                    candidates=[f for f in project.glob("download.*") if f.suffix.lower() in VIDEO]
                    if len(candidates)!=1: raise RuntimeError("Không xác định được video nguồn.")
                    actual=candidates[0]
                else: actual=project/"download.wav"
                if not actual.is_file(): raise RuntimeError("Không lấy được âm thanh. Dùng file nguồn được cấp phép.")
                title=manual_name or info.get("title") or initial_name
                if not manual_name and safe_project_name(title)!=project.name:
                    destination=unique_project_path(ROOT,title)
                    project.rename(destination); project=destination
                    self.project=project; self.log_path=project/"processing.log"
                    actual=project/actual.name
                (project/"source.json").write_text(json.dumps({"url":link,"title":info.get("title"),"song_name":title,"channel":info.get("channel"),"id":info.get("id")},ensure_ascii=False,indent=2),encoding="utf-8")
            else:
                title=manual_name or source.stem
                (project/"source.json").write_text(json.dumps({"title":source.stem,"song_name":title},ensure_ascii=False,indent=2),encoding="utf-8")
            self.events.put(("song_name",title))
            self.emit("Thư mục dự án: "+str(project))
            if actual.suffix.lower() in VIDEO:
                self.stage("Lưu hình ảnh video nguồn")
                self.command(["ffmpeg","-y","-i",actual,"-map","0:v:0","-an","-c:v","copy",project/"source_video.mkv"])
            if use_video and (project/"source_video.mkv").is_file():
                settings=load_settings(project); settings.update(mode="original",vertical=vertical); save_settings(project,settings)
            self.stage("Chuẩn hóa âm thanh WAV")
            self.command(["ffmpeg","-y","-i",actual,"-vn","-ar","44100","-ac","2",project/"source.wav"])
            self.stage("Tách beat và giọng hát (Demucs CPU)")
            python=Path(sys.executable).with_name("python.exe")
            self.command([python,"-u","-m","demucs","-n","htdemucs","--two-stems","vocals","-d","cpu","-o",project,project/"source.wav"],mode="demucs")
            stems=project/"htdemucs"/"source"
            shutil.copyfile(stems/"no_vocals.wav",project/"beat.wav")
            self.stage("Nạp mô hình nhận diện lời")
            from faster_whisper import WhisperModel
            model=WhisperModel("small",device="cpu",compute_type="int8")
            self.stage("Nhận diện lời tiếng Việt")
            segments,_=model.transcribe(str(stems/"vocals.wav"),language="vi",word_timestamps=True,condition_on_previous_text=False)
            words=[]; total=duration(project/"source.wav")
            for s in segments:
                words.extend({"start":w.start,"end":w.end,"word":w.word} for w in (s.words or []) if w.start is not None and w.end is not None)
                if total>0: self.percent(s.end/total*100)
            self.stage("Lưu lời và thời gian chạy chữ")
            if not words: raise RuntimeError("Không nhận diện được lời; cần nhập words.json thủ công.")
            (project/"words.json").write_text(json.dumps(words,ensure_ascii=False,indent=2),encoding="utf-8")
        self.task(work)
    def fetch_original_video(self):
        if self.busy: return
        p=self.project
        if not p or not (p/"source.wav").is_file():
            return messagebox.showinfo("Video gốc","Mở dự án đã xử lý trước.")
        if not self.rights.get():
            return messagebox.showinfo("Video gốc","Xác nhận quyền sử dụng nhạc, lời và hình ảnh trước.")
        try:
            meta=json.loads((p/"source.json").read_text(encoding="utf-8"))
            link=youtube_url(meta.get("url") or "")
        except (OSError,ValueError,TypeError):
            return messagebox.showerror("Video gốc","Không có link YouTube gốc đã lưu trong dự án. Hãy import video gốc trong timeline.")
        if not messagebox.askyesno("Video gốc","Tải hình ảnh từ đúng nguồn YouTube đã lưu? Chỉ tiếp tục nếu được phép tải và sử dụng. Beat, vocal và timing hiện có không bị thay đổi."):
            return
        def work():
            from yt_dlp import YoutubeDL
            settings=load_settings(p)
            existing=next((p/n for n in ("source_video.mkv","source_video.mp4","source_video.webm") if (p/n).is_file()),None)
            if existing is None:
                import tempfile
                with tempfile.TemporaryDirectory(prefix="source_video_",dir=p) as folder:
                    self.stage("Tải video gốc YouTube")
                    opts={"format":"bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best[height<=1080]","merge_output_format":"mp4","noplaylist":True,"outtmpl":str(Path(folder)/"download.%(ext)s"),"logger":DownloadLogger(self.emit),"progress_hooks":[self.download_hook],"quiet":True,"noprogress":True}
                    with YoutubeDL(opts) as ydl: ydl.extract_info(link,download=True)
                    candidates=[f for f in Path(folder).glob("download.*") if f.suffix.lower() in VIDEO]
                    if len(candidates)!=1: raise RuntimeError("Không xác định được video tải về.")
                    f=candidates[0]
                    # Check source duration, but a matching duration is not proof of exact synchronization.
                    audio_length=duration(p/"source.wav")
                    probe=subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(f)],capture_output=True,text=True,check=True)
                    if abs(float(probe.stdout.strip())-audio_length)>2:
                        raise ValueError("Video tải về lệch thời lượng so với nhạc đã xử lý trên 2 giây. Không tự động ghép.")
                    tmp=Path(folder)/"source_video.mkv"
                    self.command(["ffmpeg","-y","-i",f,"-map","0:v:0","-an","-c:v","copy",tmp])
                    os.replace(tmp,p/"source_video.mkv")
            settings.update(mode="original")
            save_settings(p,settings)
            self.emit("Đã chọn video gốc làm nền. Mở timeline để kiểm tra hình ảnh khớp nhạc trước khi xuất.")
        self.task(work)
    def library(self):
        if self.busy: return
        from project_library import projects
        win=tk.Toplevel(self.root); win.title("Thư viện dự án — V0.15"); win.geometry("850x500"); win.transient(self.root); win.grab_set()
        paths=projects()
        ttk.Label(win,text="Chọn một bài để mở hoặc nhiều bài đã duyệt để xuất MP4 tuần tự.").pack(anchor="w",padx=12,pady=8)
        tree=ttk.Treeview(win,columns=("name","status"),show="headings",selectmode="extended")
        tree.heading("name",text="Tên bài hát"); tree.heading("status",text="Trạng thái"); tree.column("name",width=480); tree.column("status",width=260)
        tree.pack(fill="both",expand=True,padx=12)
        for i,p in enumerate(paths):
            state="Đã xuất" if (p/"karaoke.mp4").exists() or (p/"karaoke_vertical.mp4").exists() else "Đã có lời chuẩn" if (p/"words.reference.json").exists() else "Đã nhận diện AI"
            tree.insert("","end",iid=str(i),values=(p.name,state))
        def open_selected():
            ids=tree.selection()
            if len(ids)!=1: return messagebox.showinfo("Thư viện","Chọn đúng một bài.",parent=win)
            p=paths[int(ids[0])]; win.destroy(); self.reopen(str(p))
        def batch_selected():
            ids=tree.selection()
            if not ids: return messagebox.showinfo("Thư viện","Chọn ít nhất một bài.",parent=win)
            chosen=[paths[int(i)] for i in ids]
            if not messagebox.askyesno("Duyệt xuất hàng loạt",f"Xác nhận đã kiểm tra lời, nhịp, quyền sử dụng của {len(chosen)} bài? File MP4 có sẵn sẽ được bỏ qua.",parent=win): return
            win.destroy(); self.project=chosen[0]
            def work():
                self.stage("Xuất MP4 hàng loạt")
                run([sys.executable,Path(__file__).with_name("project_library.py"),*[str(p) for p in chosen]],on_line=self.emit)
            self.task(work)
        bar=ttk.Frame(win); bar.pack(fill="x",padx=12,pady=10)
        ttk.Button(bar,text="Mở dự án",command=open_selected).pack(side="left")
        ttk.Button(bar,text="Xuất hàng loạt",command=batch_selected).pack(side="right")
        tree.bind("<Double-1>",lambda e:open_selected())
    def reopen(self, selected=None):
        if self.busy: return
        if selected is None: selected=filedialog.askdirectory(initialdir=str(ROOT),title="Chọn thư mục dự án chứa beat.wav và words.json")
        if not selected: return
        p=Path(selected)
        if not (p/"beat.wav").is_file() or not (p/"words.json").is_file():
            messagebox.showerror("Dự án","Thư mục phải chứa beat.wav và words.json."); return
        self.project=p
        self.youtube_video.set(False); self.youtube.set(""); self.source.set(""); self.bg.set(""); self.rights.set(False); self.song_name.set(p.name); self.log_path=p/"processing.log"
        try:
            meta=json.loads((p/"source.json").read_text(encoding="utf-8"))
            self.youtube.set(meta.get("url") or "")
            self.song_name.set(meta.get("song_name") or meta.get("title") or p.name)
        except (OSError,ValueError,AttributeError): pass
        self.status.set("Đã mở dự án: "+str(p))
        self.progress.stop(); self.progress.configure(mode="determinate",value=0)
        self.progress_text.set("Sẵn sàng render — xác nhận quyền sử dụng trước.")
        self.elapsed.set("")
        self.log.configure(state="normal"); self.log.delete("1.0","end"); self.log.configure(state="disabled")
    def rename_project(self):
        if self.busy or not self.project:
            messagebox.showinfo("Đổi tên","Mở dự án trước khi đổi tên."); return
        old=self.project
        name=simpledialog.askstring("Đổi tên dự án","Nhập tên bài hát:",initialvalue=self.song_name.get() or old.name,parent=self.root)
        if not name or not name.strip(): return
        name=name.strip()
        try:
            if safe_project_name(name)!=old.name:
                new=unique_project_path(old.parent,name)
                old.rename(new); self.project=new
            self.log_path=self.project/"processing.log"
            meta_path=self.project/"source.json"
            try: meta=json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError,ValueError): meta={}
            meta["song_name"]=name
            meta_path.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding="utf-8")
            self.song_name.set(name)
            self.status.set("Đã đổi tên: "+str(self.project))
        except OSError as e:
            messagebox.showerror("Đổi tên",str(e))
    def listen_original(self):
        if not self.project or not (self.project/"source.wav").is_file():
            return messagebox.showinfo("Nhạc gốc","Mở dự án đã xử lý trước.")
        os.startfile(str(self.project/"source.wav"))
    def lyrics_editor(self):
        p=self.project
        if self.busy or not p or not (p/"beat.wav").is_file():
            messagebox.showerror("Lời bài hát","Hãy mở dự án đã tách beat trước."); return
        if not self.rights.get():
            messagebox.showerror("Lời bài hát","Xác nhận quyền sử dụng trước."); return
        from lyrics_compare import open_compare
        open_compare(self,p)
    def legacy_lyrics_editor(self):
        p=self.project
        if self.busy or not p or not self.rights.get(): return
        win=tk.Toplevel(self.root); win.title("Lời bài hát chuẩn"); win.geometry("800x640"); win.transient(self.root); win.grab_set()
        kind=tk.StringVar(value="txt")
        method=tk.StringVar(value="CTC nhạc Việt — thử nghiệm phi thương mại")
        ttk.Label(win,text="Dán lời chuẩn đúng bản thu, gồm cả các đoạn lặp. TXT: chọn MMS căn trực tiếp vocal hoặc đối chiếu Whisper. LRC/SRT dùng mốc câu có sẵn.",wraplength=740).pack(padx=12,pady=10,anchor="w")
        ttk.Combobox(win,textvariable=kind,values=["txt","lrc","srt","json"],state="readonly").pack(anchor="w",padx=12)
        ttk.Combobox(win,textvariable=method,values=["CTC nhạc Việt — thử nghiệm phi thương mại","VietLyrics — đối chiếu lời chuẩn","MMS — thử nghiệm phi thương mại","Whisper — đối chiếu cũ"],state="readonly").pack(anchor="w",padx=12,pady=5)
        editor=tk.Text(win,wrap="word",undo=True); editor.pack(fill="both",expand=True,padx=12,pady=8)
        saved=p/"reference_lyrics.json"
        if saved.is_file():
            try:
                ref=json.loads(saved.read_text(encoding="utf-8")); kind.set(ref["kind"]); editor.insert("1.0",ref["text"])
            except (OSError,ValueError,KeyError): pass
        def load():
            f=filedialog.askopenfilename(parent=win,filetypes=[("Lời bài hát","*.txt *.lrc *.srt *.json"),("Tất cả","*.*")])
            if not f: return
            try:
                text=Path(f).read_text(encoding="utf-8-sig")
                ext=Path(f).suffix.lower().lstrip(".")
                if ext not in ("txt","lrc","srt","json"): raise ValueError("Chỉ hỗ trợ TXT/LRC/SRT/JSON.")
                kind.set(ext); editor.delete("1.0","end"); editor.insert("1.0",text)
            except Exception as e: messagebox.showerror("Đọc file",str(e),parent=win)
        def recognize():
            if not (p/"source.wav").is_file():
                return messagebox.showerror("Nhận diện","Thiếu source.wav.",parent=win)
            draft=editor.get("1.0","end-1c").strip()
            saved.write_text(json.dumps({"kind":kind.get(),"text":draft},ensure_ascii=False,indent=2),encoding="utf-8")
            win.destroy()
            def work():
                self.stage("VietLyrics — nhận diện bản thu gốc")
                (p/"reference_lyrics.worker.txt").write_text(draft,encoding="utf-8")
                raw=self.isolated_ai("viet",p/"source.wav",p)
                if not raw: raise ValueError("Không nhận diện được lời.")
                (p/"words.vietlyrics.json").write_text(json.dumps(raw,ensure_ascii=False,indent=2),encoding="utf-8")
                self.emit("Đã nhận diện. Mở lại cửa sổ lời và nhấn Đối chiếu lời để xem khác biệt.")
            self.task(work)
        def compare():
            if kind.get()!="txt": return messagebox.showinfo("Đối chiếu","Chọn định dạng TXT.",parent=win)
            from lyrics_align import key,tokens
            from difflib import SequenceMatcher
            draft=editor.get("1.0","end-1c")
            ref=[w for w,_ in tokens(draft)]
            src=p/"words.vietlyrics.json"
            if not src.exists(): src=p/"words.json"
            try:
                raw=json.loads(src.read_text(encoding="utf-8-sig"))
                heard=[(w,x["start"],x["end"]) for x in raw for w in x["word"].split() if key(w)]
                if not ref or not heard: raise ValueError("Thiếu lời nhập hoặc dữ liệu nhận diện.")
                sm=SequenceMatcher(None,[key(w) for w in ref],[key(x[0]) for x in heard],autojunk=False)
                ratio=sm.ratio()
                rows=[]
                for tag,a,b,j,k in sm.get_opcodes():
                    if tag=="equal": continue
                    ts=heard[min(j,len(heard)-1)][1]
                    rows.append(f"{ts:.2f}s | { {'replace':'Khác lời','delete':'Có thể không hát','insert':'Có thể hát thêm/lặp'}[tag] }\nLời nhập: {' '.join(ref[a:b]) or '—'}\nAI nghe: {' '.join(x[0] for x in heard[j:k]) or '—'}\n")
                report=f"Nguồn: {src.name} | Tương đồng: {ratio:.1%}\nLời nhập: {len(ref)} từ; AI nghe: {len(heard)} từ.\nĐây là gợi ý, không phải lời đã xác minh. Nghe nhạc gốc trước khi sửa.\n\n"+"\n".join(rows)
                (p/"lyrics_comparison.txt").write_text(report,encoding="utf-8")
                dialog=tk.Toplevel(win); dialog.title("Đối chiếu lời bản thu"); dialog.geometry("850x620"); dialog.transient(win)
                field=tk.Text(dialog,wrap="word"); field.pack(fill="both",expand=True); field.insert("1.0",report); field.config(state="disabled")
                ttk.Button(dialog,text="Nghe nhạc gốc",command=self.listen_original).pack(side="left",padx=8,pady=8)
                ttk.Button(dialog,text="Đóng để sửa lời",command=dialog.destroy).pack(side="right",padx=8)
            except Exception as e: messagebox.showerror("Đối chiếu",str(e),parent=win)
        def apply():
            text=editor.get("1.0","end-1c").strip(); fmt=kind.get()
            if not text: messagebox.showerror("Lời bài hát","Nhập lời trước.",parent=win); return
            if len(text)>200000: messagebox.showerror("Lời bài hát","File lời quá lớn.",parent=win); return
            selected_method=method.get()
            if fmt=="txt":
                from lyrics_align import key,tokens
                from difflib import SequenceMatcher
                src=p/"words.vietlyrics.json"
                if not src.exists(): src=p/"words.json"
                try:
                    ref=[key(w) for w,_ in tokens(text)]
                    raw=json.loads(src.read_text(encoding="utf-8-sig"))
                    heard=[key(w) for x in raw for w in x["word"].split() if key(w)]
                    ratio=SequenceMatcher(None,ref,heard,autojunk=False).ratio()
                    if ratio<0.4 and not messagebox.askyesno("Cảnh báo lời khác bản thu",f"Tương đồng với lời AI chỉ {ratio:.1%}. Có thể nhầm bài, thiếu đoạn lặp hoặc AI nghe sai. Bạn đã nghe và xác nhận đúng lời chưa?",parent=win): return
                except (OSError,ValueError,KeyError): pass
            acoustic=fmt=="txt" and selected_method.startswith(("MMS","CTC"))
            if acoustic and not messagebox.askyesno("Thử nghiệm","Mô hình chỉ dùng đánh giá phi thương mại. Tiếp tục thử nghiệm?",parent=win): return
            try:
                saved.write_text(json.dumps({"kind":fmt,"text":text},ensure_ascii=False,indent=2),encoding="utf-8")
            except OSError as e:
                messagebox.showerror("Lưu lời",str(e),parent=win); return
            win.destroy()
            def work():
                self.stage("Căn chỉnh lời chuẩn")
                total=duration(p/"beat.wav")
                (p/"reference_lyrics.worker.txt").write_text(text,encoding="utf-8")
                if acoustic:
                    vocal=p/"htdemucs"/"source"/"vocals.wav"
                    if not vocal.is_file(): raise FileNotFoundError("Thiếu vocals.wav trong htdemucs/source.")
                    if selected_method.startswith("CTC"):
                        self.stage("CTC nhạc Việt — căn chỉnh âm thanh")
                        words=self.isolated_ai("ctc",p/"source.wav",p)
                    else:
                        self.stage("MMS — căn chỉnh trực tiếp âm thanh")
                        words=self.isolated_ai("mms",vocal,p)
                elif fmt=="txt":
                    if selected_method.startswith("VietLyrics"):
                        self.stage("VietLyrics — nhận diện giọng hát")
                        raw=self.isolated_ai("viet",p/"source.wav",p)
                        (p/"words.vietlyrics.json").write_text(json.dumps(raw,ensure_ascii=False,indent=2),encoding="utf-8")
                    else:
                        raw=json.loads((p/"words.json").read_text(encoding="utf-8-sig"))
                    words,ratio=align_text(text,raw,total)
                    self.emit(f"Khớp từ với AI: {ratio:.1%}. Từ không khớp được nội suy; cần kiểm tra nhịp.")
                elif fmt in ("lrc","srt"):
                    words=timed_words(text,fmt,total)
                    self.emit("Dùng timestamp từng câu; thời gian từng chữ được chia đều, chưa căn theo âm thanh.")
                else:
                    words=json.loads(text)
                words,changed=normalize_words(words,total)
                if any(not isinstance(w.get("word"),str) or not w["word"].strip() for w in words):
                    raise ValueError("JSON phải có word, start, end hợp lệ.")
                if fmt=="txt":
                    from lyrics_align import tokens, key
                    expected=[w for w,_ in tokens(text)]
                    if [key(w) for w in expected]!=[key(w["word"]) for w in words]:
                        raise ValueError("Thiếu hoặc sai thứ tự từ so với lời chuẩn. Không ghi đè kết quả cũ.")
                if acoustic:
                    words,opening_status=check_opening(p,words,self.emit)
                    words,extra_changed=normalize_words(words,total)
                else:
                    opening_status="not_checked"
                warnings=[i+1 for i,w in enumerate(words) if w["end"]-w["start"]<0.08 or w["end"]-w["start"]>3 or ("score" in w and w["score"]<0.2)]
                report={"method":selected_method,"opening_status":opening_status,"word_count":len(words),"review_word_indices":warnings,"note":"Cảnh báo heuristic, không phải độ chính xác đo được."}
                (p/"alignment_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
                self.emit(f"Cần kiểm tra {len(warnings)} từ có thời lượng hoặc điểm âm học bất thường.")
                raw_check=json.loads((p/"words.json").read_text(encoding="utf-8-sig"))
                quality=assess(words,raw_check)
                report.update(quality)
                (p/"alignment_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
                problem=issue_text(quality)
                if problem:
                    (p/"words.reference.rejected.json").write_text(json.dumps(words,ensure_ascii=False,indent=2),encoding="utf-8")
                    raise ValueError(problem+"\nKhông ghi đè lời cũ. Bổ sung đoạn lặp hoặc chọn Khôi phục theo AI gốc.")
                dest=p/"words.reference.json"
                if dest.exists(): shutil.copyfile(dest,p/"words.reference.backup.json")
                dest.write_text(json.dumps(words,ensure_ascii=False,indent=2),encoding="utf-8")
                saved.write_text(json.dumps({"kind":fmt,"text":text},ensure_ascii=False,indent=2),encoding="utf-8")
                self.emit(f"Đã lưu {len(words)} từ chuẩn. Render sẽ ưu tiên lời chuẩn; words.json gốc giữ nguyên.")
            self.task(work)
        def recover_current():
            if not messagebox.askyesno("Khôi phục lời", "Dùng toàn bộ timestamp AI gốc và giữ các chữ chuẩn khớp chắc chắn. Phần còn lại cần nghe và sửa. Giữ bản sao lời cũ. Tiếp tục?",parent=win): return
            try:
                raw=json.loads((p/"words.json").read_text(encoding="utf-8-sig"))
                dest=p/"words.reference.json"
                candidate=p/"words.reference.rejected.json"
                if dest.exists(): ref=json.loads(dest.read_text(encoding="utf-8-sig"))
                elif candidate.exists(): ref=json.loads(candidate.read_text(encoding="utf-8-sig"))
                else: ref=[{"word":w} for w,_ in __import__("lyrics_align").tokens(editor.get("1.0","end-1c"))]
                result,_=normalize_words(recover(ref,raw),duration(p/"beat.wav"))
                if dest.exists(): shutil.copyfile(dest,p/("words.reference.before_recovery_"+uuid.uuid4().hex+".json"))
                tmp=dest.with_suffix(".recovery.tmp")
                tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
                os.replace(tmp,dest)
                messagebox.showinfo("Khôi phục",f"Đã khôi phục {len(result)} chữ theo AI. Cần kiểm tra lời trong Timeline.",parent=win)
                win.destroy()
            except Exception as e: messagebox.showerror("Khôi phục",str(e),parent=win)
        def reset():
            if not messagebox.askyesno("Lời AI","Bỏ chọn lời chuẩn và quay về lời AI gốc?",parent=win): return
            (p/"words.reference.json").unlink(missing_ok=True)
            win.destroy(); self.status.set("Đã chọn lời AI gốc.")
        bar=ttk.Frame(win); bar.pack(fill="x",padx=12,pady=12)
        ttk.Button(bar,text="Nhập file",command=load).pack(side="left")
        ttk.Button(bar,text="Dùng lời AI gốc",command=reset).pack(side="left",padx=8)
        ttk.Button(bar,text="Đồng bộ và lưu lời chuẩn",command=apply).pack(side="right")
        tools=ttk.Frame(win); tools.pack(fill="x",padx=12,pady=4)
        ttk.Button(tools,text="AI nghe lại bản thu (VietLyrics)",command=recognize).pack(side="left")
        ttk.Button(tools,text="Đối chiếu lời",command=compare).pack(side="left",padx=8)
        ttk.Button(tools,text="Khôi phục theo AI gốc",command=recover_current).pack(side="left",padx=8)
        ttk.Button(tools,text="Nghe nhạc gốc",command=self.listen_original).pack(side="left")
    def open_timeline(self):
        if self.busy or not self.project or not self.rights.get():
            return messagebox.showinfo("Timeline","Mở dự án đã xử lý và xác nhận quyền sử dụng trước.")
        import importlib.util
        if importlib.util.find_spec("PySide6") is None:
            return messagebox.showinfo("Timeline","Chạy setup_editor.bat một lần để cài giao diện Qt. Các chức năng cũ vẫn hoạt động.")
        project=self.project
        def work():
            self.stage("Đang mở trình biên tập timeline")
            run([sys.executable,Path(__file__).resolve().parent/"timeline_editor.py",project],on_line=self.emit)
        self.task(work)
    def timing_editor(self):
        p=self.project
        if self.busy or not p or not self.rights.get(): return messagebox.showerror("Timing","Mở dự án và xác nhận quyền sử dụng trước.")
        src=p/"words.reference.json" if (p/"words.reference.json").is_file() else p/"words.json"
        try:
            words,_=normalize_words(json.loads(src.read_text(encoding="utf-8-sig")),duration(p/"beat.wav"))
            total=duration(p/"beat.wav")
        except Exception as e: return messagebox.showerror("Timing",str(e))
        win=tk.Toplevel(self.root); win.title("Chỉnh thời gian karaoke"); win.geometry("850x650"); win.transient(self.root); win.grab_set()
        ttk.Label(win,text="Chọn một từ để sửa. Dịch âm = chạy sớm hơn; dương = chạy muộn hơn. Đơn vị: giây.").pack(pady=8)
        tree=ttk.Treeview(win,columns=("word","start","end"),show="headings",selectmode="extended")
        for col,label in [("word","Lời"),("start","Bắt đầu"),("end","Kết thúc")]: tree.heading(col,text=label)
        tree.pack(fill="both",expand=True,padx=10)
        def refresh():
            selection=tree.selection()
            tree.delete(*tree.get_children())
            for i,x in enumerate(words): tree.insert("","end",iid=str(i),values=(x["word"],f'{x["start"]:.2f}',f'{x["end"]:.2f}'))
            for item in selection:
                if tree.exists(item): tree.selection_add(item)
        refresh()
        row=ttk.Frame(win); row.pack(fill="x",padx=10,pady=6)
        offset=tk.StringVar(value="-0.5")
        ttk.Entry(row,textvariable=offset,width=10).pack(side="left")
        def shift(all_words):
            try:
                d=float(offset.get())
                if not math.isfinite(d): raise ValueError("Số giây không hợp lệ.")
                ids=list(range(len(words))) if all_words else [int(i) for i in tree.selection()]
                if not ids: raise ValueError("Chọn từ cần chỉnh.")
                for i in ids:
                    x=words[i]; length=x["end"]-x["start"]
                    x["start"]=max(0,min(total-length,x["start"]+d)); x["end"]=x["start"]+length
                refresh()
            except Exception as e: messagebox.showerror("Timing",str(e),parent=win)
        ttk.Button(row,text="Dịch từ đã chọn",command=lambda:shift(False)).pack(side="left",padx=5)
        ttk.Button(row,text="Dịch toàn bài",command=lambda:shift(True)).pack(side="left")
        def edit():
            ids=tree.selection()
            if len(ids)!=1: return
            x=words[int(ids[0])]
            s=simpledialog.askstring("Sửa từ","Nhập lời:",initialvalue=x["word"],parent=win)
            if not s or not s.strip(): return
            a=simpledialog.askfloat("Timing","Bắt đầu (giây)",initialvalue=x["start"],parent=win)
            if a is None: return
            b=simpledialog.askfloat("Timing","Kết thúc (giây)",initialvalue=x["end"],parent=win)
            if b is None: return
            if not 0<=a<b<=total: return messagebox.showerror("Timing","Thời gian không hợp lệ.",parent=win)
            x.update(word=s,start=a,end=b); x["timing_source"]="manual"; refresh()
        def save():
            try:
                for i,x in enumerate(words):
                    if not 0<=x["start"]<x["end"]<=total or (i and x["start"]<words[i-1]["end"]-0.00001):
                        raise ValueError(f"Từ {i+1} bị chồng thời gian hoặc sai thứ tự. Hãy chỉnh lại.")
                dest=p/"words.reference.json"
                if dest.exists(): shutil.copyfile(dest,p/"words.reference.backup.json")
                dest.write_text(json.dumps(words,ensure_ascii=False,indent=2),encoding="utf-8")
                win.destroy(); self.status.set("Đã lưu timing thủ công; render lại để kiểm tra.")
            except Exception as e: messagebox.showerror("Timing",str(e),parent=win)
        player=[None]
        def stop_audio():
            if player[0] is not None and player[0].poll() is None: player[0].terminate()
            player[0]=None
        def listen():
            ids=tree.selection()
            if not ids: return messagebox.showinfo("Nghe vocal","Chọn từ hoặc nhóm từ.",parent=win)
            stop_audio()
            a=max(0,min(words[int(i)]["start"] for i in ids)-1)
            b=min(total,max(words[int(i)]["end"] for i in ids)+1)
            vocal=p/"htdemucs"/"source"/"vocals.wav"
            if not vocal.is_file(): vocal=p/"source.wav"
            try: player[0]=subprocess.Popen(["ffplay","-nodisp","-autoexit","-ss",str(a),"-t",str(b-a),str(vocal)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            except OSError as e: messagebox.showerror("Nghe vocal",str(e),parent=win)
        def close_editor():
            stop_audio(); win.destroy()
        win.protocol("WM_DELETE_WINDOW",close_editor)
        win.bind("<Destroy>",lambda e:stop_audio() if e.widget==win else None)
        audio_row=ttk.Frame(win); audio_row.pack(fill="x",padx=10,pady=4)
        ttk.Button(audio_row,text="Nghe vocal đoạn đã chọn",command=listen).pack(side="left")
        ttk.Button(audio_row,text="Dừng nghe",command=stop_audio).pack(side="left",padx=5)
        ttk.Button(row,text="Sửa từ đã chọn",command=edit).pack(side="left",padx=5)
        ttk.Button(row,text="Lưu thời gian",command=save).pack(side="right")
        tree.bind("<Double-1>",lambda e:edit())
    def publication(self):
        if self.busy or not self.project: return messagebox.showinfo("Xuất bản","Mở dự án trước.")
        from publication import show_dialog
        show_dialog(self.root,self.project)
    def open_folder(self):
        import os
        os.startfile(str(self.project or ROOT))
    def preview_signature(self,p,vertical,bg):
        import hashlib
        lyric=p/"words.reference.json" if (p/"words.reference.json").is_file() else p/"words.json"
        h=hashlib.sha256(lyric.read_bytes())
        h.update(Path(__file__).read_bytes())
        h.update(str(vertical).encode())
        cfg=p/"editor_settings.json"
        if cfg.exists(): h.update(cfg.read_bytes())
        h.update(Path(__file__).with_name("editor_settings.py").read_bytes())
        h.update(Path(__file__).with_name("logo_overlay.py").read_bytes())
        for file in [p/"source.wav",p/"beat.wav"]+([Path(bg).resolve()] if bg else []):
            st=file.stat()
            h.update(str((str(file),st.st_size,st.st_mtime_ns)).encode("utf-8"))
        return h.hexdigest()
    def open_preview(self):
        p=self.project
        if not p: return messagebox.showinfo("Kiểm tra","Mở dự án trước.")
        try: vertical=load_settings(p)["vertical"] if (p/"editor_settings.json").exists() else self.vertical.get()
        except (ValueError,OSError) as e: return messagebox.showerror("Cấu hình",str(e))
        file=p/("preview_original_vertical.mp4" if vertical else "preview_original.mp4")
        if not file.is_file(): return messagebox.showinfo("Kiểm tra","Tạo bản kiểm tra trước.")
        marker=p/("preview_vertical.json" if vertical else "preview.json")
        try:
            settings=load_settings(p)
            bg=str(background(p,settings) or "") if (p/"editor_settings.json").exists() else self.bg.get()
            valid=json.loads(marker.read_text(encoding="utf-8"))["signature"]==self.preview_signature(p,vertical,bg)
        except (OSError,ValueError,KeyError): valid=False
        if not valid: return messagebox.showinfo("Preview đã cũ","Lời hoặc thiết kế đã thay đổi. Hãy tạo lại bản kiểm tra trước khi mở.")
        os.startfile(str(file))
    def render(self,preview=False):
        p=self.project; vertical=self.vertical.get(); bg=self.bg.get()
        if not p or not (p/"words.json").is_file() or not (p/"beat.wav").is_file() or not self.rights.get():
            messagebox.showerror("Kiểm tra","Cần xử lý bài hát và xác nhận quyền trước khi render."); return
        if not (p/"source.wav").is_file():
            return messagebox.showerror("Kiểm tra","Thiếu source.wav (nhạc gốc).")
        try:
            settings=load_settings(p)
            if (p/"editor_settings.json").exists():
                vertical=settings["vertical"]; bg=str(background(p,settings) or "")
            else:
                settings["vertical"]=vertical
        except (ValueError,OSError) as e: return messagebox.showerror("Cấu hình nền",str(e))
        # Repair existing projects before calculating the preview signature.
        ref_path=p/"words.reference.json"
        if preview and ref_path.is_file():
            try:
                original=json.loads(ref_path.read_text(encoding="utf-8-sig"))
                repaired,opening_status=check_opening(p,original,lambda msg: self.events.put(("log",msg)))
                if opening_status=="repaired":
                    repaired,_=normalize_words(repaired,duration(p/"beat.wav"))
                    backup=p/("words.reference.before_opening_"+uuid.uuid4().hex+".json")
                    shutil.copyfile(ref_path,backup)
                    tmp=ref_path.with_suffix(".repair.tmp")
                    tmp.write_text(json.dumps(repaired,ensure_ascii=False,indent=2),encoding="utf-8")
                    os.replace(tmp,ref_path)
                    messagebox.showinfo("Đồng bộ chữ đầu",f"Đã đối chiếu và sửa riêng chữ đầu: {original[0]['start']:.2f}s → {repaired[0]['start']:.2f}s. Hãy nghe lại bản kiểm tra.")
                elif opening_status=="unresolved":
                    if messagebox.askyesno("Kiểm tra chữ đầu", "Timestamp chữ đầu bất thường, chưa đủ căn cứ tự sửa. Mở trình chỉnh thời gian để nghe và sửa riêng chữ đầu?"):
                        return self.timing_editor()
            except (OSError,ValueError,KeyError,TypeError) as e:
                return messagebox.showerror("Kiểm tra chữ đầu",str(e))
        preview_file=p/("preview_original_vertical.mp4" if vertical else "preview_original.mp4")
        marker=p/("preview_vertical.json" if vertical else "preview.json")
        try:
            signature=self.preview_signature(p,vertical,bg)
        except OSError as e: return messagebox.showerror("Kiểm tra",str(e))
        if not preview:
            try: valid=preview_file.is_file() and json.loads(marker.read_text(encoding="utf-8"))["signature"]==signature
            except (OSError,ValueError,KeyError): valid=False
            prompt="Bạn đã nghe bản kiểm tra và xác nhận lời, nhịp và hình ảnh chính xác?" if valid else "Bản preview MP4 chưa có hoặc đã cũ. Nếu đã kiểm tra lời, nhịp và hình ảnh trực tiếp trong Studio timeline và lưu thiết kế mới nhất, bạn có thể xuất ngay. Xác nhận đã duyệt và muốn xuất MP4?"
            if not messagebox.askyesno("Duyệt karaoke",prompt): return
        def work():
            lyric_path=p/"words.reference.json" if (p/"words.reference.json").is_file() else p/"words.json"
            self.emit("Nguồn lời render: "+lyric_path.name)
            words=json.loads(lyric_path.read_text(encoding="utf-8-sig"))
            self.stage("Kiểm tra và chuẩn hóa timestamp")
            total=duration(p/"beat.wav")
            words,changed=normalize_words(words,total)
            if lyric_path.name=="words.reference.json":
                problem=issue_text(assess(words,json.loads((p/"words.json").read_text(encoding="utf-8-sig"))))
                if problem: raise ValueError(problem+"\nMở Nhập/chỉnh lời và chọn Khôi phục theo AI gốc hoặc bổ sung lời thiếu.")
            (p/"words.normalized.json").write_text(json.dumps(words,ensure_ascii=False,indent=2),encoding="utf-8")
            self.emit(f"Đã chuẩn hóa {changed}/{len(words)} từ; giữ nguyên words.json gốc.")
            make_ass(words,p/"lyrics.ass",vertical,settings)
            export_text(words,p)
            w,h=(1080,1920) if vertical else (1920,1080)
            from logo_overlay import append_logo
            append_logo(p/"lyrics.ass",w,h,settings,total)
            args=["ffmpeg","-y","-nostats","-progress","pipe:1"]
            if bg and Path(bg).suffix.lower() in VIDEO:
                if settings["mode"]!="original": args+=["-stream_loop","-1"]
                args+=["-i",str(Path(bg).resolve())]
            elif bg: args+=["-loop","1","-framerate","30","-i",str(Path(bg).resolve())]
            else: args+=["-f","lavfi","-i",f"color=c=0x172338:s={w}x{h}:r=30"]
            audio="source.wav" if preview else "beat.wav"
            output=preview_file.name if preview else ("karaoke_vertical.mp4" if vertical else "karaoke.mp4")
            temp=p/("render_"+uuid.uuid4().hex+".mp4")
            args+=["-i",audio,"-vf",f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps=30,tpad=stop_mode=clone:stop_duration={total},eq=brightness={(settings['brightness']-100)/100:.3f},ass=lyrics.ass","-map","0:v:0","-map","1:a:0","-af",audio_filter(settings["tone"]),"-c:v","libx264","-preset","fast","-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-t",str(total),"-shortest","-movflags","+faststart",temp.name]
            self.stage("Render bản kiểm tra có giọng ca sĩ" if preview else "Xuất karaoke chính thức")
            try:
                self.command(args,cwd=p,mode="render",total=total)
                if self.preview_signature(p,vertical,bg)!=signature:
                    raise RuntimeError("Dữ liệu thay đổi trong khi render. Hãy tạo lại bản kiểm tra.")
                os.replace(temp,p/output)
                if preview:
                    marker.write_text(json.dumps({"signature":signature},ensure_ascii=False),encoding="utf-8")
                    self.emit("Bản kiểm tra đã tạo: "+output+". Nhấn Mở video kiểm tra để nghe.")
                else: self.emit("Video karaoke chính thức: "+output)
            finally:
                temp.unlink(missing_ok=True)
        self.task(work)
if __name__=="__main__":
    # Set process DPI awareness before Tk creates any native window.
    if sys.platform=="win32":
        import ctypes
        try:
            if not ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError,OSError):
            try: ctypes.windll.user32.SetProcessDPIAware()
            except (AttributeError,OSError): pass
    try:
        root=tk.Tk(); studio=Studio(root)
        if sys.stdout is None: sys.stdout=QueueWriter(studio.emit)
        if sys.stderr is None: sys.stderr=QueueWriter(studio.emit)
        root.mainloop()
    except Exception:
        import traceback, tempfile
        detail=traceback.format_exc()
        log=Path(tempfile.gettempdir())/"KaraokeStudio-startup.log"
        try: log.write_text(detail,encoding="utf-8")
        except OSError: pass
        if sys.platform=="win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,detail[-1800:]+"\n\nLog: "+str(log),"Karaoke AI Studio - Startup error",0x10)
        else: raise

