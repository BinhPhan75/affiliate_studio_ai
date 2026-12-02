"""Export a saved local project without opening the legacy UI."""
import sys, os, json, uuid, subprocess, traceback
from pathlib import Path
from editor_settings import load_settings, background, VIDEO, audio_filter, export_text
from studio import duration, normalize_words, make_ass
from alignment_guard import assess, issue_text

def export(project,target):
    p=Path(project).resolve(); target=Path(target).resolve()
    if target.suffix.lower()!=".mp4": target=target.with_suffix(".mp4")
    settings=load_settings(p); bg=background(p,settings)
    if bg and target==bg: raise ValueError("Không được ghi đè video nền.")
    total=duration(p/"beat.wav")
    ref=p/"words.reference.json"
    words,_=normalize_words(json.loads((ref if ref.exists() else p/"words.json").read_text(encoding="utf-8-sig")),total)
    if ref.exists():
        problem=issue_text(assess(words,json.loads((p/"words.json").read_text(encoding="utf-8-sig"))))
        if problem: raise ValueError(problem+"\nCần khôi phục hoặc bổ sung lời trước khi xuất MP4.")
    vertical=settings["vertical"]; w,h=(1080,1920) if vertical else (1920,1080)
    name="export_"+uuid.uuid4().hex
    ass=p/(name+".ass"); temp=target.with_name(name+".mp4")
    try:
        make_ass(words,ass,vertical,settings)
        from logo_overlay import append_logo
        append_logo(ass,w,h,settings,total)
        args=["ffmpeg","-y","-nostats","-progress","pipe:1"]
        if bg and bg.suffix.lower() in VIDEO:
            if settings["mode"]!="original": args+=["-stream_loop","-1"]
            args+=["-i",str(bg)]
        elif bg: args+=["-loop","1","-framerate","30","-i",str(bg)]
        else: args+=["-f","lavfi","-i",f"color=c=0x172338:s={w}x{h}:r=30"]
        vf=f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps=30,tpad=stop_mode=clone:stop_duration={total},eq=brightness={(settings['brightness']-100)/100:.3f},ass={ass.name}"
        args+=["-i","beat.wav","-vf",vf,"-map","0:v:0","-map","1:a:0","-af",audio_filter(settings["tone"]),"-c:v","libx264","-preset","fast","-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-t",str(total),"-shortest","-movflags","+faststart",str(temp)]
        with (p/"export.log").open("w",encoding="utf-8") as log:
            with subprocess.Popen(args,cwd=p,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as proc:
                for line in proc.stdout:
                    log.write(line); log.flush()
                    if line.startswith("out_time_us="):
                        try: print(f"Export MP4: {min(100,max(0,int(line.split('=',1)[1])/1000000/total*100)):.1f}%",flush=True)
                        except ValueError: pass
                if proc.wait(): raise RuntimeError("FFmpeg failed; see export.log")
        os.replace(temp,target)
        print("Export MP4: 100%",flush=True)
    finally:
        ass.unlink(missing_ok=True); temp.unlink(missing_ok=True)

if __name__=="__main__":
    try: export(*sys.argv[1:])
    except Exception:
        traceback.print_exc(); sys.exit(1)
