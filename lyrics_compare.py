"""Two-pane lyric proofreading using original ASR word timings."""
import json, re, unicodedata, math, uuid, shutil, os
from difflib import SequenceMatcher
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

def tokens(text):
    return list(re.finditer(r"\S+",text))

def compare_key(text):
    # Keep Vietnamese accents; ignore case and surrounding punctuation only.
    return "".join(c for c in unicodedata.normalize("NFC",text).casefold() if c.isalnum() or unicodedata.category(c).startswith("M"))

def differences(left,right):
    return [(tag,a,b,c,d) for tag,a,b,c,d in SequenceMatcher(None,[compare_key(m.group()) for m in tokens(left)],[compare_key(m.group()) for m in tokens(right)],autojunk=False).get_opcodes() if tag!="equal"]

def format_words(words):
    lines=[]; row=[]
    for i,w in enumerate(words):
        if row and (w.get("line")!=words[i-1].get("line") or (w.get("line") is None and (len(row)>=8 or w["start"]-words[i-1]["end"]>1.2))):
            lines.append(" ".join(row)); row=[]
            prev=words[i-1].get("line"); cur=w.get("line")
            if isinstance(prev,int) and isinstance(cur,int) and cur>prev+1: lines.extend([""]*min(100,cur-prev-1))
        row.append(w["word"].strip())
    if row: lines.append(" ".join(row))
    return "\n".join(lines)

def ordered_opcodes(a,b):
    """Minimum edit alignment, preferring nearby positions and substitutions."""
    n,m=len(a),len(b)
    if max(n,m)>4000: raise ValueError("Lời quá dài.")
    trace=[bytearray(m+1) for _ in range(n+1)]
    prev=[float(j) for j in range(m+1)]
    for j in range(1,m+1): trace[0][j]=2
    for i in range(1,n+1):
        cur=[float(i)]+[0.0]*m; trace[i][0]=1
        for j in range(1,m+1):
            # Tiny position penalty breaks ties between repeated choruses.
            diag=prev[j-1]+(0 if a[i-1]==b[j-1] else 1.05)+0.12*abs((i-.5)/max(1,n)-(j-.5)/max(1,m))
            up=prev[j]+1; left=cur[j-1]+1
            if diag<=min(up,left): cur[j]=diag; trace[i][j]=0
            elif up<=left: cur[j]=up; trace[i][j]=1
            else: cur[j]=left; trace[i][j]=2
        prev=cur
    ops=[]; i=n; j=m
    while i or j:
        op=trace[i][j]
        if i and j and op==0:
            ops.append(("equal" if a[i-1]==b[j-1] else "replace",i-1,i,j-1,j)); i-=1; j-=1
        elif i and (not j or op==1): ops.append(("delete",i-1,i,j,j)); i-=1
        else: ops.append(("insert",i,i,j-1,j)); j-=1
    groups=[]
    for tag,a0,a1,b0,b1 in reversed(ops):
        # Combine adjacent edits into one local interval, not distant repetitions.
        if groups and (groups[-1][0]==tag or (groups[-1][0]!="equal" and tag!="equal")):
            old,x,y,z,t=groups.pop()
            groups.append((tag if tag==old else "replace",x,a1,z,b1))
        else: groups.append((tag,a0,a1,b0,b1))
    return groups

