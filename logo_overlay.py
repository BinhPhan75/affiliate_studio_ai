"""Fixed-position animated vector watermark, rendered using ASS (no external asset or API)."""
import math
def geometry(w,h,s):
    z=w*s["logo_size"]/100/460
    x=round(w*.025) if s["logo_position"]=="left" else round(w*.975-460*z)
    return x,round(h*.025),z
def bars(t):
    return [int(8+36*(.5+.5*math.sin(2*math.pi*t*1.6+i*.8))*(.65+.35*math.sin(i*.45))) for i in range(9)]
def append_logo(path,w,h,s,total):
    if not s.get("logo_enabled"): return
    x,y,z=geometry(w,h,s)
    def stamp(t):
        n=round(t*100); return f"{n//360000}:{n//6000%60:02}:{n//100%60:02}.{n%100:02}"
    def event(a,b,layer,tag,txt):
        return f"Dialogue: {layer},{stamp(a)},{stamp(b)},Karaoke,,0,0,0,,{{"+tag+"}"+txt+"\n"
    bs=chr(92)
    def tags(px,py,color,size=0):
        return bs+"an7"+bs+f"pos({round(x+px*z)},{round(y+py*z)})"+bs+"1c&H"+color+"&"+bs+"bord0"+bs+"shad0"+bs+"alpha&H"+f"{round(255*(100-s.get('logo_opacity',90))/100):02X}"+"&"+(bs+f"fs{max(1,round(size*z))}" if size else "")
    def shape(px,py,ww,hh,color,a,b,layer):
        W=max(1,round(ww*z)); H=max(1,round(hh*z))
        return event(a,b,layer,tags(px,py,color)+bs+"p1",f"m 0 0 l {W} 0 {W} {H} 0 {H}")
    # Transparent watermark; no backing plate.
    with path.open("a",encoding="utf-8") as out:
        out.write("\n")
        out.write(event(0,total,5,tags(8,0,"FFFFFF",45)+bs+"fnSegoe UI Emoji","🎙"))
        out.write(event(0,total,5,tags(14,47,"FFFFFF",57)+bs+"b1"+bs+"fnArial","HoangMy"))
        out.write(event(0,total,5,tags(16,105,"E5DF19",39)+bs+"b1"+bs+"fnArial","KARAOKE"))
        step=.12 if s.get("logo_animated",True) else max(.12,total)
        for i in range(math.ceil(total/step)):
            a=i*step;b=min(total,a+step)
            for j,height in enumerate(bars(a if s.get("logo_animated",True) else 0)):
                out.write(shape(115+j*28,48-height,18,height,"DCCF15",a,b,3))
