"""Optional Qt timeline editor; retains the existing local AI processing window."""
import sys, json, math, shutil, wave, array, copy, os, uuid
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QTimer, Signal, QItemSelectionModel
from PySide6.QtGui import QColor, QPainter, QPen, QKeySequence, QShortcut, QPixmap
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QSplitter,QListWidget,QLabel,QPushButton,QComboBox,QDoubleSpinBox,QFileDialog,QMessageBox,QSlider,QInputDialog,QCheckBox,QTabWidget,QScrollArea,QAbstractItemView,QSizePolicy)
from PySide6.QtMultimedia import QMediaPlayer,QAudioOutput,QVideoSink
from editor_settings import load_settings,save_settings,background,VIDEO,IMAGE

def read_peaks(path, bins=2400):
    with wave.open(str(path),"rb") as f:
        n=f.getnframes(); width=f.getsampwidth()
        if width!=2: return []
        step=max(1,math.ceil(n/bins)); out=[]
        while True:
            data=f.readframes(step)
            if not data: break
            a=array.array("h",data)
            out.append(max((abs(x) for x in a),default=0)/32768)
        return out

class Timeline(QWidget):
    selected=Signal(int)
    seek=Signal(float)
    edited=Signal(int,float,float)
    def __init__(self,editor):
        super().__init__(); self.e=editor; self.setMinimumHeight(180); self.drag=None
    def x(self,t): return 8+(t-self.e.left)*max(1,self.width()-16)/self.e.span
    def t(self,x): return self.e.left+(x-8)*self.e.span/max(1,self.width()-16)
    def paintEvent(self,event):
        p=QPainter(self); p.fillRect(self.rect(),QColor("#10151c"))
        e=self.e
        step=max(1,round(e.span/8))
        for t in range(int(e.left),int(e.left+e.span)+1,step):
            x=int(self.x(t)); p.setPen(QColor("#35404b")); p.drawLine(x,20,x,self.height()); p.setPen(QColor("#aab7c4")); p.drawText(x+2,15,str(t)+"s")
        for peaks,y,color in [(e.peaks,46,"#8c79c8"),(e.vocal_peaks,83,"#36ad99")]:
            p.setPen(QColor(color))
            for i,v in enumerate(peaks):
                x=int(self.x(i*e.total/max(1,len(peaks))))
                if 0<=x<=self.width(): p.drawLine(x,int(y-v*16),x,int(y+v*16))
        selected=set(e.selected_ids())
        for i,w in enumerate(e.words):
            x=int(self.x(w["start"])); right=int(self.x(w["end"]))
            if right<0 or x>self.width(): continue
            y=108+30*(int(w.get("line") or 0)%2)
            p.fillRect(x,y,max(2,right-x),26,QColor("#23966b" if i in selected else "#85533b" if e.bad(w) else "#394957"))
            p.setPen(QColor("#ffffff")); p.drawText(x+3,y+17,w["word"] if right-x>12 else "")
        p.setPen(QPen(QColor("#52efac"),2)); x=int(self.x(e.player.position()/1000)); p.drawLine(x,20,x,self.height())
    def mousePressEvent(self,event):
        x=event.position().x(); y=event.position().y()
        if y>=108:
            matches=[(i,w) for i,w in enumerate(self.e.words) if 108+30*(int(w.get("line") or 0)%2)<=y<134+30*(int(w.get("line") or 0)%2) and self.x(w["start"])-4<=x<=self.x(w["end"])+4]
            if matches:
                i,w=min(matches,key=lambda pair:abs(self.x(pair[1]["start"])-x))
                mode="start" if abs(x-self.x(w["start"]))<=6 else "end" if abs(x-self.x(w["end"]))<=6 else "move"
                self.drag=(i,mode,self.t(x),w["start"],w["end"]); self.selected.emit(i); return
        self.seek.emit(max(0,min(self.e.total,self.t(x))))
    def mouseReleaseEvent(self,event):
        if self.drag:
            i,mode,t,a,b=self.drag; self.drag=None; d=self.t(event.position().x())-t
            if abs(d)<0.015: return
            self.edited.emit(i,a+d if mode!="end" else a,b+d if mode!="start" else b)