def corrected_words(base,text,total=None):
    """Map edits locally between matching words; never shift all later timestamps."""
    new=tokens(text)
    if not new: raise ValueError("Lời chính thức không được để trống.")
    old_keys=[compare_key(w["word"]) for w in base]
    new_keys=[compare_key(m.group()) for m in new]
    # Preserve explicit newline boundaries independently of word timing.
    line_ids=[text.count("\n",0,m.start()) for m in new]
    if old_keys==new_keys:
        return [dict(w,word=m.group(),line=line_ids[i]) for i,(w,m) in enumerate(zip(base,new))]
    result=[]
    limit=round((total if total is not None else base[-1]["end"])*100)
    def put(w,j,review=False):
        w=dict(w); word=new[j].group()
        if word!=w["word"].strip(): w.update(word=word,text_source="manual")
        if review: w.update(needs_review=True,timing_source="estimated_edit")
        result.append(w)
    for tag,a,b,c,d in ordered_opcodes(old_keys,new_keys):
        if tag=="delete": continue
        if tag=="equal" or (tag=="replace" and b-a==d-c):
            for i,j in zip(range(a,b),range(c,d)): put(base[i],j)
            continue
        lo=round(base[a-1]["end"]*100) if a else 0
        hi=round(base[b]["start"]*100) if b<len(base) else limit
        if b>a:
            start=max(lo,round(base[a]["start"]*100))
            end=min(hi,round(base[b-1]["end"]*100))
        else:
            start=lo; end=hi
        n=d-c
        if end-start<n:
            start=lo; end=hi
        if end-start<n:
            raise ValueError("Không đủ khoảng thời gian để thêm chữ ở vị trí "+str(c+1)+". Hãy chỉnh timing của chữ lân cận trước.")
        for j in range(n):
            x=start+(end-start)*j//n; y=start+(end-start)*(j+1)//n
            result.append(dict(word=new[c+j].group(),start=x/100,end=y/100,text_source="manual",timing_source="estimated_edit",needs_review=True))
    if len(result)!=len(new): raise ValueError("Số chữ sau căn chỉnh không khớp.")
    for i,w in enumerate(result): w["line"]=line_ids[i]
    return result

def suggest_section_boundary(words,split,gaps,minimum=7):
    """Suggest only nearby internal vocal gaps; never silently choose ambiguous gaps."""
    start=float(words[split]["start"])
    end=float(words[split]["end"])
    prev=float(words[split-1]["end"])
    candidates=[]
    for a,b in gaps:
        if b-a<minimum or b<=start or a>max(end,start+12) or a<prev-12 or b>start+90:
            continue
        score=abs(a-start)+.25*abs(a-prev)
        candidates.append((score,float(a),float(b)))
    candidates.sort()
    if not candidates or (len(candidates)>1 and candidates[1][0]-candidates[0][0]<5):
        return None
    return candidates[0][1:]

