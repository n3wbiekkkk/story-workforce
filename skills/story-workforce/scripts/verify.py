"""Read-only QC of a story edit and a separately named MP4/SRT. Write JSON to stdout."""
import argparse, json, subprocess as sp, re, sys, wave, math, tempfile
from pathlib import Path
from studio import require, digest
from portable import utf8_console
def read(f):return json.loads(f.read_text(encoding="utf-8-sig"))
def tc(t):
    m=re.fullmatch(r"(\d{2,}):([0-5]\d):([0-5]\d),(\d{3})",t)
    require(m, "bad SRT timestamp "+t)
    h,n,s,ms=map(int,m.groups())
    return ((h*60+n)*60+s)*1000+ms
def srtcheck(file,expected,limit):
    lines=re.split(r'\n[ \t]*\n',file.read_text(encoding='utf-8-sig').strip())
    require(len(lines)==len(expected),f"{len(lines)} SRT vs {len(expected)} planned")
    last=0;short=[]
    for i,(line,(a,b,txt)) in enumerate(zip(lines,expected),1):
        idx,stamp,text=line.split('\n',2);u,v=map(tc,stamp.split(' --> '))
        require(i==int(idx) and text==txt,f"SRT text or number {i}")
        require(last<=u<v<=limit and abs(u-round(a*1000))<=1 and abs(v-round(b*1000))<=1,f"SRT overlap or drift {i}")
        last=v
        if v-u<700:short.append(i)
    return short
def timeline(p,edit,fps=24):
    plan=read(p)
    require(len(plan)>0 and len(set(q["id"] for q in plan))==len(plan),'missing/duplicate id')
    chapters=list(dict.fromkeys(q['chapter'] for q in plan))
    require(chapters==list(range(1,len(chapters)+1)) and [q['chapter']for q in plan]==sorted(q['chapter']for q in plan),'chapter order')
    frames=0;expected=[];boundaries=[];positions=[];taken={};voices=set()
    for j in chapters:
        d=read(edit/f'time{j:02d}.json')
        require(d['fps']==fps,f"timeline expects {fps} fps, chapter {j}")
        qlist=[q for q in plan if q['chapter']==j]; subs=iter(d['subs'])
        require(len(qlist)==len(d['cues']),f"count {j}")
        boundaries.append((frames/fps,qlist[0]['title']))
        local=0
        for index,(q,r) in enumerate(zip(qlist,d['cues']),1):
            k=q['id']
            require(all(q.get(x)==r.get(x) for x in ('id','title','chapter','r','text','shot','src','gap')) and r['num']==index,f"plan mismatch {k}")
            n=r['frames']
            require(isinstance(n,int) and n>0 and r['start']==local and len(r['amp'])==len(r['wave'])==n,f"frame coverage {k}")
            require(all(isinstance(v,(int,float)) and 0<=v<=1 for a in ('amp','wave') for v in r[a]),f"envelope {k}")
            if q.get('src'):
                src=q['src']; key=(q['r'].upper()," ".join(q['text'].replace('|',' ').split()))
                require(src in taken or src==k, f"unknown source {src}")
                require(taken.setdefault(src,key)==key and q['r']!='-',f"replay {k}")
                voices.add(key[0])
                require(Path(r['file'].replace(chr(92),'/')).stem==src and max(r['amp'])>0,f"unvoiced {k}")
                start=local/fps+r['delay'];end=start+r['dur']
                require(r['delay']>=0 and r['dur']>0 and end<=(local+n)/fps+.0001,f"voice cut {k}")
                positions.append((k,start+frames/fps,end+frames/fps))
                prev=start
                for part in q['text'].split('|'):
                    s=next(subs,None)
                    require(s and part and part==s[2] and abs(s[0]-prev)<.002 and s[0]<s[1]<=(local+n)/fps+.001,f"subtitle cue {k}")
                    expected.append((frames/fps+s[0],frames/fps+s[1],s[2]))
                    prev=s[1]
                require(prev>=end-.002,f"subtitle ends early {k}")
            else:require(q['r']=='-' and r['dur']==0,f"unexpected speech {k}")
            local+=n
        require(local==d['frames'] and next(subs,None) is None,f"chapter {j} length or extra subtitle")
        frames+=local
    return dict(events=len(plan),roles=len(voices),sources=len(taken),speech=len(positions),replays=len(positions)-len(taken),nonverbal=len(plan)-len(positions),frames=frames),expected,boundaries,positions
def probe(path):
    return json.loads(sp.check_output(['ffprobe','-v','error','-show_streams','-show_chapters','-of','json',str(path)]))
