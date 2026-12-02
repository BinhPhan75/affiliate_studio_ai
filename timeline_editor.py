"""Optional Qt timeline editor; retains the existing local AI processing window."""
import sys, json, math, shutil, wave, array, copy, os, uuid
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QTimer, Signal, QItemSelectionModel, QProcess
from PySide6.QtGui import QColor, QPainter, QPen, QKeySequence, QShortcut, QPixmap, QPainterPath
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QLineEdit,QVBoxLayout,QHBoxLayout,QSplitter,QListWidget,QLabel,QPushButton,QComboBox,QDoubleSpinBox,QFileDialog,QMessageBox,QSlider,QInputDialog,QCheckBox,QTabWidget,QScrollArea,QAbstractItemView,QSizePolicy)
from PySide6.QtMultimedia import QMediaPlayer,QAudioOutput,QVideoSink
from editor_settings import load_settings,save_settings,background,VIDEO,IMAGE,lyric_schedule,lyric_position,countdown_for,export_text,actual_font_size,countdown_y, audio_filter, display_groups
from project_library import read_presets, save_preset, atomic_json, STYLE_KEYS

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
        super().__init__(); self.e=editor; self.setMinimumHeight(235); self.drag=None
    def x(self,t): return 96+(t-self.e.left)*max(1,self.width()-104)/self.e.span
    def t(self,x): return self.e.left+(x-96)*self.e.span/max(1,self.width()-104)
    def paintEvent(self,event):
        p=QPainter(self); p.fillRect(self.rect(),QColor("#252b30"))
        e=self.e
        step=max(1,round(e.span/8))
        for t in range(int(e.left),int(e.left+e.span)+1,step):
            x=int(self.x(t)); p.setPen(QColor("#35404b")); p.drawLine(x,20,x,self.height()); p.setPen(QColor("#aab7c4")); p.drawText(x+2,15,str(t)+"s")
        for peaks,y,color in [(e.peaks,67,"#8c79c8"),(e.vocal_peaks,101,"#36ad99"),(e.beat_peaks,135,"#5b9bd5")]:
            p.setPen(QColor(color))
            for i,v in enumerate(peaks):
                x=int(self.x(i*e.total/max(1,len(peaks))))
                if 96<=x<=self.width(): p.drawLine(x,int(y-v*16),x,int(y+v*16))
        if e.video_path:
            p.fillRect(max(96,int(self.x(0))),24,max(0,min(self.width(),int(self.x(e.total)))-max(96,int(self.x(0)))),20,QColor("#345366"))
        selected=set(e.selected_ids())
        rows={id(word):i%2 for i,g in enumerate(display_groups(e.words,e.settings)) for word in g}
        for i,w in enumerate(e.words):
            x=int(self.x(w["start"])); right=int(self.x(w["end"]))
            if right<0 or x>self.width(): continue
            y=160+30*rows.get(id(w),0)
            p.fillRect(x,y,max(2,right-x),26,QColor("#23966b" if i in selected else "#85533b" if e.bad(w) else "#394957"))
            p.setPen(QColor("#ffffff")); p.drawText(x+3,y+17,w["word"] if right-x>12 else "")
        p.fillRect(0,20,94,self.height()-20,QColor("#30373d"))
        p.setPen(QColor("#ced9e4"))
        for label,y in [("Video",39),("Nhạc gốc",72),("Vocal",106),("Beat",140),("Lời 1",178),("Lời 2",208)]: p.drawText(8,y,label)
        for word in e.words:
            if word.get("section_start_id"):
                sx=int(self.x(word["start"]))
                if 96<=sx<=self.width():
                    p.setPen(QPen(QColor("#e3bb71"),2)); p.drawLine(sx,20,sx,self.height()); p.drawText(sx+4,34,"Đầu đoạn")
        p.setPen(QPen(QColor("#9bd4bd"),2)); x=int(self.x(e.player.position()/1000)); p.drawLine(x,20,x,self.height())
    def mousePressEvent(self,event):
        x=event.position().x(); y=event.position().y()
        if y>=160:
            rows={id(word):i%2 for i,g in enumerate(display_groups(self.e.words,self.e.settings)) for word in g}
            matches=[(i,w) for i,w in enumerate(self.e.words) if 160+30*rows.get(id(w),0)<=y<186+30*rows.get(id(w),0) and self.x(w["start"])-4<=x<=self.x(w["end"])+4]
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
        super().__init__(); self.e=e; self.image=QPixmap(); self.setMinimumHeight(180); self.drag_origin=None; self.frame_area=None
    def paintEvent(self,event):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QFont
        p=QPainter(self); p.fillRect(self.rect(),QColor("#252b30"))
        e=self.e; ratio=9/16 if e.settings["vertical"] else 16/9
        w=min(self.width(),self.height()*ratio); h=w/ratio
        x=(self.width()-w)/2; y=(self.height()-h)/2
        area=QRectF(x,y,w,h); self.frame_area=area; p.fillRect(area,QColor("#172338")); p.setClipRect(area)
        if not self.image.isNull():
            src=self.image.scaled(round(w),round(h),Qt.AspectRatioMode.KeepAspectRatioByExpanding,Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(round(x+(w-src.width())/2),round(y+(h-src.height())/2),src)
        brightness=e.settings["brightness"]-100
        if brightness:
            c=QColor("#ffffff" if brightness>0 else "#000000"); c.setAlpha(min(255,round(abs(brightness)*2.55))); p.fillRect(area,c)
        t=round(e.player.position()/10)
        rw,rh=(1080,1920) if e.settings["vertical"] else (1920,1080)
        scale=w/rw
        if e.settings["logo_enabled"]:
            from logo_overlay import geometry,bars
            lx,ly,lz=geometry(rw,rh,e.settings); zz=lz*scale; ox=x+lx*scale; oy=y+ly*scale
            p.save(); p.setOpacity(e.settings.get("logo_opacity",90)/100)
            for j,bh in enumerate(bars(t/100 if e.settings.get("logo_animated",True) else 0)):
                p.fillRect(QRectF(ox+(115+j*28)*zz,oy+(48-bh)*zz,18*zz,bh*zz),QColor("#15cfdc"))
            ff=QFont("Segoe UI Emoji"); ff.setPixelSize(max(1,round(45*zz))); p.setFont(ff); p.setPen(QColor("#ffffff")); p.drawText(QRectF(ox+8*zz,oy,100*zz,60*zz),Qt.AlignmentFlag.AlignLeft,"🎙")
            for tx,ty,sz,color,label in [(14,47,57,"#ffffff","HoangMy"),(16,105,39,"#19dfe5","KARAOKE")]:
                ff=QFont("Arial"); ff.setBold(True); ff.setPixelSize(max(1,round(sz*zz))); p.setFont(ff); p.setPen(QColor(color)); p.drawText(QRectF(ox+tx*zz,oy+ty*zz,440*zz,sz*zz*1.3),Qt.AlignmentFlag.AlignLeft,label)
            p.restore()
        fs=actual_font_size(e.words,e.settings,rw)
        for i,(g,start,end,show,hold,restart) in enumerate(lyric_schedule(e.words,e.settings)):
            px,py=lyric_position(rw,rh,i,e.settings,fs)
            if show<=t<hold:
                plain=" ".join(v["word"].strip() for v in g)
                f=QFont(e.settings["font"]); f.setBold(True); f.setPixelSize(max(8,round(fs*scale))); p.setFont(f)
                fm=p.fontMetrics(); total_width=sum(fm.horizontalAdvance(v["word"].strip()) for v in g)+max(0,len(g)-1)*fm.horizontalAdvance(" "); xx=x+px*scale-total_width/2; yy=y+py*scale-fm.descent()
                for word in g:
                    text=word["word"].strip(); tw=fm.horizontalAdvance(text)
                    shape=QPainterPath(); shape.addText(xx,yy,f,text)
                    if e.settings["shadow"]:
                        p.fillPath(shape.translated(e.settings["shadow"]*scale,e.settings["shadow"]*scale),QColor("#70000000"))
                    if e.settings["outline"]:
                        pen=QPen(QColor("#101010"),2*e.settings["outline"]*scale); pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin); p.strokePath(shape,pen)
                    p.fillPath(shape,QColor(e.settings["inactive"]))
                    frac=max(0,min(1,(t/100-word["start"])/max(.01,word["end"]-word["start"])))
                    if frac:
                        p.save(); p.setClipRect(QRectF(xx,yy-fm.ascent(),tw*frac,fm.height()),Qt.ClipOperation.IntersectClip); p.fillPath(shape,QColor(e.settings["active"])); p.restore()
                    xx+=tw+fm.horizontalAdvance(" ")
            if restart:
                for ca,cb,count in countdown_for(start,show,e.settings["countdown"]):
                    if ca<=t<cb:
                        f=QFont(e.settings["font"]); f.setBold(True); f.setPixelSize(max(16,round(64*scale))); p.setFont(f); p.setPen(QColor(e.settings["active"]))
                        cy=countdown_y(rh,e.settings,fs)
                        p.drawText(QRectF(x+px*scale-w/2,y+(cy-64)*scale,w,64*scale),Qt.AlignmentFlag.AlignCenter,str(count))
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self.frame_area and self.frame_area.contains(event.position()):
            self.drag_origin=(event.position(),self.e.settings["x"],self.e.settings["y"])
    def mouseMoveEvent(self,event):
        if self.drag_origin and self.frame_area:
            pos,x,y=self.drag_origin; delta=event.position()-pos
            self.e.set_position(round(x+100*delta.x()/self.frame_area.width()),round(y+100*delta.y()/self.frame_area.height()))
    def mouseReleaseEvent(self,event):
        self.drag_origin=None

