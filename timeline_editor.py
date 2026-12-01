"""Optional Qt timeline editor; retains the existing local AI processing window."""
import sys, json, math, shutil, wave, array, copy, os, uuid
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QKeySequence, QShortcut, QPixmap
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QSplitter,QListWidget,QLabel,QPushButton,QComboBox,QDoubleSpinBox,QFileDialog,QMessageBox,QSlider,QInputDialog,QCheckBox)
from PySide6.QtMultimedia import QMediaPlayer,QAudioOutput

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
        for i,w in enumerate(e.words):
            x=int(self.x(w["start"])); right=int(self.x(w["end"]))
            if right<0 or x>self.width(): continue
            y=108+30*(int(w.get("line") or 0)%2)
            p.fillRect(x,y,max(2,right-x),26,QColor("#23966b" if i==e.index else "#85533b" if e.bad(w) else "#394957"))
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

class Editor(QMainWindow):
    def __init__(self,project):
        super().__init__()
        from studio import duration, normalize_words
        self.p=Path(project); self.src=self.p/"words.reference.json"
        raw=self.src if self.src.exists() else self.p/"words.json"
        self.total=duration(self.p/"beat.wav")
        self.words,_=normalize_words(json.loads(raw.read_text(encoding="utf-8-sig")),self.total)
        self.history=[]; self.future=[]; self.dirty=False; self.index=0; self.left=0.; self.span=min(20.,self.total); self.updating=False
        self.peaks=[]; self.vocal_peaks=[]
        self.setWindowTitle("Karaoke AI Studio V0.11 — "+self.p.name); self.resize(1300,820)
        self.player=QMediaPlayer(self); self.audio=QAudioOutput(self); self.player.setAudioOutput(self.audio)
        central=QWidget(); self.setCentralWidget(central); layout=QVBoxLayout(central)
        toolbar=QHBoxLayout(); layout.addLayout(toolbar)
        def button(row,text,fn):
            b=QPushButton(text); b.clicked.connect(fn); row.addWidget(b); return b
        button(toolbar,"Lưu timing",self.save); button(toolbar,"Hoàn tác",self.undo); button(toolbar,"Làm lại",self.redo)
        button(toolbar,"Về chữ đầu",lambda:self.select(0,True)); button(toolbar,"Chữ nghi sai tiếp theo",self.next_bad)
        toolbar.addStretch()
        split=QSplitter(); layout.addWidget(split,3)
        self.lst=QListWidget(); split.addWidget(self.lst); self.lst.currentRowChanged.connect(lambda i:self.select(i,True))
        mid=QWidget(); ml=QVBoxLayout(mid); split.addWidget(mid)
        self.preview=QLabel(); self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter); self.preview.setWordWrap(True); self.preview.setStyleSheet("background:#172338;font-size:24px;padding:18px"); ml.addWidget(self.preview,1)
        controls=QHBoxLayout(); ml.addLayout(controls); button(controls,"Phát / dừng",self.toggle); button(controls,"Nghe đoạn đã chọn",self.listen)
        self.time_label=QLabel("0.00s"); controls.addWidget(self.time_label)
        self.audio_select=QComboBox(); self.audio_select.addItems(["Nhạc gốc","Vocal","Beat"]); controls.addWidget(self.audio_select); self.audio_select.currentIndexChanged.connect(self.change_audio)
        right=QWidget(); rl=QVBoxLayout(right); split.addWidget(right); rl.addWidget(QLabel("CHỈNH THỜI GIAN TỪNG CHỮ"))
        self.word_label=QLabel(); rl.addWidget(self.word_label)
        self.a=QDoubleSpinBox(); self.b=QDoubleSpinBox()
        for label,spin in [("Bắt đầu (giây)",self.a),("Kết thúc (giây)",self.b)]:
            rl.addWidget(QLabel(label)); spin.setRange(0,self.total); spin.setDecimals(2); spin.setSingleStep(.05); rl.addWidget(spin)
        button(rl,"Áp dụng chữ đã chọn",lambda:self.edit(self.index,self.a.value(),self.b.value()))
        self.warning=QLabel(); self.warning.setWordWrap(True); rl.addWidget(self.warning)
        rl.addWidget(QLabel("Kéo giữa khối chữ để dịch; kéo cạnh để chỉnh độ dài."))
        self.record=QCheckBox("Ghi nhịp bằng Space (mốc bắt đầu)"); rl.addWidget(self.record)
        rl.addStretch(); split.setSizes([270,720,270])
        nav=QHBoxLayout(); layout.addLayout(nav)
        button(nav,"− Thu nhỏ",lambda:self.zoom(1.5)); button(nav,"+ Phóng to",lambda:self.zoom(1/1.5))
        self.scroll=QSlider(Qt.Orientation.Horizontal); self.scroll.setRange(0,max(0,round((self.total-self.span)*100))); nav.addWidget(self.scroll,1)
        self.scroll.valueChanged.connect(self.scroll_changed)
        self.timeline=Timeline(self); layout.addWidget(self.timeline,1); self.timeline.selected.connect(self.select); self.timeline.seek.connect(self.seek); self.timeline.edited.connect(self.edit)
        self.player.positionChanged.connect(self.tick)
        self.player.errorOccurred.connect(lambda *args:self.statusBar().showMessage("Lỗi phát: "+self.player.errorString()))
        self.stop_at=None
        for key,fn in [("Space",self.space),("Ctrl+S",self.save),("Ctrl+Z",self.undo),("Ctrl+Y",self.redo)]:
            QShortcut(QKeySequence(key),self,activated=fn)
        self.refresh(); self.select(0); self.change_audio(0)
        QTimer.singleShot(100,self.load_peaks)
    def load_peaks(self):
        for attr,path in [("peaks",self.p/"source.wav"),("vocal_peaks",self.p/"htdemucs/source/vocals.wav")]:
            try: setattr(self,attr,read_peaks(path))
            except (OSError,wave.Error): pass
        self.timeline.update()
    def bad(self,w): return w["end"]-w["start"]>3 or float(w.get("score",1))<.2
    def refresh(self):
        self.lst.blockSignals(True); self.lst.clear()
        for w in self.words: self.lst.addItem(("⚠ " if self.bad(w) else "")+f'{w["start"]:07.2f}  {w["word"]}')
        self.lst.setCurrentRow(self.index); self.lst.blockSignals(False)
    def select(self,i,jump=False):
        if not 0<=i<len(self.words): return
        self.index=i; w=self.words[i]; self.lst.blockSignals(True); self.lst.setCurrentRow(i); self.lst.blockSignals(False)
        self.word_label.setText(w["word"]); self.a.setValue(w["start"]); self.b.setValue(w["end"]); self.warning.setText("Cần nghe lại: thời lượng hoặc điểm khớp bất thường." if self.bad(w) else "")
        if jump: self.seek(max(0,w["start"]-1))
        self.timeline.update()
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
            if self.src.exists(): shutil.copyfile(self.src,self.p/("words.reference.timeline_"+uuid.uuid4().hex+".json"))
            tmp=self.src.with_suffix(".tmp"); tmp.write_text(json.dumps(self.words,ensure_ascii=False,indent=2),encoding="utf-8"); os.replace(tmp,self.src)
            self.dirty=False; self.statusBar().showMessage("Đã lưu. Tạo lại preview MP4 trong cửa sổ xử lý AI trước khi xuất.")
        except OSError as e: QMessageBox.critical(self,"Lưu",str(e))
    def closeEvent(self,event):
        if self.dirty:
            answer=QMessageBox.question(self,"Thoát","Thoát và bỏ thay đổi chưa lưu?")
            if answer!=QMessageBox.StandardButton.Yes: event.ignore(); return
        self.player.stop(); event.accept()
    def change_audio(self,i):
        path=[self.p/"source.wav",self.p/"htdemucs/source/vocals.wav",self.p/"beat.wav"][i]
        if not path.exists(): self.statusBar().showMessage("Thiếu file âm thanh."); return
        self.player.stop(); self.player.setSource(QUrl.fromLocalFile(str(path.resolve())))
    def toggle(self):
        self.stop_at=None
        if self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState: self.player.pause()
        else: self.player.play()
    def space(self):
        if not self.record.isChecked(): self.toggle(); return
        if self.player.playbackState()!=QMediaPlayer.PlaybackState.PlayingState: self.player.play(); return
        i=self.index; t=self.player.position()/1000; w=self.words[i]; self.edit(i,t,t+max(.08,min(1,w["end"]-w["start"])))
        if self.words[i]["start"]==round(t,2) and i+1<len(self.words): self.select(i+1)
    def listen(self):
        w=self.words[self.index]; self.seek(max(0,w["start"]-1)); self.stop_at=min(self.total,w["end"]+1); self.player.play()
    def seek(self,t): self.player.setPosition(round(t*1000)); self.ensure_visible(t); self.tick(round(t*1000))
    def ensure_visible(self,t):
        if not self.left<=t<=self.left+self.span: self.scroll.setValue(round(max(0,min(self.total-self.span,t-self.span/4))*100))
    def scroll_changed(self,v): self.left=v/100; self.timeline.update()
    def zoom(self,factor):
        self.span=min(self.total,max(min(2,self.total),self.span*factor)); self.scroll.setMaximum(max(0,round((self.total-self.span)*100))); self.ensure_visible(self.player.position()/1000); self.timeline.update()
    def tick(self,ms):
        from html import escape
        t=ms/1000; self.time_label.setText(f"{t:.2f} / {self.total:.2f}s")
        if self.stop_at is not None and t>=self.stop_at: self.player.pause(); self.stop_at=None
        groups=[]
        for w in self.words:
            if not groups or groups[-1][-1].get("line")!=w.get("line") or (w.get("line") is None and len(groups[-1])>=8): groups.append([])
            groups[-1].append(w)
        active=next((i for i,g in enumerate(groups) if g[-1]["end"]+1>=t),len(groups)-1)
        lines=[]
        for g in groups[max(0,active):active+2]:
            if g[0]["start"]-4>t and not lines: continue
            lines.append(" ".join('<span style="color:'+("#ffdc00" if t>=w["start"] else "#ffffff")+'">'+escape(w["word"])+'</span>' for w in g))
        self.preview.setText("<br>".join(lines) or "♪")
        self.ensure_visible(t); self.timeline.update()

if __name__=="__main__":
    app=QApplication(sys.argv); app.setStyle("Fusion")
    app.setStyleSheet("QWidget{background:#20262e;color:#e7edf4} QPushButton{padding:7px;background:#34434c;border-radius:4px} QListWidget{background:#151a20} QDoubleSpinBox,QComboBox{background:#151a20;padding:5px}")
    try:
        p=sys.argv[1] if len(sys.argv)>1 else QFileDialog.getExistingDirectory(None,"Mở dự án karaoke")
        if p:
            w=Editor(p); w.show(); sys.exit(app.exec())
    except Exception as e: QMessageBox.critical(None,"Không mở được timeline",str(e)); sys.exit(1)
