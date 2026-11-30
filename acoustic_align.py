"""Experimental MMS acoustic alignment, for evaluation only (check model license)."""
import re, unicodedata, math

def acoustic_align(text, vocal, progress=lambda x:None, log=lambda x:None):
    import torch
    import torchaudio
    from torchaudio.pipelines import MMS_FA as bundle
    entries=[]
    for line_id,line in enumerate(text.splitlines()):
        for word in line.split():
            norm=unicodedata.normalize("NFD",word.lower().replace("đ","d"))
            norm="".join(c for c in norm if "a"<=c<="z")
            if norm: entries.append((word,line_id,norm))
            elif any(c.isalnum() for c in word): raise ValueError("Hãy viết số và ký tự đặc biệt thành chữ.")
    if not entries or len(entries)>3000: raise ValueError("Lời trống hoặc quá dài.")
    waveform,sr=torchaudio.load(str(vocal),backend="soundfile")
    waveform=waveform.mean(dim=0,keepdim=True)
    if sr!=bundle.sample_rate: waveform=torchaudio.functional.resample(waveform,sr,bundle.sample_rate)
    rate=bundle.sample_rate
    log("Nạp MMS_FA CPU (lần đầu tải mô hình lớn).")
    model=bundle.get_model().eval()
    tokenizer=bundle.get_tokenizer()
    aligner=bundle.get_aligner()
    total=waveform.size(-1)
    if total<rate: raise ValueError("Âm thanh quá ngắn.")
    if total>rate*900: raise ValueError("Bản thử nghiệm hỗ trợ tối đa 15 phút.")
    # Wav2Vec2 has a 320-sample frame stride and 400-sample receptive field at 16 kHz.
    # Use overlapping context, retain only frames belonging to each central interval.
    stride=320
    block=rate*15
    context=rate*2
    pieces=[]
    with torch.inference_mode():
        for start in range(0,total,block):
            end=min(total,start+block)
            left=max(0,start-context)
            right=min(total,end+context)
            emission,_=model(waveform[:,left:right])
            lo=(start-left)//stride
            hi=min(emission.size(1),(end-left)//stride)
            if hi>lo: pieces.append(emission[0,lo:hi].cpu())
            progress(90*end/total)
    if not pieces: raise ValueError("Không có dữ liệu âm học.")
    emissions=torch.cat(pieces,dim=0).contiguous()
    del model,pieces,waveform
    log("Căn chỉnh toàn bộ lời theo chuỗi xác suất âm học.")
    spans=aligner(emissions,tokenizer([x[2] for x in entries]))
    if len(spans)!=len(entries): raise RuntimeError("Số từ căn chỉnh không khớp.")
    result=[]
    for (word,line,_),group in zip(entries,spans):
        if not group: raise RuntimeError("Không tìm được mốc âm học cho một từ.")
        start=group[0].start*stride/rate
        end=min(total/rate,group[-1].end*stride/rate)
        score=sum(float(s.score)*(s.end-s.start) for s in group)/max(1,sum(s.end-s.start for s in group))
        result.append(dict(word=word,line=line,start=start,end=end,score=score))
    avg=sum(w["score"] for w in result)/len(result)
    log(f"Điểm âm học trung bình: {avg:.3f} (không phải tỷ lệ chính xác). Cần nghe thử toàn bài.")
    progress(100)
    return result
