"""Isolated AI worker: native crashes must not terminate the Studio UI."""
import sys, json, traceback, faulthandler, os
from pathlib import Path

def main():
    faulthandler.enable()
    method, audio, lyrics, output = sys.argv[1:]
    def progress(x): print("STUDIO_PROGRESS="+str(x),flush=True)
    def log(x): print(str(x),flush=True)
    print("AI worker starting: "+method,flush=True)
    import torch
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    if method=="ctc":
        from viet_lyrics import align_vietnamese
        words=align_vietnamese(Path(lyrics).read_text(encoding="utf-8"),audio,progress,log)
    elif method=="mms":
        from acoustic_align import acoustic_align
        words=acoustic_align(Path(lyrics).read_text(encoding="utf-8"),audio,progress,log)
    elif method=="viet":
        from viet_lyrics import transcribe_viet
        words=transcribe_viet(audio)
    else: raise ValueError("Unknown model")
    tmp=Path(output+".tmp")
    tmp.write_text(json.dumps(words,ensure_ascii=False),encoding="utf-8")
    os.replace(tmp,output)
    progress(100)

if __name__=="__main__":
    try: main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
