"""Local publication kit and account configuration (no upload)."""
import json, subprocess, shutil, webbrowser
from pathlib import Path
from project_library import atomic_json
PLATFORMS={"YouTube":"https://console.cloud.google.com/apis/credentials","Facebook":"https://developers.facebook.com/apps/","TikTok":"https://developers.tiktok.com/"}
ACCOUNTS=Path(__file__).resolve().parent/"publication_accounts.json"
def metadata(project):
    p=Path(project); name=p.name
    try: return json.loads((p/"publication.json").read_text(encoding="utf-8"))
    except FileNotFoundError: return {"title":name+" | Karaoke Beat | HoangMy Karaoke","description":"Karaoke beat – "+name+" | HoangMy Karaoke","hashtags":"#HoangMyKaraoke #Karaoke #NhacKaraoke"}
def thumbnail(project):
    p=Path(project); video=next((p/n for n in ("karaoke.mp4","karaoke_vertical.mp4") if (p/n).exists()),None)
    if not video: raise ValueError("Xuất MP4 trước khi tạo thumbnail.")
    target=p/"thumbnail.jpg"
    subprocess.run(["ffmpeg","-y","-ss","0","-i",str(video),"-frames:v","1","-vf","scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2","-q:v","2",str(target)],check=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    return target
def show_dialog(parent,project):
    import tkinter as tk
    from tkinter import ttk,messagebox
    p=Path(project); win=tk.Toplevel(parent); win.title("Xuất bản V1.2"); win.geometry("690x640")
    frame=ttk.Frame(win,padding=16);frame.pack(fill="both",expand=True)
    data=metadata(p); entries={}
    for k,label in [("title","Tiêu đề"),("description","Mô tả"),("hashtags","Hashtag")]:
        ttk.Label(frame,text=label).pack(anchor="w"); v=tk.StringVar(value=data.get(k,""));entries[k]=v;ttk.Entry(frame,textvariable=v).pack(fill="x",pady=4)
    def save():
        atomic_json(p/"publication.json",{k:v.get() for k,v in entries.items()});messagebox.showinfo("Xuất bản","Đã lưu bộ nội dung.",parent=win)
    def thumb():
        try: messagebox.showinfo("Thumbnail",str(thumbnail(p)),parent=win)
        except Exception as e: messagebox.showerror("Thumbnail",str(e),parent=win)
    ttk.Button(frame,text="Lưu nội dung xuất bản",command=save).pack(fill="x")
    ttk.Button(frame,text="Tạo thumbnail JPG từ MP4",command=thumb).pack(fill="x",pady=5)
    ttk.Label(frame,text="Tài khoản nền tảng (chưa xác thực OAuth)",wraplength=600).pack(anchor="w",pady=10)
    try: accounts=json.loads(ACCOUNTS.read_text(encoding="utf-8"))
    except FileNotFoundError: accounts={}
    fields={}
    for platform,url in PLATFORMS.items():
        row=ttk.Frame(frame);row.pack(fill="x",pady=5)
        ttk.Label(row,text=platform,width=12).pack(side="left")
        v=tk.StringVar(value=accounts.get(platform,""));fields[platform]=v
        ttk.Entry(row,textvariable=v).pack(side="left",fill="x",expand=True)
        ttk.Button(row,text="Cổng API",command=lambda u=url:webbrowser.open(u)).pack(side="right")
    def save_accounts():
        atomic_json(ACCOUNTS,{k:v.get().strip() for k,v in fields.items()}); messagebox.showinfo("Tài khoản","Đã lưu tên/ID kênh. Chưa kết nối OAuth.",parent=win)
    ttk.Button(frame,text="Lưu tên / ID kênh",command=save_accounts).pack(fill="x")
    ttk.Label(frame,text="Không nhập mật khẩu hoặc token. V1.2 hiện chỉ chuẩn bị cấu hình; đăng tự động chưa khả dụng.",wraplength=600).pack(anchor="w",pady=12)
