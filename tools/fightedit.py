#!/usr/bin/env python3
"""Apply the dashboard auto-edit to one video, server-side with ffmpeg.
  fightedit.py IN.mp4 OUT.mp4 [--look auto|teal|...] [--text "WAIT FOR IT"] [--song song.mp3] [--musicvol 85] [--clipvol 15] [--flip]
Blurred zoomed fill behind, whole clip fitted on top, a tint, one burned-in caption, a song that starts on its loudest stretch.
"""
import sys, subprocess, json, os, argparse, numpy as np
from PIL import Image
FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "dela.ttf")
LOOKS = {
 'teal':  "eq=contrast=1.24:saturation=1.3:brightness=0.02,colorbalance=rs=-0.06:bs=0.08:rh=0.05:bh=0.05",
 'cold':  "eq=contrast=1.3:saturation=0.7,colorbalance=bs=0.14:bh=0.18:rs=-0.05,vignette=PI/4.5",
 'blood': "eq=contrast=1.4:saturation=0.85,colorbalance=rm=0.18:rh=0.14:bm=-0.08,vignette=PI/4",
 'film':  "curves=preset=vintage,eq=saturation=0.82:contrast=1.06",
 'noir':  "hue=s=0,eq=contrast=1.4:brightness=0.05,vignette=PI/4",
 'neon':  "hue=h=-16,eq=contrast=1.33:saturation=1.6:brightness=0.03",
 'gold':  "eq=contrast=1.12:saturation=1.35:brightness=0.03,colorbalance=rh=0.14:gm=0.04:bs=-0.08",
 'bleach':"eq=contrast=1.4:saturation=0.4:brightness=0.08",
 'toxic': "hue=h=12,eq=contrast=1.38:saturation=0.9,colorbalance=gm=0.12:gs=0.1:bm=-0.05,vignette=PI/4.5",
}
def probe(p):
    r=subprocess.run(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=width,height,duration","-show_entries","format=duration","-of","json",p],capture_output=True,text=True)
    j=json.loads(r.stdout); st=j["streams"][0]
    dur=float(st.get("duration") or j["format"]["duration"]); 
    has_a=subprocess.run(["ffprobe","-v","error","-select_streams","a:0","-show_entries","stream=index","-of","csv=p=0",p],capture_output=True,text=True).stdout.strip()!=""
    return int(st["width"]),int(st["height"]),dur,has_a
def pick_look(path,dur,n=0):
    f="/tmp/_frame.png"; subprocess.run(["ffmpeg","-v","error","-y","-ss",str(dur/3),"-i",path,"-vframes","1","-vf","scale=24:30",f],check=True)
    d=np.asarray(Image.open(f).convert("RGB"),float).reshape(-1,3); r,g,b=d[:,0],d[:,1],d[:,2]
    hi=d.max(1); lo=d.min(1); k=hi-lo; light=(r*.3+g*.59+b*.11).mean()/255; sat=(np.where(hi>0,k/np.maximum(hi,1),0)).mean()
    tot=k.sum() or 1
    red=k[(hi==r)&(g-lo<k*.35)].sum(); warm=k[(hi==r)&(g-lo>=k*.35)].sum(); green=k[hi==g].sum(); cool=k[hi==b].sum()
    if sat<.16: L=['noir','bleach']
    elif red/tot>.42: L=['blood','teal'] if light<.36 else ['teal','gold']
    elif green/tot>.4: L=['toxic','teal']
    elif cool/tot>.45: L=['neon','cold'] if light<.4 else ['cold','teal']
    elif light>.55: L=['film','gold']
    else: L=['teal','gold']
    return L[n%len(L)]
def song_start(path):
    raw=subprocess.run(["ffmpeg","-v","error","-i",path,"-ac","1","-ar","11025","-f","f32le","-"],capture_output=True).stdout
    a=np.frombuffer(raw,np.float32); hop=11025//4
    if len(a)<hop*8: return 0.0
    e=np.array([np.sqrt(np.mean(a[i:i+hop]**2)) for i in range(0,len(a)-hop,hop)])
    power=e+1.5*np.maximum(0,np.diff(e,prepend=e[:1])); span=min(80,len(e))
    best,at=-1,0; s=0.0
    for i in range(len(e)):
        s+=power[i]
        if i>=span: s-=power[i-span]
        if i>=span-1 and s>best: best,at=s,i-span+1
    return at/4.0
def esc(t): return t.upper().replace("\\"," ").replace("'"," ").replace(":","\\:").replace("%","\\%")
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("inp"); ap.add_argument("out")
    ap.add_argument("--look",default="auto"); ap.add_argument("--text",default=""); ap.add_argument("--song",default="")
    ap.add_argument("--musicvol",type=float,default=85); ap.add_argument("--clipvol",type=float,default=100); ap.add_argument("--flip",action="store_true"); ap.add_argument("--n",type=int,default=0)
    o=ap.parse_args()
    w,h,dur,has_a=probe(o.inp); look=o.look if o.look in LOOKS else pick_look(o.inp,dur,o.n)
    land = w/h > 1.1
    fg_scale = "scale=1080:-2" if land else "scale=-2:1920,crop=w='min(1080,iw)':h=1920"
    flip = ",hflip" if o.flip else ""
    vf=(f"[0:v]split=2[a][b];"
        f"[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=28:2,eq=brightness=-0.28{flip}[bg];"
        f"[b]{fg_scale}{flip}[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2[base];"
        f"[base]{LOOKS[look]}[look]")
    last="[look]"
    if o.text.strip():
        vf+=(f";[look]drawtext=fontfile='{FONT}':text='{esc(o.text.strip())}':fontsize=104:fontcolor=#ffd60a:"
             f"borderw=9:bordercolor=black@0.95:x=(w-text_w)/2:y=h*0.14:box=0[txt]"); last="[txt]"
    cmd=["ffmpeg","-v","error","-y","-i",o.inp]
    amap=None
    if o.song:
        st=song_start(o.song); cmd+=["-ss",f"{st:.2f}","-stream_loop","-1","-i",o.song]  # song is input 1
        parts=[f"[1:a]volume={o.musicvol/100:.2f}[m]"]
        if has_a and o.clipvol>0:
            parts.append(f"[0:a]volume={o.clipvol/100:.2f}[c]"); parts.append("[m][c]amix=inputs=2:duration=first:normalize=0[aout]")
        else:
            parts.append("[m]acopy[aout]")
        vf+=";"+";".join(parts); amap="[aout]"
    elif has_a:
        amap="0:a"
    cmd+= ["-filter_complex",vf,"-map",last]
    if amap: cmd+=["-map",amap]
    cmd+=["-t",f"{dur:.3f}","-r","30","-c:v","libx264","-preset","medium","-crf","20","-pix_fmt","yuv420p"]
    cmd+=(["-c:a","aac","-b:a","192k"] if amap else ["-an"])
    cmd+=["-movflags","+faststart",o.out]
    subprocess.run(cmd,check=True); print(json.dumps({"look":look,"land":land,"dur":round(dur,2),"out":o.out}))
main()
