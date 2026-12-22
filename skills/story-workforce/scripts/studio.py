"""Compile a versioned, local story project. No network, voice calls or destructive updates."""
import argparse, csv, hashlib, json, math, re, shutil, sys, tempfile, wave
from pathlib import Path
from portable import portable_name, relative_name, utf8_console

HEAD = {
 "cast": "voice name direction options chosen",
 "cues": "id chapter title r shot gap text src mood visible action sound",
 "auditions": "voice option source cue wav sha256",
 "listening": "cue take text_check actor_check performance mix decision reason",
 "continuity": "cue place time visible gaze hands feet props entry exit light speaker_sounds_from",
 "clues": "clue first_cue innocent_reading second_cue reveal_cue audio_only consequence",
 "takes": "src voice ref_sha256 wav sha256 take approved"
}
def require(ok, message):
    if not ok: raise ValueError(message)
def save(p, d):
    with p.open('w',encoding='utf-8',newline='\n') as f:
        f.write(json.dumps(d, ensure_ascii=False, indent=2, allow_nan=False)+"\n")
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1<<20),b''): h.update(b)
    return h.hexdigest()
def table(p, name, items=()):
    with (p/(name+".csv")).open("x",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow(HEAD[name].split())
        w.writerows(items)
def read(root, name):
    with (root/(name+".csv")).open(encoding="utf-8-sig",newline="") as f:
        d=csv.DictReader(f,strict=True)
        require(d.fieldnames==HEAD[name].split(),f"{name}.csv columns must be {HEAD[name]}")
        out=[]
        for row in d:
            require(None not in row and None not in row.values(), f"{name} line {d.line_num}: missing/extra column")
            out.append({k:v.strip() for k,v in row.items()})
        return out
def norm(t):
    return " ".join(t.replace('|',' ').split())
def new(root):
    root.mkdir(parents=True,exist_ok=False)
    for v in HEAD: table(root,v)
    for v in ("audio","shots","builds","notes"): (root/v).mkdir()
    shutil.copyfile(Path(__file__).resolve().parents[1]/'assets'/'brief.md',root/'brief.md')
def makeplan(root):
    cast={}
    for c in read(root,"cast"):
        k=portable_name(c["voice"])
        require(re.fullmatch(r"[A-Z][A-Z0-9_]*",k) and k not in cast and c["name"] and c["direction"], f"invalid or repeated voice {k}")
        c["options"]=int(c["options"])
        require(c['options']>0,f"{k} options")
        if c["chosen"]:
            c["chosen"]=int(c["chosen"])
            require(1<=c["chosen"]<=c["options"],f"{k} chosen")
        cast[k]=c
    plan=[]; jobs={}; chapters={}; shots=[]; ids=set(); prev=(0,0); used=set()
    for c in read(root,"cues"):
        k=c['id']; ch=int(c["chapter"]); r=c['r']; v=r.upper(); src=c['src']
        require(re.fullmatch(r"[0-9]{5}",k) and int(k[:2])==ch and int(k[2:])>0 and k not in ids,f"{k} expected unique CCNNN")
        require(1<=ch<=99 and prev<(ch,int(k[2:])) and ch<=prev[0]+1,f"{k} chapter/order")
        prev=(ch,int(k[2:]));ids.add(k)
        require(c["title"] and chapters.setdefault(ch,c["title"])==c["title"],f"{k} inconsistent chapter title")
        gap=float(c["gap"]);require(math.isfinite(gap) and gap>=0 and (r!='-' or gap>0),f"{k} invalid gap")
        require(c['shot'] and c['action'] and c['text'] and not any(s in c['text'] for s in '\r\n[]') and all(x.strip()==x and x for x in c['text'].split('|')), f"{k} shot/action/text or subtitle split")
        q=dict(id=k,chapter=ch,title=c['title'],r=r,shot=c['shot'],gap=gap,text=c['text'])
        if r=="-":
            require(not src and not c["mood"],f"{k} silent cue cannot have audio source or acting tag")
        else:
            require(v in cast and src,f"{k} missing actor or src")
            used.add(v); q["src"]=src
            if src==k:
                require(c["mood"],f"{k} missing direction")
                jobs[k]=dict(key=k,role=r,voice=v,text=norm(c['text']),mood=c['mood'])
            else:
                first=jobs.get(src)
                require(first and first['voice']==v and norm(c['text'])==first['text'] and c["mood"] in ("",first["mood"]),f"{k} replay differs from {src} or refers forward")
        plan.append(q)
        shots.append({x:c[x] for x in ("id","visible","action","sound","shot")})
    require(bool(plan),"empty plan")
    require(set(cast)==used, "unmatched cast "+str(sorted(set(cast)^used)))
    return cast,plan,jobs,shots
def verifywav(root,row):
    row['wav']=relative_name(row['wav'])
    name=row['wav']; path=(root/name).resolve()
    require(name and not Path(name).is_absolute() and root in path.parents and path.is_file(),f"bad WAV path {name}")
    sha=digest(path)
    require(sha==row["sha256"],f"hash mismatch {name}")
    with wave.open(str(path),"rb") as w:
        rate=w.getframerate(); n=w.getnframes()
        require(w.getnchannels()==1 and w.getsampwidth()==2 and n>0 and rate>0,f"need mono PCM16 {name}")
        b=w.readframes(n)
        require(len(b)==2*n and any(b), f"empty or truncated {name}")
    return path,n/rate
def lock(root,stage,cast,jobs):
    rows=read(root,"auditions"); options={}; taken=set(); anchors={}; texts={}; prompts={}
    for a in rows:
        v=a["voice"]; n=int(a["option"]); k=a["cue"]
        require(v in cast and (v,n) not in options and 1<=n<=cast[v]['options'],f"invalid audition {v} {n}")
        require(a["source"] and a["source"] not in taken, f"duplicate or empty source {a['source']}")
        require(k in jobs and jobs[k]["voice"]==v and prompts.setdefault(v,k)==k,f"audition cue mismatch {v} {k}")
        path,seconds=verifywav(root,a)
        options[v,n]=a,path,seconds; taken.add(a['source'])
    (stage/'refs').mkdir()
    for v,c in cast.items():
        n=c['chosen']
        require(n and all((v,i) in options for i in range(1,c['options']+1)),f"{v} needs complete options and explicit selection")
        a,p,seconds=options[v,n]; k=a["cue"]
        dest=stage/"refs"/(v+".wav"); shutil.copyfile(p,dest)
        require(digest(dest)==a["sha256"],"copy changed")
        anchors[v]=dict(name=c["name"],number=n,source=a["source"],cue=k,sha256=a["sha256"],seconds=seconds)
        texts[v]=jobs[k]["text"]
    save(stage/"anchors.json",anchors)
    save(stage/'refs'/'task.json',dict(refs=texts,selection=anchors))
    return anchors
def conform(root,stage,jobs,anchors):
    w=stage/'wav';w.mkdir()
    decisions={}
    for a in read(root,"takes"):
        k=a["src"]
        require(k in jobs and k not in decisions and a["approved"]=="yes" and a['take'],f"unexpected, duplicate or unapproved take {k}")
        v=jobs[k]["voice"]
        require(a["voice"]==v and a['ref_sha256']==anchors[v]['sha256'],f"{k} wrong voice anchor")
        verifywav(root,a);decisions[k]=a
    require(set(jobs)==set(decisions),f"missing takes {sorted(set(jobs)-set(decisions))}")
    for v,a in anchors.items():
        decisions[a['cue']]=dict(src=a['cue'],voice=v,wav='refs/'+v+'.wav',sha256=a['sha256'],take='anchor',ref_sha256=a['sha256'],approved='yes')
    for k,a in decisions.items():
        src=(stage if k not in jobs else root)/a['wav']
        dest=w/(k+'.wav');shutil.copyfile(src,dest)
        require(digest(dest)==a['sha256'],f"copy mismatch {k}")
    save(stage/"accepted.json",decisions)
def build(root,mode,version,locked=None):
    require(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]*',version),"invalid version")
    dest=root/'builds'/portable_name(version)
    require(not dest.exists(),f"already exists {dest}")
    cast,plan,alljobs,shots=makeplan(root)
    with tempfile.TemporaryDirectory(dir=dest.parent) as d:
        stage=Path(d)/'build';stage.mkdir()
        save(stage/'plan.json',plan);save(stage/'cast.json',cast);save(stage/'shots.json',shots)
        save(stage/'all-jobs.json',alljobs)
        anchors={} if mode=='plan' else lock(root,stage,cast,alljobs)
        skip={a['cue'] for a in anchors.values()}
        jobs={k:j for k,j in alljobs.items() if k not in skip}
        if mode!='plan': save(stage/'jobs.json',jobs)
        if mode=='conform':
            if locked:
                require(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]*',locked),'invalid lock version')
                prev=root/'builds'/locked
                info=json.loads((prev/'manifest.json').read_text(encoding="utf-8"))
                require(info['mode']=='lock','not a locked cast')
                for item in ('plan.json','anchors.json','all-jobs.json','refs/task.json','cast.json'):
                    require(digest(stage/item)==info['sha256'][item]==digest(prev/item),f'changed after casting: {item}')
            conform(root,stage,jobs,anchors)
        files=['cast','cues']+(['auditions'] if anchors else [])+(['takes'] if mode=='conform' else [])
        for key in files: shutil.copyfile(root/(key+'.csv'),stage/(key+'.csv'))
        spoken=sum('src'in q for q in plan)
        report=dict(mode=mode,chapters=len(set(q['chapter'] for q in plan)),actors=len(cast),events=len(plan),speech=spoken,nonverbal=len(plan)-spoken,subtitles=sum(len(q['text'].split('|')) for q in plan if 'src'in q),distinct=len(alljobs),replays=spoken-len(alljobs),anchors=len(skip),unfilled=0 if mode=='conform' else len(jobs),sha256={p.relative_to(stage).as_posix():digest(p) for p in sorted(stage.rglob('*')) if p.is_file()})
        save(stage/'manifest.json',report)
        require(not dest.exists(),"version was used")
        stage.rename(dest)
        return {k:v for k,v in report.items() if k!='sha256'}
if __name__=="__main__":
    utf8_console()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['new','plan','lock','conform'])
    parser.add_argument('root',type=Path)
    parser.add_argument('version',nargs='?')
    parser.add_argument('--lock',help='compare conform with a locked version of the same project')
    a=parser.parse_args()
    if a.lock and a.mode!='conform': parser.error('--lock requires conform')
    try:
        if a.mode=='new': new(a.root.resolve())
        else:
            report=build(a.root.resolve(),a.mode,a.version or '',a.lock)
            print(a.root.resolve()/'builds'/a.version,report)
    except (ValueError,OSError,csv.Error,wave.Error,EOFError) as e:sys.exit("STOP "+str(e))