class Editor(QMainWindow):
    def __init__(self,project):
        super().__init__()
        from studio import duration, normalize_words
        self.p=Path(project); self.src=self.p/"words.reference.json"
        raw=self.src if self.src.exists() else self.p/"words.json"
        self.total=duration(self.p/"beat.wav")
        self.words,_=normalize_words(json.loads(raw.read_text(encoding="utf-8-sig")),self.total)
        self.history=[]; self.future=[]; self.dirty=False; self.index=0; self.left=0.; self.span=min(20.,self.total); self.updating=False; self.loop_range=None; self.tap_marks=[]; self.tap_ids=[]; self.export_process=None
        self.peaks=[]; self.vocal_peaks=[]; self.beat_peaks=[]; self.tone_process=None; self.tone_file=None; self.settings=load_settings(self.p); self.video_path=None
        self.setWindowTitle("Karaoke AI Studio V0.15.16 — "+self.p.name); self.resize(1200,720); self.setMinimumSize(760,480)
        self.player=QMediaPlayer(self); self.audio=QAudioOutput(self); self.player.setAudioOutput(self.audio)
        self.video=QMediaPlayer(self); self.sink=QVideoSink(self); self.video.setVideoSink(self.sink); self.sink.videoFrameChanged.connect(self.video_frame)
        self.video.errorOccurred.connect(lambda *a:self.statusBar().showMessage("Lỗi video nền: "+self.video.errorString()))
        central=QWidget(); self.setCentralWidget(central); layout=QVBoxLayout(central); layout.setContentsMargins(6,6,6,6); layout.setSpacing(5)
        toolbar=QHBoxLayout(); layout.addLayout(toolbar)
        def button(row,text,fn):
            b=QPushButton(text); b.clicked.connect(fn); row.addWidget(b); return b
        button(toolbar,"Lưu lời & timing",self.save); button(toolbar,"Xuất phụ đề",self.export_subtitles); button(toolbar,"Xuất MP4",self.export_video); button(toolbar,"Hoàn tác",self.undo); button(toolbar,"Làm lại",self.redo)
        button(toolbar,"Thêm đoạn lời",self.insert_lyrics); button(toolbar,"Nhạc dạo",self.mark_interlude); button(toolbar,"Bắt đầu đoạn tại đây",self.anchor_section); button(toolbar,"Căn lại nhóm chữ",self.retime_selection); button(toolbar,"Về chữ đầu",lambda:self.select(0,True)); button(toolbar,"Chữ nghi sai tiếp theo",self.next_bad)
        toolbar.addStretch(); button(toolbar,"Toàn màn hình (F11)",self.toggle_fullscreen)
        vertical_split=QSplitter(Qt.Orientation.Vertical); layout.addWidget(vertical_split,1); vertical_split.setChildrenCollapsible(False)
        split=QSplitter(); vertical_split.addWidget(split); split.setChildrenCollapsible(False)
        self.lst=QListWidget(); self.lst.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection); split.addWidget(self.lst); self.lst.currentRowChanged.connect(lambda i:self.select(i,True)); self.lst.itemDoubleClicked.connect(lambda item:self.focus_word(self.lst.row(item)))
        mid=QWidget(); ml=QVBoxLayout(mid); split.addWidget(mid)
        self.preview=Preview(self); ml.addWidget(self.preview,1)
        controls=QHBoxLayout(); ml.addLayout(controls); button(controls,"Phát / dừng",self.toggle); button(controls,"Nghe đoạn đã chọn",self.listen)
        self.time_label=QLabel("0.00s"); controls.addWidget(self.time_label)
        self.audio_select=QComboBox(); self.audio_select.addItems(["Nhạc gốc","Vocal","Beat","Beat đổi tone"]); controls.addWidget(self.audio_select); self.audio_select.currentIndexChanged.connect(self.change_audio)
        tabs=QTabWidget(); tabs.setMinimumWidth(250); split.addWidget(tabs)
        def tab(name):
            scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setMinimumHeight(0)
            content=QWidget(); box=QVBoxLayout(content); box.setContentsMargins(7,7,7,7); box.setSpacing(5)
            scroll.setWidget(content); tabs.addTab(scroll,name); return box
        rl=tab("Lời & Timing"); rl.addWidget(QLabel("CHỈNH LỜI VÀ THỜI GIAN TỪNG CHỮ"))
        self.word_label=QLabel(); rl.addWidget(self.word_label)
        rl.addWidget(QLabel("Nội dung chữ đã chọn"))
        self.word_edit=QLineEdit(); self.word_edit.setPlaceholderText("Nhập chữ đúng…"); rl.addWidget(self.word_edit)
        self.word_edit.returnPressed.connect(self.apply_word_next)
        button(rl,"Sửa chữ (giữ nguyên timing)",self.apply_word)
        button(rl,"Sửa và sang chữ tiếp theo (Enter)",self.apply_word_next)
        button(rl,"Thêm đoạn hát tại vị trí phát",self.insert_lyrics)
        button(rl,"Đặt đầu phân đoạn tại con trỏ",self.anchor_section)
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
        button(rl,"Căn lại nhóm chữ trong khoảng hát",self.retime_selection)
        button(rl,"Chọn cả câu hiện tại",self.select_line)
        button(rl,"Bắt đầu ghi nhịp nhóm",self.begin_tap)
        button(rl,"Hủy ghi nhịp",self.cancel_tap)
        self.tap_label=QLabel(""); self.tap_label.setWordWrap(True); rl.addWidget(self.tap_label); rl.addStretch()
        rl=tab("Thiết kế"); rl.addWidget(QLabel("THIẾT KẾ KARAOKE"))
        self.logo_check=QCheckBox("Hiển thị HoangMy Karaoke"); self.logo_check.setChecked(self.settings["logo_enabled"]); rl.addWidget(self.logo_check); self.logo_check.toggled.connect(lambda v:self.setting("logo_enabled",v))
        self.logo_pos=QComboBox(); self.logo_pos.addItems(["Góc trên phải","Góc trên trái"]); self.logo_pos.setCurrentIndex(0 if self.settings["logo_position"]=="right" else 1); rl.addWidget(self.logo_pos); self.logo_pos.currentIndexChanged.connect(lambda i:self.setting("logo_position","right" if i==0 else "left"))
        self.logo_anim=QCheckBox("Sóng âm chuyển động"); self.logo_anim.setChecked(self.settings["logo_animated"]); rl.addWidget(self.logo_anim); self.logo_anim.toggled.connect(lambda v:self.setting("logo_animated",v))
        self.mode=QComboBox(); self.mode.addItems(["Nền trơn","Ảnh nền","Video tải lên","Video gốc"]); self.mode.setCurrentIndex(["solid","image","video","original"].index(self.settings["mode"])); rl.addWidget(self.mode)
        self.mode.currentIndexChanged.connect(self.set_mode)
        button(rl,"Chọn ảnh / video nền",self.choose_background)
        button(rl,"Import video gốc",self.import_original)
        self.ratio=QCheckBox("Video dọc 9:16"); self.ratio.setChecked(self.settings["vertical"]); rl.addWidget(self.ratio); self.ratio.toggled.connect(lambda v:self.setting("vertical",v))
        self.style_spins={}
        for label,k,lo,hi in [("Kích thước logo (%)","logo_size",8,30),("Độ mờ logo (%)","logo_opacity",0,100),("Đếm ngược (giây)","countdown",0,10),("Cỡ chữ","size",24,160),("Căn giữa ngang (%)","x",50,50),("Vị trí dọc (%)","y",25,95),("Viền chữ","outline",0,12),("Bóng chữ","shadow",0,12),("Độ sáng nền (%)","brightness",20,150),("Nhạc dạo tối thiểu (0 = tắt)","interlude",0,60),("Đổi tone khi xuất (bán âm)","tone",-6,6)]:
            rl.addWidget(QLabel(label)); spin=QDoubleSpinBox(); spin.setDecimals(0); spin.setRange(lo,hi); spin.setValue(self.settings[k]); spin.valueChanged.connect(lambda v,k=k:self.setting(k,int(v))); rl.addWidget(spin)
            self.style_spins[k]=spin
            if k=="size": self.size_spin=spin
        button(rl,"Đánh dấu nhạc dạo",self.mark_interlude)
        button(rl,"Xóa vùng nhạc dạo đã đánh dấu",self.clear_interludes)
        self.fit_check=QCheckBox("Tự thu nhỏ nếu một chữ quá dài"); self.fit_check.setChecked(self.settings["auto_fit"]); rl.addWidget(self.fit_check); self.fit_check.toggled.connect(lambda v:self.setting("auto_fit",v))
        self.size_label=QLabel(); self.size_label.setWordWrap(True); rl.addWidget(self.size_label); self.update_size_label()
        self.font_label=QLabel("Font hiện tại: "+self.settings["font"]); self.font_label.setWordWrap(True); rl.addWidget(self.font_label)
        button(rl,"Chọn font chữ…",self.choose_font); button(rl,"Màu đang hát",lambda:self.choose_color("active")); button(rl,"Màu chưa hát",lambda:self.choose_color("inactive"))
        hint=QLabel("Lời luôn căn giữa; kéo preview để chỉnh vị trí dọc. Tone áp dụng khi xuất MP4."); hint.setWordWrap(True); rl.addWidget(hint)
        rl.addStretch()
        rl=tab("Mẫu")
        for name,font,size,active,inactive in [("Vàng cổ điển","Arial",64,"#FFDD00","#FFFFFF"),("Xanh hiện đại","Arial",70,"#34D399","#FFFFFF"),("Song ca hồng","Arial",68,"#FF83BC","#FFFFFF"),("Chữ lớn dễ đọc","Arial",88,"#FFE45E","#FFFFFF")]:
            button(rl,name,lambda checked=False,f=font,z=size,a=active,b=inactive:self.preset(f,z,a,b))
        button(rl,"Lưu mẫu cá nhân",self.store_preset); button(rl,"Áp dụng mẫu cá nhân",self.use_preset)
        rl.addStretch(); split.setSizes([240,700,290])
        lower=QWidget(); lower.setMinimumHeight(275); lower_layout=QVBoxLayout(lower); lower_layout.setContentsMargins(0,0,0,0); lower_layout.setSpacing(3); vertical_split.addWidget(lower)
        nav=QHBoxLayout(); lower_layout.addLayout(nav)
        button(nav,"− Thu nhỏ",lambda:self.zoom(1.5)); button(nav,"+ Phóng to",lambda:self.zoom(1/1.5))
        self.scroll=QSlider(Qt.Orientation.Horizontal); self.scroll.setRange(0,max(0,round((self.total-self.span)*100))); nav.addWidget(self.scroll,1)
        self.scroll.valueChanged.connect(self.scroll_changed)
        self.timeline=Timeline(self); lower_layout.addWidget(self.timeline,1); vertical_split.setStretchFactor(0,3); vertical_split.setStretchFactor(1,1); vertical_split.setSizes([430,295]); self.timeline.selected.connect(self.select_from_timeline); self.lst.itemSelectionChanged.connect(self.timeline.update); self.timeline.seek.connect(self.seek); self.timeline.edited.connect(self.edit)
        self.player.positionChanged.connect(self.tick)
        self.player.errorOccurred.connect(lambda *args:self.statusBar().showMessage("Lỗi phát: "+self.player.errorString()))
        self.stop_at=None
        for key,fn in [("Space",self.space),("Ctrl+S",self.save),("Ctrl+Z",self.undo),("Ctrl+Y",self.redo),("F11",self.toggle_fullscreen),("Esc",self.escape_action)]:
            QShortcut(QKeySequence(key),self,activated=fn)
        self.refresh(); self.select(0); self.change_audio(0)
        self.apply_background(); self.player.playbackStateChanged.connect(self.sync_video_state)
        self.repaint_timer=QTimer(self); self.repaint_timer.setInterval(33); self.repaint_timer.timeout.connect(self.preview.update); self.repaint_timer.start()
        self.autosave_timer=QTimer(self); self.autosave_timer.setInterval(30000); self.autosave_timer.timeout.connect(self.autosave); self.autosave_timer.start()
        self.offer_recovery()
        QTimer.singleShot(100,self.load_peaks)
    def autosave(self):
        if not self.dirty or self.export_process is not None or self.tap_ids: return
        try:
            atomic_json(self.p/"editor_recovery.json",{"words":self.words,"settings":self.settings})
            self.statusBar().showMessage("Đã lưu bản khôi phục tự động.")
        except OSError as e: self.statusBar().showMessage("Không lưu được bản khôi phục: "+str(e))
    def offer_recovery(self):
        f=self.p/"editor_recovery.json"
        if not f.exists(): return
        if QMessageBox.question(self,"Khôi phục","Có bản chỉnh sửa tự động chưa lưu. Khôi phục?")!=QMessageBox.StandardButton.Yes: return
        try:
            from studio import normalize_words
            data=json.loads(f.read_text(encoding="utf-8")); self.words,_=normalize_words(data["words"],self.total)
            self.settings.update({k:v for k,v in data["settings"].items() if k in self.settings})
            self.sync_style_controls(); self.dirty=True; self.refresh(); self.select(0); self.apply_background()
        except (OSError,ValueError,KeyError,TypeError) as e: QMessageBox.warning(self,"Khôi phục",str(e))
    def update_size_label(self):
        width=1080 if self.settings["vertical"] else 1920
        actual=actual_font_size(self.words,self.settings,width)
        self.size_label.setText(f"Cỡ yêu cầu: {self.settings['size']} | Cỡ thực tế: {actual}"+(" (tự vừa khung)" if self.settings["auto_fit"] else " (cố định; tự chia dòng)"))
    def sync_style_controls(self):
        self.settings["x"]=50
        for k,spin in self.style_spins.items():
            spin.blockSignals(True); spin.setValue(self.settings[k]); spin.blockSignals(False)
        self.logo_check.blockSignals(True); self.logo_check.setChecked(self.settings["logo_enabled"]); self.logo_check.blockSignals(False)
        self.logo_anim.blockSignals(True); self.logo_anim.setChecked(self.settings["logo_animated"]); self.logo_anim.blockSignals(False)
        self.logo_pos.blockSignals(True); self.logo_pos.setCurrentIndex(0 if self.settings["logo_position"]=="right" else 1); self.logo_pos.blockSignals(False)
        self.ratio.blockSignals(True); self.ratio.setChecked(self.settings["vertical"]); self.ratio.blockSignals(False)
        self.mode.blockSignals(True); self.mode.setCurrentIndex(["solid","image","video","original"].index(self.settings["mode"])); self.mode.blockSignals(False)
        self.font_label.setText("Font hiện tại: "+self.settings["font"])
        self.fit_check.blockSignals(True); self.fit_check.setChecked(self.settings["auto_fit"]); self.fit_check.blockSignals(False); self.update_size_label()
        self.preview.update()
    def store_preset(self):
        name,ok=QInputDialog.getText(self,"Lưu mẫu","Tên mẫu thiết kế:")
        if not ok or not name.strip(): return
        try:
            if name.strip() in read_presets() and QMessageBox.question(self,"Ghi đè","Thay thế mẫu cùng tên?")!=QMessageBox.StandardButton.Yes: return
            save_preset(name.strip(),self.settings); self.statusBar().showMessage("Đã lưu mẫu cá nhân.")
        except (OSError,ValueError) as e: QMessageBox.warning(self,"Mẫu",str(e))
    def use_preset(self):
        try:
            data=read_presets()
            if not data: return QMessageBox.information(self,"Mẫu","Chưa có mẫu cá nhân.")
            name,ok=QInputDialog.getItem(self,"Mẫu cá nhân","Chọn mẫu:",sorted(data),0,False)
            if ok:
                self.settings.update({k:v for k,v in data[name].items() if k in STYLE_KEYS}); self.sync_style_controls(); self.dirty=True
        except (OSError,ValueError) as e: QMessageBox.warning(self,"Mẫu",str(e))
    def set_position(self,x,y):
        for k,value in (("x",50),("y",max(25,min(95,y)))):
            self.setting(k,value); self.style_spins[k].blockSignals(True); self.style_spins[k].setValue(value); self.style_spins[k].blockSignals(False)
    def export_subtitles(self):
        try:
            from studio import make_ass
            folder=QFileDialog.getExistingDirectory(self,"Chọn thư mục xuất ASS / LRC / SRT",str(self.p))
            if not folder: return
            if any((Path(folder)/n).exists() for n in ("lyrics.ass","lyrics.lrc","lyrics.srt")) and QMessageBox.question(self,"Ghi đè","Ghi đè phụ đề cùng tên?")!=QMessageBox.StandardButton.Yes: return
            make_ass(self.words,Path(folder)/"lyrics.ass",self.settings["vertical"],self.settings)
            export_text(self.words,folder)
            self.statusBar().showMessage("Đã xuất ASS, LRC, SRT.")
        except (OSError,ValueError) as e: QMessageBox.critical(self,"Xuất phụ đề",str(e))
    def export_video(self):
        if self.export_process is not None or self.tone_process is not None: return
        if self.tap_ids: return QMessageBox.information(self,"Xuất MP4","Hoàn tất hoặc hủy ghi nhịp trước.")
        if QMessageBox.question(self,"Duyệt karaoke","Bạn đã kiểm tra lời và nhịp, đồng ý lưu dự án và xuất MP4 beat?")!=QMessageBox.StandardButton.Yes: return
        if not self.save(): return
        default=str(self.p/("karaoke_vertical.mp4" if self.settings["vertical"] else "karaoke.mp4"))
        target,_=QFileDialog.getSaveFileName(self,"Xuất MP4",default,"MP4 (*.mp4)")
        if not target: return
        self.stop_loop(); self.video.pause()
        self.export_process=QProcess(self); self.export_process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.export_process.readyReadStandardOutput.connect(self.export_progress)
        self.export_process.finished.connect(self.export_finished)
        self.export_process.errorOccurred.connect(self.export_error)
        self.centralWidget().setEnabled(False); self.statusBar().showMessage("Đang xuất MP4…")
        self.export_process.start(sys.executable,[str(Path(__file__).with_name("export_video.py")),str(self.p),target])
    def export_progress(self):
        if self.export_process:
            msg=bytes(self.export_process.readAllStandardOutput()).decode("utf-8",errors="replace").strip()
            if msg: self.statusBar().showMessage(msg.splitlines()[-1])
    def export_finished(self,code,status):
        self.export_progress(); self.centralWidget().setEnabled(True)
        if self.export_process: self.export_process.deleteLater()
        self.export_process=None
        QMessageBox.information(self,"Xuất MP4","Đã xuất MP4 thành công." if code==0 else "Xuất thất bại. Xem export.log trong dự án.")
    def export_error(self,error):
        if self.export_process and self.export_process.state()==QProcess.ProcessState.NotRunning:
            self.centralWidget().setEnabled(True); self.export_process.deleteLater(); self.export_process=None
            QMessageBox.critical(self,"Xuất MP4","Không khởi động được tiến trình xuất.")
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
    def retime_selection(self):
        """Move an explicitly selected contiguous lyric span into a confirmed singing interval."""
        if self.export_process is not None or self.tap_ids: return
        ids=self.selected_ids()
        if ids!=list(range(ids[0],ids[-1]+1)):
            QMessageBox.warning(self,"Căn lại nhóm chữ","Chọn các chữ liên tiếp trong danh sách bên trái."); return
        self.player.pause()
        lo=self.words[ids[0]-1]["end"] if ids[0] else 0
        hi=self.words[ids[-1]+1]["start"] if ids[-1]+1<len(self.words) else self.total
        if hi-lo<len(ids)*.01:
            QMessageBox.warning(self,"Căn lại nhóm chữ","Không đủ khoảng trống. Chọn thêm những chữ bị gán sai liền kề."); return
        t=min(hi,max(lo,self.player.position()/1000))
        preview=" ".join(self.words[i]["word"] for i in ids)
        a,ok=QInputDialog.getDouble(self,"Căn lại nhóm chữ",f"{preview[:160]}\nMốc ca sĩ bắt đầu hát (giây):",t,lo,hi,2)
        if not ok: return
        b,ok=QInputDialog.getDouble(self,"Căn lại nhóm chữ","Mốc kết thúc nhóm chữ (giây):",min(hi,a+max(.5,len(ids)*.45)),a,hi,2)
        if not ok: return
        start,end=round(a*100),round(b*100)
        if end-start<len(ids):
            QMessageBox.warning(self,"Căn lại nhóm chữ","Khoảng thời gian quá ngắn."); return
        if not self.commit_group({i:((start+(end-start)*k//len(ids))/100,(start+(end-start)*(k+1)//len(ids))/100) for k,i in enumerate(ids)}):
            QMessageBox.warning(self,"Căn lại nhóm chữ","Mốc mới chồng chữ liền kề. Chọn thêm nhóm chữ cần sửa."); return
        for i in ids:
            self.words[i].update(needs_review=True,timing_source="estimated_edit")
        self.refresh(); self.select(ids[0]); self.seek(a); self.preview.update()
        self.statusBar().showMessage("Đã căn lại nhóm chữ; nghe kiểm tra và lưu lời & timing.")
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
        self.sync_style_controls()
    def setting(self,k,v):
        self.settings[k]=v; self.dirty=True; self.preview.update()
        if k=="font": self.font_label.setText("Font hiện tại: "+v)
        if k in ("size","auto_fit","vertical","x","outline","shadow"): self.update_size_label()
        if k=="tone" and self.audio_select.currentIndex()==3: self.audio_select.setCurrentIndex(2)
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
        from PySide6.QtWidgets import QDialog
        from PySide6.QtGui import QFontInfo
        dialog=QFontDialog(self)
        initial=QFont(self.settings["font"]); initial.setBold(True); initial.setPointSize(max(1,round(self.settings["size"]*72/96)))
        dialog.setCurrentFont(initial)
        dialog.setWindowTitle("Chọn font karaoke")
        if dialog.exec()!=QDialog.DialogCode.Accepted: return
        font=dialog.selectedFont()
        family=font.family()
        if not family: return
        self.setting("font",family)
        if font.pointSizeF()>0:
            size=max(24,min(160,round(font.pointSizeF()*96/72)))
            self.size_spin.setValue(size)
        actual=QFontInfo(QFont(family)).family()
        self.statusBar().showMessage(f"Font: {family} (Qt: {actual}). Nhấn Lưu timing để áp dụng khi xuất MP4.",10000)
        self.preview.update()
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
        for attr,path in [("peaks",self.p/"source.wav"),("vocal_peaks",self.p/"htdemucs/source/vocals.wav"),("beat_peaks",self.p/"beat.wav")]:
            try: setattr(self,attr,read_peaks(path))
            except (OSError,wave.Error): pass
        self.timeline.update()
    def bad(self,w): return bool(w.get("needs_review")) or w["end"]-w["start"]>3 or (w.get("timing_source")!="manual" and float(w.get("score",1))<.2)
    def refresh(self):
        self.lst.blockSignals(True); self.lst.clear()
        for w in self.words: self.lst.addItem(("⚠ " if self.bad(w) else "")+f'{w["start"]:07.2f}  {w["word"]}')
        self.index=max(0,min(self.index,len(self.words)-1)); self.lst.setCurrentRow(self.index); self.lst.blockSignals(False)
    def select(self,i,jump=False):
        if not 0<=i<len(self.words): return
        self.index=i; w=self.words[i]; self.lst.blockSignals(True); self.lst.setCurrentRow(i, QItemSelectionModel.SelectionFlag.NoUpdate); self.lst.blockSignals(False)
        self.word_label.setText(w["word"]); self.word_edit.setText(w["word"].strip()); self.a.setValue(w["start"]); self.b.setValue(w["end"]); self.warning.setText("Cần nghe lại: thời lượng hoặc điểm khớp bất thường." if self.bad(w) else "")
        if jump: self.seek(max(0,w["start"]-1))
        self.timeline.update()
    def select_from_timeline(self,i):
        self.lst.clearSelection(); self.lst.item(i).setSelected(True); self.select(i)
    def next_bad(self):
        for j in list(range(self.index+1,len(self.words)))+list(range(self.index+1)):
            if self.bad(self.words[j]): self.select(j,True); return
        self.statusBar().showMessage("Không có cảnh báo timing.")
    def focus_word(self,i):
        self.select(i,True)
        self.word_edit.setFocus(); self.word_edit.selectAll()
    def apply_word(self):
        text=self.word_edit.text().strip()
        if not text or any(ch.isspace() for ch in text):
            self.statusBar().showMessage("Nhập đúng một chữ; không để trống hoặc nhập nhiều chữ.")
            return False
        w=self.words[self.index]
        if text!=w["word"].strip() or w.get("needs_review"):
            self.history.append(copy.deepcopy(self.words)); self.history=self.history[-50:]; self.future.clear()
            w.update(word=text,needs_review=False,text_source="manual")
            self.dirty=True; self.refresh(); self.select(self.index); self.tick(self.player.position())
            self.preview.update()
        self.statusBar().showMessage("Đã sửa lời, giữ nguyên timestamp. Nhấn Lưu lời & timing.")
        return True
    def apply_word_next(self):
        if self.apply_word() and self.index+1<len(self.words):
            self.focus_word(self.index+1)
    def anchor_section(self):
        if self.export_process is not None or self.tap_ids: return
        self.player.pause()
        from lyrics_compare import segment_retime
        t=round(self.player.position()/1000,2)
        anchors=[i for i,w in enumerate(self.words) if i and w.get("section_start_id")]
        # Earlier releases stored only the interlude interval, not the word identity.
        if not anchors:
            for a,b in self.settings.get("manual_interludes",[]):
                candidates=[i for i,w in enumerate(self.words) if i and abs(w["start"]-b)<.05]
                if len(candidates)==1: anchors.extend(candidates)
        anchors=sorted(set(anchors))
        options=[f"Đoạn {k+2}: chữ {i+1} — {' '.join(w['word'] for w in self.words[i:i+6])} ({self.words[i]['start']:.2f}s)" for k,i in enumerate(anchors)]
        options.append("Dùng chữ đang chọn trong danh sách làm đầu đoạn")
        choice,ok=QInputDialog.getItem(self,"Bắt đầu đoạn tại đây",f"Mốc con trỏ: {t:.2f}s. Chọn phân đoạn:",options,0,False)
        if not ok: return
        i=anchors[options.index(choice)] if choice!=options[-1] else self.index
        if i<=0 or i>=len(self.words):
            QMessageBox.warning(self,"Phân đoạn","Chọn chữ đầu tiên của đoạn hát tiếp theo."); return
        old=self.words[i]
        previous_end=float(old.get("section_previous_end",self.words[i-1]["end"]))
        matching=[(a,b) for a,b in self.settings.get("manual_interludes",[]) if abs(b-float(old.get("section_break_start",old["start"])))<.06]
        if matching: previous_end=matching[0][0]
        if t<=previous_end:
            QMessageBox.warning(self,"Phân đoạn","Mốc mới phải nằm sau khi đoạn trước kết thúc."); return
        if QMessageBox.question(self,"Xác nhận",f"Đặt chữ {old['word']} tại {t:.2f}s, giữ các mốc không bị ảnh hưởng?")!=QMessageBox.StandardButton.Yes: return
        try:
            candidate=segment_retime(self.words,i,previous_end,t,self.total)
            candidate[i].update(section_start_id=old.get("section_start_id") or uuid.uuid4().hex,section_previous_end=previous_end,section_break_start=t)
        except ValueError as e:
            QMessageBox.warning(self,"Phân đoạn",str(e)); return
        self.history.append(copy.deepcopy(self.words)); self.history=self.history[-50:]; self.future.clear()
        self.words=candidate; self.index=i
        self.dirty=True; self.refresh(); self.select(i); self.seek(t); self.preview.update(); self.timeline.update()
        self.statusBar().showMessage(f"Đã đặt đầu đoạn tại {t:.2f}s. Nghe kiểm tra rồi lưu lời & timing.")
    def mark_interlude(self):
        self.player.pause()
        t=self.player.position()/1000
        a,ok=QInputDialog.getDouble(self,"Nhạc dạo","Bắt đầu nhạc dạo (giây):",t,0,self.total,2)
        if not ok: return
        b,ok=QInputDialog.getDouble(self,"Nhạc dạo","Kết thúc nhạc dạo / hát lại (giây):",min(self.total,a+10),a,self.total,2)
        if not ok or b<=a: return
        self.settings["manual_interludes"]=self.settings.get("manual_interludes",[])+[[a,b]]
        if not self.settings["interlude"]:
            self.settings["interlude"]=7; self.sync_style_controls()
        self.dirty=True; self.preview.update(); self.timeline.update()
        self.statusBar().showMessage(f"Đã đánh dấu nhạc dạo {a:.2f}–{b:.2f}s. Lưu lời & timing để áp dụng khi xuất.")
    def clear_interludes(self):
        if QMessageBox.question(self,"Nhạc dạo","Xóa tất cả vùng nhạc dạo đánh dấu thủ công?")!=QMessageBox.StandardButton.Yes: return
        self.settings["manual_interludes"]=[]; self.dirty=True; self.preview.update()
    def insert_lyrics(self):
        if self.export_process is not None or self.tap_ids: return
        from PySide6.QtWidgets import QDialog,QDialogButtonBox,QPlainTextEdit
        self.player.pause()
        self.stop_loop()
        t=round(self.player.position()/1000,2)
        dialog=QDialog(self); dialog.setWindowTitle("Thêm đoạn hát lặp / lời thiếu"); dialog.resize(540,350)
        layout=QVBoxLayout(dialog)
        layout.addWidget(QLabel("Dán lời của đoạn hát cần thêm. Mỗi dòng là một câu."))
        field=QPlainTextEdit(); layout.addWidget(field)
        a=QDoubleSpinBox(); b=QDoubleSpinBox()
        for label,spin,value in [("Bắt đầu (giây)",a,t),("Kết thúc (giây)",b,min(self.total,t+8))]:
            layout.addWidget(QLabel(label)); spin.setRange(0,self.total); spin.setDecimals(2); spin.setValue(value); layout.addWidget(spin)
        note=QLabel("Mốc từng chữ được chia đều trong khoảng đã chọn; nghe và chỉnh lại sau. Không thay đổi các chữ hiện có."); note.setWordWrap(True); layout.addWidget(note)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); layout.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted: return
        lines=[line.split() for line in field.toPlainText().splitlines() if line.strip()]
        count=sum(map(len,lines)); start=round(a.value()*100); end=round(b.value()*100)
        if not count or end-start<count:
            QMessageBox.warning(self,"Thêm lời","Nhập lời và chọn khoảng thời gian đủ dài."); return
        if any(round(w["start"]*100)<end and round(w["end"]*100)>start for w in self.words):
            QMessageBox.warning(self,"Thêm lời","Khoảng này trùng lời hiện có. Chọn đúng vùng trống để không ghi đè lời cũ."); return
        added=[]; k=0; group="insert_"+uuid.uuid4().hex
        for line_no,line in enumerate(lines):
            for word in line:
                x=start+(end-start)*k//count; y=start+(end-start)*(k+1)//count; k+=1
                added.append(dict(word=word,start=x/100,end=y/100,line=group+"_"+str(line_no),text_source="manual",timing_source="estimated_edit",needs_review=True,proofread_asr=True))
        self.history.append(copy.deepcopy(self.words)); self.history=self.history[-50:]; self.future.clear()
        self.words=sorted(self.words+added,key=lambda w:w["start"])
        self.index=next(i for i,w in enumerate(self.words) if w is added[0])
        self.dirty=True; self.refresh(); self.select(self.index); self.seek(start/100); self.preview.update()
        self.statusBar().showMessage(f"Đã thêm {count} chữ. Kiểm tra nhịp và nhấn Lưu lời & timing.")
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
            for name in ("preview.json","preview_vertical.json"): (self.p/name).unlink(missing_ok=True)
            (self.p/"editor_recovery.json").unlink(missing_ok=True)
            self.dirty=False; self.statusBar().showMessage("Đã lưu lời, timing và thiết kế."); return True
        except (OSError,ValueError) as e: QMessageBox.critical(self,"Lưu",str(e)); return False
    def closeEvent(self,event):
        if self.export_process is not None or self.tone_process is not None: event.ignore(); return
        if self.dirty:
            answer=QMessageBox.question(self,"Thoát","Thoát và bỏ thay đổi chưa lưu?")
            if answer!=QMessageBox.StandardButton.Yes: event.ignore(); return
            (self.p/"editor_recovery.json").unlink(missing_ok=True)
        self.player.stop(); self.video.stop(); event.accept()
    def change_audio(self,i):
        if i==3:
            if self.tone_process is not None: return
            tone=self.settings["tone"]
            if not tone:
                self.audio_select.setCurrentIndex(2); return
            self.stop_loop(); self.player.stop()
            source=self.p/"beat.wav"; stamp=source.stat().st_mtime_ns
            target=self.p/f"beat_tone_{tone}_{stamp}.wav"
            if target.exists():
                self.player.setSource(QUrl.fromLocalFile(str(target.resolve()))); return
            self.tone_file=target; self.tone_temp=target.with_name(uuid.uuid4().hex+".wav")
            self.tone_process=QProcess(self); self.tone_process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
            self.tone_process.readyReadStandardOutput.connect(lambda: self.tone_process.readAllStandardOutput() if self.tone_process else None)
            self.tone_process.finished.connect(self.tone_finished)
            self.tone_process.errorOccurred.connect(self.tone_error)
            self.audio_select.setEnabled(False)
            self.statusBar().showMessage("Đang tạo beat đổi tone để nghe thử…")
            self.tone_process.start("ffmpeg",["-y","-i",str(source.resolve()),"-af",audio_filter(tone),"-c:a","pcm_s16le",str(self.tone_temp.resolve())]); return
        path=[self.p/"source.wav",self.p/"htdemucs/source/vocals.wav",self.p/"beat.wav"][i]
        if not path.exists(): self.statusBar().showMessage("Thiếu file âm thanh."); return
        self.loop_range=None; self.stop_at=None; self.player.stop(); self.player.setSource(QUrl.fromLocalFile(str(path.resolve())))
    def tone_error(self,error):
        if self.tone_process and self.tone_process.state()==QProcess.ProcessState.NotRunning: self.tone_finished(1,None)
    def tone_finished(self,code,status):
        if self.tone_process is None: return
        self.tone_process.deleteLater(); self.tone_process=None; self.audio_select.setEnabled(True)
        try:
            if code!=0: raise RuntimeError("Không tạo được beat đổi tone.")
            os.replace(self.tone_temp,self.tone_file)
            self.player.setSource(QUrl.fromLocalFile(str(self.tone_file.resolve())))
            self.statusBar().showMessage("Beat đổi tone sẵn sàng. Nhấn Phát.")
        except (OSError,RuntimeError) as e:
            self.statusBar().showMessage(str(e)); self.audio_select.setCurrentIndex(2)
        finally: self.tone_temp.unlink(missing_ok=True)
    def toggle(self):
        self.stop_at=None; self.loop_range=None
        if self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState: self.player.pause()
        else: self.player.play()
    def space(self):
        if self.word_edit.hasFocus(): return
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
    from PySide6.QtGui import QFont
    app=QApplication(sys.argv); app.setStyle("Fusion"); app.setFont(QFont("Segoe UI",11))
    app.setStyleSheet("QWidget{background:#30373d;color:#e0e5e9} QPushButton{padding:6px;background:#414b52;border:1px solid #525d65;border-radius:4px} QPushButton:hover{background:#505d65} QListWidget,QLineEdit,QPlainTextEdit,QDoubleSpinBox,QComboBox{background:#252c32;border:1px solid #58636c;padding:4px} QListWidget::item:selected{background:#42665c;color:#f0f2f1} QTabBar::tab{padding:7px;background:#414b52} QTabBar::tab:selected{background:#50665f}")
    try:
        p=sys.argv[1] if len(sys.argv)>1 else QFileDialog.getExistingDirectory(None,"Mở dự án karaoke")
        if p:
            w=Editor(p); w.showMaximized(); sys.exit(app.exec())
    except Exception as e: QMessageBox.critical(None,"Không mở được timeline",str(e)); sys.exit(1)
