"""Conservative alignment checks and ASR-timed recovery; never invent missing lyrics."""
from difflib import SequenceMatcher
from lyrics_align import key
def coverage_gaps(words,raw,include_edges=False):
    """Flag long missing intervals with substantial independent ASR evidence."""
    if not words or not raw: return []
    gaps=[]
    bounds=[(float(a["end"]),float(b["start"])) for a,b in zip(words,words[1:])]
    if include_edges:
        bounds=[(0,float(words[0]["start"]))]+bounds+[(float(words[-1]["end"]),float(raw[-1]["end"]))]
    for a,b in bounds:
        if b-a<20: continue
        inside=[w for w in raw if float(w["start"])>=a and float(w["end"])<=b]
        if len(inside)>=12 and sum(float(w["end"])-float(w["start"]) for w in inside)>=6:
            gaps.append((round(a,2),round(b,2)))
    return gaps

def assess(words, raw):
    long=[(i+1,round(float(w["start"]),2),round(float(w["end"]),2)) for i,w in enumerate(words) if float(w["end"])-float(w["start"])>8]
    a=[key(w["word"]) for w in words if key(w["word"])]
    b=[key(w["word"]) for w in raw if key(w["word"])]
    sm=SequenceMatcher(None,a,b,autojunk=False)
    missing=[(j,k) for tag,i,h,j,k in sm.get_opcodes() if tag=="insert" and k-j>=8]
    short=bool(b and len(a)<.75*len(b) and not all(w.get("proofread_asr") for w in words))
    return {"long_words":long,"reference_count":len(a),"asr_count":len(b),"possible_missing_repeat":short,"unmatched_asr_blocks":missing,"coverage_gaps":coverage_gaps(words,raw)}
def issue_text(report):
    problems=[]
    if report["long_words"]:
        problems.append("Có %d chữ kéo dài hơn 8 giây: "%len(report["long_words"])+", ".join(f"#{i} ({a:.2f}–{b:.2f}s)" for i,a,b in report["long_words"][:8]))
    if report["possible_missing_repeat"]:
        problems.append(f'Lời chuẩn chỉ có {report["reference_count"]} từ, AI nghe {report["asr_count"]} từ. Có thể thiếu đoạn hát lặp; AI cũng có thể nhận sai.')
    if report.get("coverage_gaps"):
        problems.append("Khoảng mất lời so với AI gốc: "+", ".join(f"{a:.2f}–{b:.2f}s" for a,b in report["coverage_gaps"]))
    return "\n".join(problems)
def recover(words,raw):
    """Keep all ASR timings; substitute only exact or locally corroborated reference words."""
    if not raw: raise ValueError("Thiếu dữ liệu AI gốc.")
    a=[key(w["word"]) for w in words]; b=[key(w["word"]) for w in raw]
    out=[dict(word=w["word"].strip(),start=w["start"],end=w["end"],timing_source="asr_recovery",needs_review=True) for w in raw]
    sm=SequenceMatcher(None,a,b,autojunk=False)
    for tag,i,h,j,k in sm.get_opcodes():
        if tag=="equal":
            for q in range(h-i):
                out[j+q]["word"]=words[i+q]["word"].strip()
                out[j+q]["needs_review"]=False
    # Reuse unambiguous spelling corrections from exact neighboring contexts,
    # including repeated passages. Do not guess text in unmatched sections.
    lookup={}
    for i in range(1,len(a)-1):
        lookup.setdefault(tuple(a[i-1:i+2]),set()).add(words[i]["word"].strip())
    for j in range(1,len(b)-1):
        options=lookup.get(tuple(b[j-1:j+2]),set())
        if len(options)==1:
            out[j]["word"]=next(iter(options)); out[j]["needs_review"]=False
    return out