class Preview(QWidget):
    def __init__(self,e):
        super().__init__(); self.e=e; self.image=QPixmap(); self.setMinimumHeight(180)
    def paintEvent(self,event):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QFont
        p=QPainter(self); p.fillRect(self.rect(),QColor("#10151c"))
        e=self.e; ratio=9/16 if e.settings["vertical"] else 16/9
        w=min(self.width(),self.height()*ratio); h=w/ratio
        x=(self.width()-w)/2; y=(self.height()-h)/2
        area=QRectF(x,y,w,h); p.fillRect(area,QColor("#172338")); p.setClipRect(area)
        if not self.image.isNull():
            src=self.image.scaled(round(w),round(h),Qt.AspectRatioMode.KeepAspectRatioByExpanding,Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(round(x+(w-src.width())/2),round(y+(h-src.height())/2),src)
        t=e.player.position()/1000
        groups=[]
        for word in e.words:
            if not groups or groups[-1][-1].get("line")!=word.get("line") or (word.get("line") is None and (len(groups[-1])>=8 or word["start"]-groups[-1][-1]["end"]>1.5)): groups.append([])
            groups[-1].append(word)
        starts=[g[0]["start"] for g in groups]; ends=[g[-1]["end"] for g in groups]; shows=[]
        for i,start in enumerate(starts):
            show=max(0,start-max(4,e.settings["countdown"]))
            if i: show=min(show,starts[i-1])
            if i>=2: show=max(show,ends[i-2])
            shows.append(show)
        scale=w/(1080 if e.settings["vertical"] else 1920)
        for i,g in enumerate(groups):
            hold=max(ends[i],min(ends[i]+4,shows[i+2])) if i+2<len(groups) else ends[i]+2
            if not shows[i]<=t<hold: continue
            plain=" ".join(v["word"].strip() for v in g)
            fs=min(e.settings["size"],max(18,int(((1080 if e.settings["vertical"] else 1920)-160)/(max(1,len(plain))*.72))))
            f=QFont(e.settings["font"]); f.setBold(True); f.setPixelSize(max(8,round(fs*scale))); p.setFont(f)
            fm=p.fontMetrics(); xx=x+(w-fm.horizontalAdvance(plain))/2; yy=y+h-(245 if i%2==0 else 145)*scale
            for word in g:
                text=word["word"].strip(); tw=fm.horizontalAdvance(text)
                p.setPen(QColor("#101010")); p.drawText(round(xx+1),round(yy+1),text)
                p.setPen(QColor(e.settings["inactive"])); p.drawText(round(xx),round(yy),text)
                fraction=max(0,min(1,(t-word["start"])/max(.01,word["end"]-word["start"])))
                if fraction:
                    p.save(); p.setClipRect(QRectF(xx,yy-fm.ascent(),tw*fraction,fm.height()),Qt.ClipOperation.IntersectClip); p.setPen(QColor(e.settings["active"])); p.drawText(round(xx),round(yy),text); p.restore()
                xx+=tw+fm.horizontalAdvance(" ")
        if starts and 0<starts[0]-t<=e.settings["countdown"]:
            f=QFont(e.settings["font"]); f.setBold(True); f.setPixelSize(max(16,round(64*scale))); p.setFont(f); p.setPen(QColor(e.settings["active"]))
            p.drawText(QRectF(x,y+h-420*scale,w,90*scale),Qt.AlignmentFlag.AlignCenter,str(math.ceil(starts[0]-t)))
class Editor(QMainWindow):
    def __init__(self,project):
        super().__init__()
        from studio import duration, normalize_words
        self.p=Path(project); self.src=self.p/"words.reference.json"
        raw=self.src if self.src.exists() else self.p/"words.json"
        self.total=duration(self.p/"beat.wav")
        self.words,_=normalize_words(json.loads(raw.read_text(encoding="utf-8-sig")),self.total)
        self.history=[]; self.future=[]; self.dirty=False; self.index=0; self.left=0.; self.span=min(20.,self.total); self.updating=False; self.loop_range=None; self.tap_marks=[]; self.tap_ids=[]
        self.peaks=[]; self.vocal_peaks=[]; self.settings=load_settings(self.p); self.video_path=None
        self.setWindowTitle("Karaoke AI Studio V0.13 — "+self.p.name); self.resize(1200,720); self.setMinimumSize(760,480)
        self.player=QMediaPlayer(self); self.audio=QAudioOutput(self); self.player.setAudioOutput(self.audio)
        self.video=QMediaPlayer(self); self.sink=QVideoSink(self); self.video.setVideoSink(self.sink); self.sink.videoFrameChanged.connect(self.video_frame)
        self.video.errorOccurred.connect(lambda *a:self.statusBar().showMessage("Lỗi video nền: "+self.video.errorString()))
        central=QWidget(); self.setCentralWidget(central); layout=QVBoxLayout(central); layout.setContentsMargins(6,6,6,6); layout.setSpacing(5)
        toolbar=QHBoxLayout(); layout.addLayout(toolbar)
        def button(row,text,fn):
            b=QPushButton(text); b.clicked.connect(fn); row.addWidget(b); return b
        button(toolbar,"Lưu timing",self.save); button(toolbar,"Hoàn tác",self.undo); button(toolbar,"Làm lại",self.redo)
        button(toolbar,"Về chữ đầu",lambda:self.select(0,True)); button(toolbar,"Chữ nghi sai tiếp theo",self.next_bad)
        toolbar.addStretch(); button(toolbar,"Toàn màn hình (F11)",self.toggle_fullscreen)
        vertical_split=QSplitter(Qt.Orientation.Vertical); layout.addWidget(vertical_split,1); vertical_split.setChildrenCollapsible(False)
        split=QSplitter(); vertical_split.addWidget(split); split.setChildrenCollapsible(False)
        self.lst=QListWidget(); self.lst.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection); split.addWidget(self.lst); self.lst.currentRowChanged.connect(lambda i:self.select(i,True))
        mid=QWidget(); ml=QVBoxLayout(mid); split.addWidget(mid)
        self.preview=Preview(self); ml.addWidget(self.preview,1)
        controls=QHBoxLayout(); ml.addLayout(controls); button(controls,"Phát / dừng",self.toggle); button(controls,"Nghe đoạn đã chọn",self.listen)
        self.time_label=QLabel("0.00s"); controls.addWidget(self.time_label)
        self.audio_select=QComboBox(); self.audio_select.addItems(["Nhạc gốc","Vocal","Beat"]); controls.addWidget(self.audio_select); self.audio_select.currentIndexChanged.connect(self.change_audio)
        tabs=QTabWidget(); tabs.setMinimumWidth(250); split.addWidget(tabs)
        def tab(name):
            scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setMinimumHeight(0)
            content=QWidget(); box=QVBoxLayout(content); box.setContentsMargins(7,7,7,7); box.setSpacing(5)
            scroll.setWidget(content); tabs.addTab(scroll,name); return box
        rl=tab("Timing"); rl.addWidget(QLabel("CHỈNH THỜI GIAN TỪNG CHỮ"))
        self.word_label=QLabel(); rl.addWidget(self.word_label)
        self.a=QDoubleSpinBox(); self.b=QDoubleSpinBox()
        for label,spin in [("Bắt đầu (giây)",self.a),("Kết thúc (giây)",self.b)]:
            rl.addWidget(QLabel(label)); spin.setRange(0,self.total); spin.setDecimals(2); spin.setSingleStep(.05); rl.addWidget(spin)
        button(rl,"Áp dụng chữ đã chọn",lambda:self.edit(self.index,self.a.value(),self.b.value()))
        self.warning=QLabel(); self.warning.setWordWrap(True); rl.addWidget(self.warning)
        hint=QLabel("Kéo giữa khối chữ để dịch; kéo cạnh để chỉnh độ dài."); hint.setWordWrap(True); rl.addWidget(hint)
        self.record=QCheckBox("Ghi nhịp bằng Space (mốc bắt đầu)"); rl.addWidget(self.record)
        button(rl,"Nghe lặp vùng đã chọn",self.listen_loop)
        button(rl,"Dừng nghe lặp",self.stop_loop)
        button(rl,"Dịch thời gian nhóm chữ",self.shift_selected)
        button(rl,"Chọn cả câu hiện tại",self.select_line)
        button(rl,"Bắt đầu ghi nhịp nhóm",self.begin_tap)
        button(rl,"Hủy ghi nhịp",self.cancel_tap)
        self.tap_label=QLabel(""); self.tap_label.setWordWrap(True); rl.addWidget(self.tap_label); rl.addStretch()
        rl=tab("Thiết kế"); rl.addWidget(QLabel("THIẾT KẾ KARAOKE"))
        self.mode=QComboBox(); self.mode.addItems(["Nền trơn","Ảnh nền","Video tải lên","Video gốc"]); self.mode.setCurrentIndex(["solid","image","video","original"].index(self.settings["mode"])); rl.addWidget(self.mode)
        self.mode.currentIndexChanged.connect(self.set_mode)
        button(rl,"Chọn ảnh / video nền",self.choose_background)
        button(rl,"Import video gốc",self.import_original)
        self.ratio=QCheckBox("Video dọc 9:16"); self.ratio.setChecked(self.settings["vertical"]); rl.addWidget(self.ratio); self.ratio.toggled.connect(lambda v:self.setting("vertical",v))
        for label,k,lo,hi in [("Đếm ngược (giây)","countdown",0,10),("Cỡ chữ","size",24,100)]:
            rl.addWidget(QLabel(label)); spin=QDoubleSpinBox(); spin.setDecimals(0); spin.setRange(lo,hi); spin.setValue(self.settings[k]); spin.valueChanged.connect(lambda v,k=k:self.setting(k,int(v))); rl.addWidget(spin)
            if k=="size": self.size_spin=spin
        button(rl,"Font chữ",self.choose_font); button(rl,"Màu đang hát",lambda:self.choose_color("active")); button(rl,"Màu chưa hát",lambda:self.choose_color("inactive"))
        rl.addStretch()
        rl=tab("Mẫu")
        for name,font,size,active,inactive in [("Vàng cổ điển","Arial",64,"#FFDD00","#FFFFFF"),("Xanh hiện đại","Arial",70,"#34D399","#FFFFFF"),("Song ca hồng","Arial",68,"#FF83BC","#FFFFFF"),("Chữ lớn dễ đọc","Arial",88,"#FFE45E","#FFFFFF")]:
            button(rl,name,lambda checked=False,f=font,z=size,a=active,b=inactive:self.preset(f,z,a,b))
        rl.addStretch(); split.setSizes([240,700,290])
        lower=QWidget(); lower.setMinimumHeight(225); lower_layout=QVBoxLayout(lower); lower_layout.setContentsMargins(0,0,0,0); lower_layout.setSpacing(3); vertical_split.addWidget(lower)
        nav=QHBoxLayout(); lower_layout.addLayout(nav)
        button(nav,"− Thu nhỏ",lambda:self.zoom(1.5)); button(nav,"+ Phóng to",lambda:self.zoom(1/1.5))
        self.scroll=QSlider(Qt.Orientation.Horizontal); self.scroll.setRange(0,max(0,round((self.total-self.span)*100))); nav.addWidget(self.scroll,1)
        self.scroll.valueChanged.connect(self.scroll_changed)
        self.timeline=Timeline(self); lower_layout.addWidget(self.timeline,1); vertical_split.setStretchFactor(0,3); vertical_split.setStretchFactor(1,1); vertical_split.setSizes([480,245]); self.timeline.selected.connect(self.select_from_timeline); self.lst.itemSelectionChanged.connect(self.timeline.update); self.timeline.seek.connect(self.seek); self.timeline.edited.connect(self.edit)
        self.player.positionChanged.connect(self.tick)
        self.player.errorOccurred.connect(lambda *args:self.statusBar().showMessage("Lỗi phát: "+self.player.errorString()))
        self.stop_at=None
        for key,fn in [("Space",self.space),("Ctrl+S",self.save),("Ctrl+Z",self.undo),("Ctrl+Y",self.redo),("F11",self.toggle_fullscreen),("Esc",self.escape_action)]:
            QShortcut(QKeySequence(key),self,activated=fn)
        self.refresh(); self.select(0); self.change_audio(0)
        self.apply_background(); self.player.playbackStateChanged.connect(self.sync_video_state)
        self.repaint_timer=QTimer(self); self.repaint_timer.setInterval(33); self.repaint_timer.timeout.connect(self.preview.update); self.repaint_timer.start()
        QTimer.singleShot(100,self.load_peaks)
    def toggle_fullscreen(self):
        if self.isFullScreen(): self.showMaximized()
        else: self.showFullScreen()
    def escape_action(self):
        if self.tap_ids: self.cancel_tap()
        elif self.isFullScreen(): self.showMaximized()
        else: self.stop_loop()
    def selected_ids(self):
        return sorted({self.lst.row(x) for x in self.lst.selectedItems()}) or [self.index]
    def select_line(self):
        line=self.words[self.index].get("line")
        ids=[i for i,w in enumerate(self.words) if w.get("line")==line] if line is not None else [self.index]
        self.lst.blockSignals(True); self.lst.clearSelection()
        for i in ids: self.lst.item(i).setSelected(True)
        self.lst.blockSignals(False); self.timeline.update()
    def commit_group(self,changes):
        candidate=copy.deepcopy(self.words)
        for i,(a,b) in changes.items():
            candidate[i].update(start=round(a,2),end=round(b,2),timing_source="manual")
        if any(not 0<=w["start"]<w["end"]<=self.total or (i and candidate[i-1]["end"]>w["start"]+1e-8) for i,w in enumerate(candidate)):
            self.statusBar().showMessage("Không áp dụng: nhóm chữ bị chồng thời gian hoặc vượt giới hạn bài."); return False
        self.history.append(copy.deepcopy(self.words)); self.history=self.history[-50:]; self.future.clear()
        self.words=candidate; self.dirty=True; self.refresh(); self.select(self.index); self.tick(self.player.position()); return True
    def shift_selected(self):
        ids=self.selected_ids()
        d,ok=QInputDialog.getDouble(self,"Dịch thời gian",f"Dịch {len(ids)} chữ (giây; âm = sớm, dương = trễ)",0,-60,60,2)
        if ok: self.commit_group({i:(self.words[i]["start"]+d,self.words[i]["end"]+d) for i in ids})
    def listen_loop(self):
        ids=self.selected_ids()
        a=max(0,min(self.words[i]["start"] for i in ids)-1); b=min(self.total,max(self.words[i]["end"] for i in ids)+1)
        self.stop_at=None; self.loop_range=(a,b); self.seek(a); self.player.play()
    def stop_loop(self):
        self.loop_range=None; self.stop_at=None; self.player.pause()
    def begin_tap(self):
        ids=self.selected_ids()
        if ids!=list(range(ids[0],ids[-1]+1)):
            return QMessageBox.information(self,"Ghi nhịp","Chọn một nhóm chữ liên tiếp.")
        self.loop_range=None; self.stop_at=None; self.tap_ids=ids; self.tap_marks=[]
        self.record.setChecked(True); self.tap_label.setText(f"Space tại đầu mỗi chữ (0/{len(ids)}), sau đó Space lần cuối khi hết chữ cuối.")
        self.seek(max(0,self.words[ids[0]]["start"]-2)); self.player.play()
    def cancel_tap(self):
        self.tap_ids=[]; self.tap_marks=[]; self.record.setChecked(False); self.tap_label.setText(""); self.player.pause()
    def capture_tap(self):
        t=round(self.player.position()/1000,2)
        if self.tap_marks and t<=self.tap_marks[-1]: return
        self.tap_marks.append(t)
        if len(self.tap_marks)<=len(self.tap_ids):
            self.tap_label.setText(f"Đã ghi {len(self.tap_marks)}/{len(self.tap_ids)} chữ; Space tại chữ tiếp theo hoặc lúc kết thúc.")
            return
        ids=self.tap_ids[:]; marks=self.tap_marks[:]; self.cancel_tap()
        changes={i:(marks[j],marks[j+1]) for j,i in enumerate(ids)}
        self.commit_group(changes)
    def preset(self,font,size,active,inactive):
        self.settings.update(font=font,size=size,active=active,inactive=inactive)
        self.dirty=True; self.preview.update(); self.statusBar().showMessage("Đã áp dụng mẫu. Nhấn Lưu timing để lưu thiết kế.")
        self.size_spin.blockSignals(True); self.size_spin.setValue(size); self.size_spin.blockSignals(False)
    def setting(self,k,v):
        self.settings[k]=v; self.dirty=True; self.preview.update()
    def set_mode(self,i):
        self.setting("mode",["solid","image","video","original"][i]); self.apply_background()
    def choose_background(self):
        f,_=QFileDialog.getOpenFileName(self,"Chọn nền","","Media (*.jpg *.jpeg *.png *.bmp *.webp *.mp4 *.mov *.mkv *.avi *.webm *.m4v)")
        if not f: return
        self.settings["path"]=f; self.mode.setCurrentIndex(2 if Path(f).suffix.lower() in VIDEO else 1); self.dirty=True; self.apply_background()
    def import_original(self):
        f,_=QFileDialog.getOpenFileName(self,"Chọn video gốc có quyền sử dụng","","Video (*.mp4 *.mov *.mkv *.avi *.webm *.m4v)")
        if not f: return
        # Keep an explicit path, without overwriting existing source files.
        self.settings["path"]=f; self.mode.setCurrentIndex(2); self.dirty=True; self.apply_background()
        self.statusBar().showMessage("Đã dùng file video gốc đã chọn làm nền; âm thanh video bị bỏ qua.")
    def choose_font(self):
        from PySide6.QtWidgets import QFontDialog
        from PySide6.QtGui import QFont
        font,ok=QFontDialog.getFont(QFont(self.settings["font"]),self)
        if ok: self.setting("font",font.family())
    def choose_color(self,k):
        from PySide6.QtWidgets import QColorDialog
        c=QColorDialog.getColor(QColor(self.settings[k]),self)
        if c.isValid(): self.setting(k,c.name())
    def apply_background(self):
        self.video.stop(); self.video.setSource(QUrl()); self.video_path=None; self.preview.image=QPixmap()
        try:
            f=background(self.p,self.settings)
            if f and f.suffix.lower() in VIDEO:
                self.video_path=f; self.video.setSource(QUrl.fromLocalFile(str(f))); self.sync_video_state(self.player.playbackState())
            elif f: self.preview.image=QPixmap(str(f))
        except (ValueError,OSError) as e: self.statusBar().showMessage(str(e))
        self.preview.update()
    def video_frame(self,frame):
        if self.video_path and frame.isValid():
            self.preview.image=QPixmap.fromImage(frame.toImage()); self.preview.update()
    def video_target(self):
        t=self.player.position(); d=self.video.duration()
        return (t%d if self.settings["mode"]=="video" else min(t,max(0,d-1))) if d>0 else t
    def sync_video_state(self,state):
        if not self.video_path: return
        self.video.setPosition(self.video_target())
        if state==QMediaPlayer.PlaybackState.PlayingState: self.video.play()
        else: self.video.pause()
    def load_peaks(self):
        for attr,path in [("peaks",self.p/"source.wav"),("vocal_peaks",self.p/"htdemucs/source/vocals.wav")]:
            try: setattr(self,attr,read_peaks(path))
            except (OSError,wave.Error): pass
        self.timeline.update()
    def bad(self,w): return w["end"]-w["start"]>3 or (w.get("timing_source")!="manual" and float(w.get("score",1))<.2)
    def refresh(self):
        self.lst.blockSignals(True); self.lst.clear()
        for w in self.words: self.lst.addItem(("⚠ " if self.bad(w) else "")+f'{w["start"]:07.2f}  {w["word"]}')
        self.lst.setCurrentRow(self.index); self.lst.blockSignals(False)
    def select(self,i,jump=False):
        if not 0<=i<len(self.words): return
        self.index=i; w=self.words[i]; self.lst.blockSignals(True); self.lst.setCurrentRow(i, QItemSelectionModel.SelectionFlag.NoUpdate); self.lst.blockSignals(False)
        self.word_label.setText(w["word"]); self.a.setValue(w["start"]); self.b.setValue(w["end"]); self.warning.setText("Cần nghe lại: thời lượng hoặc điểm khớp bất thường." if self.bad(w) else "")
        if jump: self.seek(max(0,w["start"]-1))
        self.timeline.update()
    def select_from_timeline(self,i):
        self.lst.clearSelection(); self.lst.item(i).setSelected(True); self.select(i)
    def next_bad(self):
        for j in list(range(self.index+1,len(self.words)))+list(range(self.index+1)):
            if self.bad(self.words[j]): self.select(j,True); return
        self.statusBar().showMessage("Không có cảnh báo timing.")
    def edit(self,i,a,b):
        if not 0<=i<len(self.words): return
        a=round(a,2); b=round(b,2)
        lo=self.words[i-1]["end"] if i else 0; hi=self.words[i+1]["start"] if i+1<len(self.words) else self.total
        if not lo<=a<b<=hi:
            self.statusBar().showMessage("Không hợp lệ: thời gian chồng chữ liền kề hoặc ngoài bài."); self.select(i); return
        self.history.append(copy.deepcopy(self.words)); self.future.clear(); self.words[i].update(start=a,end=b,timing_source="manual")
        self.dirty=True; self.refresh(); self.select(i); self.tick(self.player.position())
    def undo(self):
        if self.history: self.future.append(copy.deepcopy(self.words)); self.words=self.history.pop(); self.dirty=True; self.refresh(); self.select(self.index); self.tick(self.player.position())
    def redo(self):
        if self.future: self.history.append(copy.deepcopy(self.words)); self.words=self.future.pop(); self.dirty=True; self.refresh(); self.select(self.index); self.tick(self.player.position())
    def save(self):
        try:
            background(self.p,self.settings)
            if self.src.exists(): shutil.copyfile(self.src,self.p/("words.reference.timeline_"+uuid.uuid4().hex+".json"))
            tmp=self.src.with_suffix(".tmp"); tmp.write_text(json.dumps(self.words,ensure_ascii=False,indent=2),encoding="utf-8"); os.replace(tmp,self.src)
            save_settings(self.p,self.settings)
            self.dirty=False; self.statusBar().showMessage("Đã lưu. Tạo lại preview MP4 trong cửa sổ xử lý AI trước khi xuất.")
        except (OSError,ValueError) as e: QMessageBox.critical(self,"Lưu",str(e))
    def closeEvent(self,event):
        if self.dirty:
            answer=QMessageBox.question(self,"Thoát","Thoát và bỏ thay đổi chưa lưu?")
            if answer!=QMessageBox.StandardButton.Yes: event.ignore(); return
        self.player.stop(); self.video.stop(); event.accept()
    def change_audio(self,i):
        path=[self.p/"source.wav",self.p/"htdemucs/source/vocals.wav",self.p/"beat.wav"][i]
        if not path.exists(): self.statusBar().showMessage("Thiếu file âm thanh."); return
        self.loop_range=None; self.stop_at=None; self.player.stop(); self.player.setSource(QUrl.fromLocalFile(str(path.resolve())))
    def toggle(self):
        self.stop_at=None; self.loop_range=None
        if self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState: self.player.pause()
        else: self.player.play()
    def space(self):
        if self.tap_ids:
            if self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState: self.capture_tap()
            else: self.player.play()
            return
        if not self.record.isChecked(): self.toggle(); return
        if self.player.playbackState()!=QMediaPlayer.PlaybackState.PlayingState: self.player.play(); return
        i=self.index; t=self.player.position()/1000; w=self.words[i]; self.edit(i,t,t+max(.08,min(1,w["end"]-w["start"])))
        if self.words[i]["start"]==round(t,2) and i+1<len(self.words): self.select(i+1)
    def listen(self):
        self.loop_range=None
        w=self.words[self.index]; self.seek(max(0,w["start"]-1)); self.stop_at=min(self.total,w["end"]+1); self.player.play()
    def seek(self,t):
        self.player.setPosition(round(t*1000)); self.ensure_visible(t)
        if self.video_path: self.video.setPosition(self.video_target())
        self.tick(round(t*1000))
    def ensure_visible(self,t):
        if not self.left<=t<=self.left+self.span: self.scroll.setValue(round(max(0,min(self.total-self.span,t-self.span/4))*100))
    def scroll_changed(self,v): self.left=v/100; self.timeline.update()
    def zoom(self,factor):
        self.span=min(self.total,max(min(2,self.total),self.span*factor)); self.scroll.setMaximum(max(0,round((self.total-self.span)*100))); self.ensure_visible(self.player.position()/1000); self.timeline.update()
    def tick(self,ms):
        from html import escape
        t=ms/1000; self.time_label.setText(f"{t:.2f} / {self.total:.2f}s")
        if self.loop_range is not None and t>=self.loop_range[1]:
            self.player.setPosition(round(self.loop_range[0]*1000)); self.player.play(); return
        if self.stop_at is not None and t>=self.stop_at: self.player.pause(); self.stop_at=None
        if self.video_path:
            target=self.video_target()
            if abs(self.video.position()-target)>350: self.video.setPosition(target)
            if self.settings["mode"]=="video" and self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState and self.video.playbackState()!=QMediaPlayer.PlaybackState.PlayingState: self.video.play()
        self.preview.update()
        self.ensure_visible(t); self.timeline.update()

if __name__=="__main__":
    app=QApplication(sys.argv); app.setStyle("Fusion")
    app.setStyleSheet("QWidget{background:#20262e;color:#e7edf4} QPushButton{padding:5px;background:#34434c;border-radius:4px} QListWidget{background:#151a20} QDoubleSpinBox,QComboBox{background:#151a20;padding:5px}")
    try:
        p=sys.argv[1] if len(sys.argv)>1 else QFileDialog.getExistingDirectory(None,"Mở dự án karaoke")
        if p:
            w=Editor(p); w.showMaximized(); sys.exit(app.exec())
    except Exception as e: QMessageBox.critical(None,"Không mở được timeline",str(e)); sys.exit(1)
