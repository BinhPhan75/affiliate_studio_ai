"""Reference lyrics alignment using ASR timestamps, not acoustic forced alignment."""
import re, unicodedata, difflib, math

def key(s):
    s=unicodedata.normalize("NFD",s.casefold().replace("đ","d"))
    return "".join(c for c in s if c.isalnum())

def tokens(text):
    return [(w,i) for i,line in enumerate(text.splitlines()) for w in line.split() if key(w)]

def align_text(text, raw, total):
    target=tokens(text)
    source=[x for x in raw if key(x["word"]) and math.isfinite(float(x["start"])) and math.isfinite(float(x["end"]))]
    if not target or not source: raise ValueError("Thiếu lời chuẩn hoặc dữ liệu nhận diện.")
    if len(target)>4000 or len(source)>4000: raise ValueError("Lời quá dài (tối đa 4000 từ).")
    source.sort(key=lambda x:float(x["start"]))
    # Monotone weighted edit alignment; cached similarities keep CPU cost low.
    from functools import lru_cache
    @lru_cache(maxsize=65536)
    def similarity(a,b):
        if a==b: return 1.0
        if min(len(a),len(b))<2: return 0.0
        return difflib.SequenceMatcher(None,a,b,autojunk=False).ratio()
    sk=[key(x["word"]) for x in source]
    tk=[key(w) for w,i in target]
    n,m=len(sk),len(tk)
    trace=[bytearray(m+1) for _ in range(n+1)]
    prev=[-0.65*j for j in range(m+1)]
    for j in range(1,m+1): trace[0][j]=2
    for i in range(1,n+1):
        cur=[-0.65*i]+[0.0]*m; trace[i][0]=1
        for j in range(1,m+1):
            sim=similarity(sk[i-1],tk[j-1])
            diag=prev[j-1]+(2*sim-0.6 if sim>=0.65 else -1.4)
            up=prev[j]-0.65; left=cur[j-1]-0.65
            if diag>=up and diag>=left: cur[j]=diag; trace[i][j]=0
            elif up>=left: cur[j]=up; trace[i][j]=1
            else: cur[j]=left; trace[i][j]=2
        prev=cur
    result=[None]*m; matched=0; i=n; j=m
    while i or j:
        op=trace[i][j]
        if i and j and op==0:
            if similarity(sk[i-1],tk[j-1])>=0.65:
                x=source[i-1]
                result[j-1]=(max(0,float(x["start"])),min(total,float(x["end"])))
                matched+=1
            i-=1; j-=1
        elif i and (not j or op==1): i-=1
        else: j-=1
    if matched/m<0.25: raise ValueError(f"Chỉ khớp gần đúng {matched/m:.1%}. Không đủ mốc tin cậy; dùng LRC/SRT đúng bản thu hoặc nhận diện lại bằng mô hình tốt hơn.")
    i=0
    while i<len(result):
        if result[i] is not None: i+=1; continue
        j=i
        while j<len(result) and result[j] is None: j+=1
        left=result[i-1][1] if i else max(0,result[j][0]-(j-i)*0.4)
        right=result[j][0] if j<len(result) else min(total,left+(j-i)*0.4)
        right=max(left,right)
        for k in range(i,j):
            result[k]=(left+(right-left)*(k-i)/(j-i),left+(right-left)*(k-i+1)/(j-i))
        i=j
    return [dict(word=w,line=line,start=t[0],end=t[1]) for (w,line),t in zip(target,result)],matched/len(target)

def timed_words(text,kind,total):
    rows=[]
    if kind=="lrc":
        for line in text.splitlines():
            tags=list(re.finditer(r"\[(\d+):(\d+(?:\.\d+)?)\]",line))
            lyric=re.sub(r"\[[^\]]*\]","",line).strip()
            if lyric:
                for m in tags: rows.append((int(m[1])*60+float(m[2]),None,lyric))
        rows.sort()
    elif kind=="srt":
        def seconds(s):
            h,m,sec=s.replace(",",".").split(":")
            return int(h)*3600+int(m)*60+float(sec)
        for block in re.split(r"\n\s*\n",text.strip()):
            lines=block.splitlines()
            for i,line in enumerate(lines):
                m=re.search(r"(\d+:\d+:\d+[,.]\d+)\s*-->\s*(\d+:\d+:\d+[,.]\d+)",line)
                if m:
                    rows.append((seconds(m[1]),seconds(m[2])," ".join(lines[i+1:])))
                    break
    else: raise ValueError("Định dạng không hỗ trợ.")
    result=[]
    for i,(a,b,line) in enumerate(rows):
        words=[w for w in line.split() if key(w)]
        if not words: continue
        if b is None: b=rows[i+1][0] if i+1<len(rows) else min(total,a+len(words)*0.5)
        b=min(total,b)
        if not 0<=a<b: raise ValueError("Timestamp phụ đề không hợp lệ.")
        for j,w in enumerate(words):
            result.append(dict(word=w,line=i,start=a+(b-a)*j/len(words),end=a+(b-a)*(j+1)/len(words)))
    if not result: raise ValueError("Không tìm thấy lời có timestamp.")
    return result