def run(a):
    fps=a.fps
    stats,subs,chap,positions=timeline(a.plan,a.edit,fps)
    stats['fps']=fps
    n=stats['frames']; length=n/fps
    stats.update(duration=length,subtitles=len(subs),chapters=len(chap),short_subs_review=srtcheck(a.srt,subs,round(1000*length)))
    info=probe(a.movie)
    v,=[q for q in info['streams'] if q['codec_type']=='video']
    u,=[q for q in info['streams'] if q['codec_type']=='audio']
    require((v['codec_name'],v['width'],v['height'],int(v['nb_frames']),v['avg_frame_rate'])==('h264',1920,1080,n,f'{fps}/1'),"video profile or frames")
    require((u['codec_name'],u['sample_rate'],u['channels'])==('aac','48000',2),"audio profile")
    require(max(abs(float(t['duration'])-length) for t in (v,u))<=1/fps,"duration mismatch")
    require(len(chap)==len(info['chapters']),"chapter count")
    for (start,title),c in zip(chap,info['chapters']):
        require(abs(float(c['start_time'])-start)<.002 and c['tags']['title']==title,f"chapter {title}")
    pts=sp.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','packet=pts_time','-of','csv=p=0',str(a.movie)])
    times=sorted(float(s.split(',')[0]) for s in pts.decode().splitlines() if s.strip())
    require(len(times)==n,"missing packets")
    stats['pts_error_ms']=round(1000*max(abs(x-i/fps)for i,x in enumerate(times)),5)
    require(stats['pts_error_ms']<2,"PTS drift")
    stats['sha256']=digest(a.movie)
    stats.update(decoded=False,compared_pcm=False)
    ff=['ffmpeg','-nostdin','-hide_banner','-nostats','-v','error','-xerror','-i',str(a.movie)]
    if a.decode:
        sp.run(ff+['-map','0:v:0','-map','0:a:0','-f','null','-'],check=True)
        r=sp.run(['ffmpeg','-nostdin','-hide_banner','-nostats','-i',str(a.movie),'-vn','-af','ebur128=peak=true:framelog=verbose','-f','null','-'],stderr=sp.PIPE,check=True,encoding='utf-8',errors='replace').stderr.split('Summary:')[-1]
        stats.update(decoded=True,lufs=float(re.search(r'I:\s+([-\d.]+) LUFS',r)[1]),dbtp=float(re.search(r'Peak:\s+([-\d.]+) dBFS',r)[1]))
    if a.pcm:
        import numpy as np
        samples=n*(48000//fps)
        with wave.open(str(a.pcm),'rb') as h, tempfile.TemporaryFile() as raw:
            require(h.getparams()[:4]==(2,2,48000,samples),"master length or channels")
            sp.run(ff+['-vn','-ar','48000','-ac','2','-f','s16le','-'],stdout=raw,check=True)
            require(samples*4<=raw.tell()<=(samples+2048)*4,"decoded audio length")
            corr=[]; ears={}
            for key,start,end in positions:
                off=round(48000*start);count=round(end*48000)-off
                raw.seek(off*4);h.setpos(off)
                x,y=[np.frombuffer(b,dtype='<i2').reshape(-1,2).astype(float) for b in (raw.read(count*4),h.readframes(count))]
                den=math.sqrt(float((x*x).sum()*(y*y).sum()))
                require(den>0,f"silent mix {key}")
                score=float((x*y).sum()/den);corr.append((score,key))
                if key in a.ears:ears[key]=round(10*math.log10(((x[:,0]**2).sum()+1)/((x[:,1]**2).sum()+1)),2)
            require(len(corr) and min(corr)[0]>.92,f"check audio alignment {min(corr) if corr else None}")
            require(not set(a.ears)-ears.keys(),"unknown stereo cue")
            stats.update(compared_pcm=len(corr),worst_correlation=min(corr),left_minus_right_dB=ears)
    return stats
if __name__=="__main__":
    utf8_console()
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("plan","edit","movie","srt"):p.add_argument(arg,type=Path)
    p.add_argument("--fps",type=int,choices=(24,25,30,48,50,60),default=24,help="integer frames per second, default 24")
    p.add_argument("--decode",action="store_true")
    p.add_argument("--pcm",type=Path)
    p.add_argument("--ears",nargs="*",default=[])
    args=p.parse_args()
    if args.ears and not args.pcm:p.error("--ears requires --pcm")
    try:print(json.dumps(run(args),ensure_ascii=False,indent=2,allow_nan=False))
    except (ValueError,KeyError,IndexError,TypeError,OSError,sp.CalledProcessError,ImportError,wave.Error) as e:sys.exit("STOP "+str(e))
