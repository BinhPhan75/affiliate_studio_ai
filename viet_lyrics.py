"""Vietnamese singing CTC experiment; model license CC BY-NC 4.0."""
import unicodedata

def align_vietnamese(text, audio, progress, log):
    import torch, torchaudio
    from torch import nn
    from collections import OrderedDict
    from transformers import Wav2Vec2PreTrainedModel, Wav2Vec2Model, AutoTokenizer, AutoFeatureExtractor
    from transformers.modeling_outputs import CausalLMOutput
    class SingingCTC(Wav2Vec2PreTrainedModel):
        # Match the published checkpoint architecture, including its extra projection layers.
        def __init__(self, config):
            super().__init__(config)
            self.wav2vec2=Wav2Vec2Model(config)
            self.dropout=nn.Dropout(config.final_dropout)
            layers=OrderedDict()
            for i in range(1,4):
                layers[f"linear{i}"]=nn.Linear(config.hidden_size,config.hidden_size)
                layers[f"bn{i}"]=nn.BatchNorm1d(config.hidden_size)
                layers[f"activation{i}"]=nn.LeakyReLU()
                layers[f"drop{i}"]=nn.Dropout(config.final_dropout)
            self.feature_transform=nn.Sequential(layers)
            self.lm_head=nn.Linear(config.hidden_size,config.vocab_size)
            self.post_init()
        def forward(self,input_values):
            x=self.dropout(self.wav2vec2(input_values)[0])
            b,t,f=x.shape
            return CausalLMOutput(logits=self.lm_head(self.feature_transform(x.reshape(b*t,f)).reshape(b,t,f)))
    name="nguyenvulebinh/lyric-alignment"
    tok=AutoTokenizer.from_pretrained(name)
    extractor=AutoFeatureExtractor.from_pretrained(name)
    entries=[]; target=[]; lengths=[]
    for line_no,line in enumerate(text.splitlines()):
        for word in line.split():
            normalized=unicodedata.normalize("NFC","".join(c for c in word.lower() if c.isalpha() or c.isdigit()))
            if not normalized: continue
            ids=tok(normalized,add_special_tokens=False).input_ids
            if not ids or tok.unk_token_id in ids or tok.pad_token_id in ids:
                raise ValueError("Không mã hóa được từ: "+word+". Hãy viết theo cách phát âm.")
            entries.append((word,line_no)); target.extend(ids); lengths.append(len(ids))
            if tok.word_delimiter_token_id is not None: target.append(tok.word_delimiter_token_id)
    if not entries: raise ValueError("Lời trống.")
    if tok.word_delimiter_token_id is not None: target.pop()
    log("Nạp mô hình CTC nhạc Việt (chỉ thử nghiệm phi thương mại).")
    model,info=SingingCTC.from_pretrained(name,output_loading_info=True)
    if info.get("missing_keys") or info.get("mismatched_keys"):
        raise RuntimeError("Checkpoint không tương thích: "+str(info))
    model.eval()
    del info
    import soundfile as sf
    import gc
    import numpy as np
    stride=int(model.config.inputs_to_logits_ratio)
    block=200*stride
    context=50*stride
    parts=[]
    with sf.SoundFile(str(audio)) as f:
        sr=f.samplerate
        total=round(len(f)*16000/sr)
        if not 16000<=total<=16000*900: raise ValueError("Hỗ trợ audio từ 1 giây đến 15 phút.")
        log("Đọc từng đoạn WAV từ ổ cứng, không nạp toàn bộ bài hát vào RAM.")
        with torch.inference_mode():
            for start in range(0,total,block):
                end=min(total,start+block)
                left=max(0,start-context); right=min(total,end+context)
                first=round(left*sr/16000); last=min(len(f),round(right*sr/16000))
                f.seek(first)
                data=f.read(last-first,dtype="float32",always_2d=True)
                audio_part=torch.from_numpy(data.mean(axis=1))
                del data
                if sr!=16000: audio_part=torchaudio.functional.resample(audio_part,sr,16000)
                x=extractor(audio_part.numpy(),sampling_rate=16000,return_tensors="pt").input_values
                logits=model(x).logits[0]
                lo=(start-left)//stride; hi=min(logits.shape[0],(end-left)//stride)
                if hi>lo: parts.append(logits[lo:hi].log_softmax(-1).cpu().clone())
                del audio_part,x,logits
                progress(90*end/total)
    del model, extractor
    gc.collect()
    log("Đã giải phóng mô hình; bắt đầu căn chỉnh CTC.")
    emission=torch.cat(parts)
    del parts
    gc.collect()
    blank=tok.pad_token_id
    path,scores=torchaudio.functional.forced_align(emission.unsqueeze(0),torch.tensor([target],dtype=torch.int32),blank=blank)
    spans=torchaudio.functional.merge_tokens(path[0],scores[0].exp(),blank=blank)
    if [s.token for s in spans]!=target: raise RuntimeError("Chuỗi căn chỉnh không khớp lời.")
    words=[]; index=0
    for (word,line),n in zip(entries,lengths):
        group=spans[index:index+n]; index+=n+(tok.word_delimiter_token_id is not None)
        words.append(dict(word=word,line=line,start=group[0].start*stride/16000,end=group[-1].end*stride/16000,score=sum(float(s.score) for s in group)/n))
    progress(100)
    return words

def transcribe_viet(audio):
    from transformers import pipeline
    import soundfile as sf
    import torch, torchaudio
    x,sr=sf.read(str(audio),dtype="float32",always_2d=True)
    x=torch.from_numpy(x.mean(axis=1))
    if sr!=16000: x=torchaudio.functional.resample(x,sr,16000)
    pipe=pipeline("automatic-speech-recognition",model="kelvinbksoh/whisper-small-vietnamese-lyrics-transcription",device=-1,chunk_length_s=30)
    out=pipe({"array":x.numpy(),"sampling_rate":16000},return_timestamps="word",batch_size=1)
    return [dict(word=c["text"].strip(),start=float(c["timestamp"][0]),end=float(c["timestamp"][1])) for c in out["chunks"] if c["text"].strip() and None not in c["timestamp"]]