def segment_retime(words,split,end1,start2,end2):
    """Explicit section boundary: keep unaffected words, re-time only conflicting prefix/suffix."""
    if not 0<split<len(words) or not 0<=end1<start2<end2:
        raise ValueError("Mốc phân đoạn không hợp lệ.")
    result=[dict(w) for w in words]
    # First section: only repair the suffix crossing the confirmed end.
    left=next((i for i,w in enumerate(result[:split]) if w["end"]>end1),split)
    # Second section: repair the prefix starting before the confirmed onset.
    right=split
    while right<len(result) and result[right]["start"]<start2: right+=1
    # When moving a section onset, include its first full lyric line.
    # Otherwise the first surviving word may start exactly at the new onset,
    # leaving no room for the preceding words.
    if abs(result[split]["start"]-start2)>.005 or right>split:
        line=result[split].get("line")
        line_end=split+1
        if line is not None:
            while line_end<len(result) and result[line_end].get("line")==line and not result[line_end].get("section_start_id"):
                line_end+=1
        else:
            # Legacy projects: use at most eight words, stopping at a natural gap.
            while line_end<min(len(result),split+8) and not result[line_end].get("section_start_id") and result[line_end]["start"]-result[line_end-1]["end"]<.8:
                line_end+=1
        right=max(right,line_end)
        # Prefer at least 0.12s per word; expand by complete lines only if needed.
        while right<len(result) and result[right]["start"]-start2 < .12*(right-split):
            if result[right].get("section_start_id"):
                raise ValueError("Mốc mới quá gần phân đoạn tiếp theo.")
            next_line=result[right].get("line")
            right+=1
            if next_line is not None:
                while right<len(result) and result[right].get("line")==next_line and not result[right].get("section_start_id"):
                    right+=1
        if any(w.get("section_start_id") for w in result[split+1:right]):
            raise ValueError("Mốc mới vượt sang phân đoạn tiếp theo.")
    def distribute(a,b,lo,hi):
        n=b-a
        if not n: return
        x,y=round(lo*100),round(hi*100)
        if y-x<n: raise ValueError("Khoảng phân đoạn quá ngắn cho số chữ cần sửa.")
        for k,i in enumerate(range(a,b)):
            result[i].update(start=(x+(y-x)*k//n)/100,end=(x+(y-x)*(k+1)//n)/100,timing_source="estimated_edit",needs_review=True)
    if left<split:
        lo=result[left-1]["end"] if left else result[0]["start"]
        distribute(left,split,lo,end1)
    if right>split:
        hi=min(end2,result[right]["start"]) if right<len(result) else end2
        # Do not stretch the last word into an instrumental pause at line end.
        old_end=float(result[right-1]["end"])
        if old_end-start2>=.12*(right-split):
            hi=min(hi,old_end)
        if hi-start2<.12*(right-split):
            raise ValueError("Không đủ thời gian để căn cả câu đầu đoạn tại mốc này.")
        distribute(split,right,start2,hi)
    if any(not 0<=w["start"]<w["end"]<=end2 or (i and result[i-1]["end"]>w["start"]+1e-8) for i,w in enumerate(result)):
        raise ValueError("Mốc phân đoạn chồng lời hoặc vượt thời lượng.")
    return result

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def atomic(path,data):
    tmp=path.with_name(path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
        os.replace(tmp,path)
    finally: tmp.unlink(missing_ok=True)

def open_compare(studio,p):
    from studio import normalize_words,duration
    raw_path=p/"words.json"; dest=p/"words.reference.json"; saved=p/"reference_lyrics.json"
    try:
        total=duration(p/"beat.wav")
        raw,_=normalize_words(read_json(raw_path),total)
        # Old projects may contain multi-token ASR segments; require explicit timing review rather than invent slots.
        if any(len(tokens(w["word"]))!=1 for w in raw): raise ValueError("Dữ liệu AI có mốc chứa nhiều chữ. Hãy chỉnh trong Timeline trước.")
        base=raw
        if dest.exists():
            previous=read_json(dest)
            # Resume corrections and manual timing only if explicitly saved by this editor
            # or if the old text has the same slot count and identical timing.
            if previous and (all(w.get("proofread_asr") for w in previous) or (len(previous)==len(raw) and all(abs(float(x["start"])-y["start"])<.011 and abs(float(x["end"])-y["end"])<.011 for x,y in zip(previous,raw)))):
                base,_=normalize_words(previous,total)
        if any(len(tokens(w["word"]))!=1 for w in base): raise ValueError("Bản đã lưu có mốc chứa nhiều chữ.")
        manual=""
        if saved.exists():
            old=read_json(saved)
            if old.get("kind")=="txt": manual=old.get("text","")
    except Exception as e:
        messagebox.showerror("Đối chiếu lời",str(e)); return
    win=tk.Toplevel(studio.root); win.title("Nhập và đối chiếu lời — Karaoke AI Studio"); win.geometry("1200x740"); win.minsize(760,480); win.transient(studio.root); win.grab_set(); win.configure(bg="#252b30")
    top=ttk.Frame(win,padding=10); top.pack(fill="x")
    ttk.Label(top,text="ĐỐI CHIẾU LỜI BÀI HÁT",font=("Segoe UI",15,"bold")).pack(anchor="w")
    ttk.Label(top,text="Bản bên phải dùng để xuất karaoke. Enter để ngắt câu, giữ nguyên timing. Bôi vàng = khác biệt; sửa, thêm hoặc xóa chữ bên phải; kiểm tra mốc ước tính. Bên trái chỉ là lời tham khảo.",wraplength=1000).pack(anchor="w",pady=5)
    pane=ttk.Panedwindow(win,orient="horizontal")
    def panel(title):
        f=ttk.Frame(pane,padding=5); pane.add(f,weight=1)
        ttk.Label(f,text=title,font=("Segoe UI",11,"bold")).pack(anchor="w",pady=4)
        body=ttk.Frame(f); body.pack(fill="both",expand=True)
        t=tk.Text(body,wrap="word",undo=True,font=("Segoe UI",13),padx=10,pady=10,bg="#272e34",fg="#e0e5e9",insertbackground="#e0e5e9",selectbackground="#42665c",selectforeground="#f0f2f1",relief="flat",highlightthickness=1,highlightbackground="#58636c",highlightcolor="#91b3a8")
        sb=ttk.Scrollbar(body,command=t.yview); t.configure(yscrollcommand=sb.set); sb.pack(side="right",fill="y"); t.pack(fill="both",expand=True)
        t.tag_configure("diff",background="#c7ad58",foreground="#20262a")
        return t
    left=panel("01 / LỜI NHẬP THỦ CÔNG"); right=panel("02 / LỜI AI — BẢN DÙNG CHO KARAOKE")
    left.insert("1.0",manual); right.insert("1.0",format_words(base))
    left.edit_reset(); right.edit_reset()
    status=tk.StringVar(); current=tk.StringVar(); bar=ttk.Frame(win,padding=10); bar.pack(side="bottom",fill="x")
    ttk.Label(bar,textvariable=status,wraplength=1000).pack(anchor="w")
    ttk.Label(bar,textvariable=current).pack(anchor="w")
    actions=ttk.Frame(bar); actions.pack(fill="x",pady=6)
    state={"diffs":[],"cursor":-1,"job":None}
    def contents(t): return t.get("1.0","end-1c")
    def mark(t,ms,a,b):
        if a<b: t.tag_add("diff",f"1.0+{ms[a].start()}c",f"1.0+{ms[b-1].end()}c")
    def refresh():
        state["job"]=None
        a,b=contents(left),contents(right); lt,rt=tokens(a),tokens(b)
        for t in (left,right): t.tag_remove("diff","1.0","end")
        ds=differences(a,b) if lt else []
        for _,i,j,k,l in ds: mark(left,lt,i,j); mark(right,rt,k,l)
        state["diffs"]=ds; state["cursor"]=-1
        status.set(f"Thủ công: {len(lt)} chữ | AI: {len(rt)}/{len(base)} mốc | {len(ds)} vùng khác biệt"+(" | Số chữ thay đổi: sẽ cập nhật mốc tại vùng sửa" if len(rt)!=len(base) else ""))
    def changed(event):
        t=event.widget
        if not t.edit_modified(): return
        t.edit_modified(False)
        if state["job"] is not None: win.after_cancel(state["job"])
        state["job"]=win.after(220,refresh)
    def next_diff():
        ds=state["diffs"]
        if not ds: return
        state["cursor"]=(state["cursor"]+1)%len(ds)
        _,a,b,c,d=ds[state["cursor"]]
        for t,i,j in ((left,a,b),(right,c,d)):
            ms=tokens(contents(t))
            if not ms: continue
            pos=ms[min(i,len(ms)-1)].start(); idx=f"1.0+{pos}c"
            t.see(idx); t.mark_set("insert",idx); t.tag_remove("sel","1.0","end")
            if i<j: t.tag_add("sel",idx,f"1.0+{ms[j-1].end()}c")
        right.focus_set()
    def copy_diff():
        ds=state["diffs"]; idx=state["cursor"]
        if not 0<=idx<len(ds): return
        _,a,b,c,d=ds[idx]
        if b-a!=d-c or a==b:
            messagebox.showwarning("Giữ timing","Hai vùng không cùng số chữ. Hãy sửa từng chữ bên AI; không tự thêm/xóa mốc.",parent=win); return
        lt,rt=tokens(contents(left)),tokens(contents(right))
        # Replace each slot separately, preserving line breaks.
        for i in range(d-c-1,-1,-1):
            m=rt[c+i]; right.replace(f"1.0+{m.start()}c",f"1.0+{m.end()}c",lt[a+i].group())
        refresh()
    def import_text():
        f=filedialog.askopenfilename(parent=win,filetypes=[("Lời TXT","*.txt"),("Tất cả","*.*")])
        if f:
            try:
                val=Path(f).read_text(encoding="utf-8-sig"); left.delete("1.0","end"); left.insert("1.0",val); refresh()
            except Exception as e: messagebox.showerror("Nhập lời",str(e),parent=win)
    def show_time(event=None):
        ms=tokens(contents(right))
        pos=len(right.get("1.0","insert"))
        i=next((i for i,m in enumerate(ms) if m.start()<=pos<=m.end()),None)
        if i is not None and len(ms)==len(base):
            w=base[i]; current.set(f"Mốc chữ {i+1}: {w['start']:.2f} – {w['end']:.2f} giây")
        else: current.set("")
    def save():
        try:
            result=corrected_words(base,contents(right),total)
            from alignment_guard import coverage_gaps
            gaps=coverage_gaps(result,raw)
            if gaps: raise ValueError("Phát hiện vùng mất timestamp dù AI gốc có lời: "+str(gaps)+". Bấm Sửa timestamp trước khi lưu.")
            estimated=sum(w.get("timing_source")=="estimated_edit" and w.get("needs_review") for w in result)
            if estimated and not messagebox.askyesno("Kiểm tra timing",f"Có {estimated} chữ dùng mốc ước tính. Lưu lời chính thức và kiểm tra những chữ này trong Timeline?",parent=win): return
            for w in result: w["proofread_asr"]=True
            # Matching words retain their original timing; edited spans are local.
            if dest.exists(): shutil.copyfile(dest,p/("words.reference.before_proofread_"+uuid.uuid4().hex+".json"))
            atomic(saved,{"kind":"txt","text":contents(left)})
            atomic(dest,result)
            if state.get("manual_breaks"):
                from editor_settings import load_settings,save_settings
                settings=load_settings(p)
                for span in state["manual_breaks"]:
                    if span not in settings["manual_interludes"]: settings["manual_interludes"].append(span)
                if not settings["interlude"]: settings["interlude"]=7
                save_settings(p,settings)
            for name in ("preview.json","preview_vertical.json"): (p/name).unlink(missing_ok=True)
            messagebox.showinfo("Đã lưu",f"Đã lưu {len(result)} chữ từ bản AI. Mốc chữ không đổi được giữ lại; kiểm tra chữ có mốc ước tính trong Timeline.",parent=win)
            win.destroy()
        except Exception as e: messagebox.showerror("Lưu lời",str(e),parent=win)
    def repair_timing():
        if not messagebox.askyesno("Sửa timestamp", "Giữ nguyên toàn bộ chữ bên phải và ghép lại timestamp từ AI gốc? Các mốc chỉnh tay trước đó có thể thay đổi.",parent=win): return
        try:
            result=corrected_words(raw,contents(right),total)
            from alignment_guard import coverage_gaps
            gaps=coverage_gaps(result,raw)
            if gaps: raise ValueError("Còn vùng nghi thiếu lời: "+str(gaps)+"; chưa thay mốc đang dùng.")
            base[:]=result
            current.set("Đã ghép lại mốc từ AI gốc. Nghe kiểm tra rồi lưu lời chính thức.")
            refresh()
        except Exception as e: messagebox.showerror("Sửa timestamp",str(e),parent=win)
    def split_sections():
        from tkinter import simpledialog
        try:
            ms=tokens(contents(right))
            pos=len(right.get("1.0","insert"))
            split=next((i for i,m in enumerate(ms) if m.start()<=pos<m.end() or m.start()>=pos),None)
            if split is None or split==0: raise ValueError("Đặt con trỏ ngay đầu chữ đầu tiên của đoạn hát 2 bên phải.")
            words=corrected_words(base,contents(right),total)
            from editor_settings import load_settings
            settings=load_settings(p)
            minimum=settings.get("interlude") or 7
            suggestion=suggest_section_boundary(words,split,settings.get("_vocal_gaps",[]),minimum)
            if suggestion:
                a,b=suggestion
                choice=messagebox.askyesnocancel("Phân đoạn tự động",f"Vocal gợi ý nhạc dạo: {a:.2f} – {b:.2f} giây.\\nChữ {ms[split].group()} bắt đầu tại khoảng {b:.2f}s.\\nYes: dùng mốc gợi ý; No: chỉnh mốc; Cancel: hủy.",parent=win)
                if choice is None: return
            else:
                choice=False
                a=words[split-1]["end"]; b=words[split]["start"]
                messagebox.showinfo("Phân đoạn","Chưa tìm được một khoảng nhạc dạo đủ tin cậy gần chữ đã chọn. Có thể chỉnh mốc gợi ý hoặc hủy.",parent=win)
            if not choice:
                a=simpledialog.askfloat("Tách phân đoạn",f"Đoạn 1 kết thúc (giây):",initialvalue=a,parent=win,minvalue=0,maxvalue=total)
                if a is None: return
                b=simpledialog.askfloat("Tách phân đoạn",f"Chữ {ms[split].group()} bắt đầu hát (giây):",initialvalue=max(a,b),parent=win,minvalue=a,maxvalue=total)
                if b is None: return
            result=segment_retime(words,split,a,b,total)
            result[split]["section_start_id"]=result[split].get("section_start_id") or uuid.uuid4().hex
            result[split]["section_previous_end"]=a
            result[split]["section_break_start"]=b
            base[:]=result
            state.setdefault("manual_breaks",[]).append([a,b])
            current.set(f"Đã tách đoạn tại chữ {ms[split].group()}: {a:.2f}–{b:.2f}s. Nhấn Lưu lời chính thức.")
            refresh()
        except Exception as e: messagebox.showerror("Tách phân đoạn",str(e),parent=win)
    def reset():
        if messagebox.askyesno("Khôi phục","Bỏ chỉnh sửa bên AI chưa lưu và lấy lại dữ liệu AI gốc?",parent=win):
            base[:]=raw; right.delete("1.0","end"); right.insert("1.0",format_words(base)); refresh()
    for t in (left,right):
        t.edit_modified(False); t.bind("<<Modified>>",changed)
    right.bind("<ButtonRelease-1>",show_time); right.bind("<KeyRelease>",show_time)
    for label,fn in [("Nhập TXT",import_text),("Khác biệt tiếp theo",next_diff),("Chép vùng tương ứng →",copy_diff),("Nghe nhạc gốc",studio.listen_original),("Sửa timestamp",repair_timing),("Tách phân đoạn",split_sections),("Lấy lại AI gốc",reset)]:
        ttk.Button(actions,text=label,command=fn).pack(side="left",padx=3)
    ttk.Button(top,text="TÁCH PHÂN ĐOẠN",command=split_sections).pack(anchor="e")
    ttk.Button(top,text="LƯU LỜI CHÍNH THỨC",command=save).pack(anchor="e",pady=(0,5))
    ttk.Button(actions,text="Lưu lời chính thức",command=save).pack(side="right",padx=3)
    win.bind("<Control-s>",lambda event: save())
    pane.pack(fill="both",expand=True,padx=10)
    refresh()
