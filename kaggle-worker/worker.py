# Runs inside a private Kaggle batch notebook.
import json, time, gc, subprocess, sys
from pathlib import Path
subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "diffusers==0.43.0", "transformers==5.24.1", "accelerate", "sentencepiece", "imageio", "imageio-ffmpeg", "safetensors"])
import torch
from PIL import Image, ImageOps
from huggingface_hub import hf_hub_download
from diffusers import LTXImageToVideoPipeline, LTXVideoTransformer3DModel, AutoencoderKLLTXVideo
from diffusers.utils import export_to_video
assert torch.cuda.is_available(), "CUDA unavailable"
manifests=list(Path("/kaggle/input").rglob("jobs.json"))
assert len(manifests)==1, "Expected one batch manifest"
manifest=json.loads(manifests[0].read_text(encoding="utf-8"))
assert manifest["preset"]=="LTX_STD_8S_VERTICAL"
root=manifests[0].parent
out=Path("/kaggle/working")
repo="Lightricks/LTX-Video"
cache="/tmp/ltx_cache"
checkpoint=hf_hub_download(repo, "ltxv-2b-0.9.6-distilled-04-25.safetensors", cache_dir=cache)
transformer=LTXVideoTransformer3DModel.from_single_file(checkpoint, torch_dtype=torch.float16)
vae=AutoencoderKLLTXVideo.from_single_file(checkpoint, torch_dtype=torch.float16)
pipe=LTXImageToVideoPipeline.from_pretrained(repo, transformer=transformer, vae=vae, dtype=torch.float16, cache_dir=cache)
pipe.enable_model_cpu_offload(gpu_id=0)
pipe.vae.enable_tiling()
report={"project_id":manifest["project_id"],"batch_id":manifest["batch_id"],"jobs":[]}
for job in manifest["jobs"]:
    scene=job["scene_id"]
    start=time.monotonic()
    image=ImageOps.fit(Image.open(root/job["image"]).convert("RGB"),(704,1280))
    target=out/(scene+"_V01.mp4")
    try:
        with torch.inference_mode():
            result=pipe(image=image,prompt=job["prompt"],width=704,height=1280,num_frames=193,frame_rate=24,num_inference_steps=8,guidance_scale=1.0,decode_timestep=0.05,decode_noise_scale=0.025,max_sequence_length=128,generator=torch.Generator("cuda:0").manual_seed(42))
        export_to_video(result.frames[0],str(target),fps=24)
        del result
        report["jobs"].append({"scene_id":scene,"status":"ok","file":target.name,"seconds":round(time.monotonic()-start,2)})
    except Exception as exc:
        target.unlink(missing_ok=True)
        report["jobs"].append({"scene_id":scene,"status":"error","error":str(exc)})
    finally:
        pipe.maybe_free_model_hooks()
        gc.collect()
        torch.cuda.empty_cache()
        (out/"batch-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    if report["jobs"][-1]["status"]=="error":
        break
print(json.dumps(report,ensure_ascii=False))
