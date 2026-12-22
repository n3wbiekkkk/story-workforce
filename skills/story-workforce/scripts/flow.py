"""Local story production handoffs for AI. No external services. Python 3.9+."""
import argparse, json, os, re, sys, shutil, tempfile, uuid
from importlib.util import find_spec
from pathlib import Path as P
from datetime import datetime, timezone
from studio import new as new_tables, digest, require, build
from portable import portable_name, relative_name, writer_lock, publish_receipt, utf8_console
HERE=P(__file__).resolve().parents[1]
def load(p): return json.loads(p.read_text(encoding="utf-8"))
TEAM=load(HERE/'assets/roles.json')
GOALS={'archive':'brief','ideas':'concept','script':'edit','plan':'plan','auditions':'audition','boards':'boards',
       'voices':'voice','audio':'qc','video':'qc','youtube':'release','review':'qc','pack':'release'}
def now():return datetime.now(timezone.utc).isoformat(timespec='seconds')
def dump(p,data):
    with p.open("x",encoding="utf-8")as f:
        json.dump(data,f,indent=2,ensure_ascii=False);f.write("\n")
def key(s):
    require(re.fullmatch(r'[\w][\w-]{0,63}',s,re.ASCII) and s.lower()==s,"use lowercase project/series ID, e.g. ep-014")
    return portable_name(s)
def workspace(explicit=None):
    selected = explicit or os.environ.get('STORY_WORKFORCE_ROOT')
    if selected:
        return P(selected).expanduser().resolve()
    cwd = P.cwd().resolve()
    for folder in (cwd, *cwd.parents):
        if (folder/'channel.md').is_file() and (folder/'stories').is_dir():
            return folder
        if (folder/'start.py').is_file() and (folder/'skills/story-workforce/SKILL.md').is_file():
            return folder/'Studio'
    return cwd/'Studio'
def doctor(d):
    return dict(studio=str(d), initialized=(d/'channel.md').is_file() and (d/'stories').is_dir(),
                python=sys.version.split()[0], platform=sys.platform,
                optional=dict(ffmpeg=bool(shutil.which('ffmpeg')), ffprobe=bool(shutil.which('ffprobe')),
                              numpy=find_spec('numpy') is not None),
                note='Core workflow and demo use only Python 3.9+. FFmpeg is for media QC. NumPy is for --pcm only.')
def init(d):
    require(d!=HERE and HERE not in d.parents,'choose a workspace outside the skill with --root')
    d.mkdir(parents=True,exist_ok=True)
    for n in ('stories','series'):
        q=d/n;require(not q.is_symlink(),"unsafe studio directory")
        q.mkdir(exist_ok=True)
    for name in ['channel.md','AGENTS.md']:
        f=d/name
        require(not f.is_symlink() and (not f.exists() or f.is_file()),'invalid workspace file '+name)
        if not f.exists():
            with f.open("xb")as w:w.write((HERE/'assets'/name).read_bytes())
def root(d,s):
    base=d/'stories'; p=base/key(s)
    require(not base.is_symlink() and not p.is_symlink() and p.is_dir() and (p/'project.json').is_file(),"unknown or unsafe project")
    return p
def graph(goal,voices,adopt):
    end=GOALS[goal]
    require(not (voices=='silent' and goal in ('voices','auditions','audio')),'incompatible silent goal')
    require(not (goal=='auditions' and voices!='choose'),'auditions needs choose')
    dep={k:list(v[1])for k,v in TEAM.items()}
    require(not(adopt and goal=='ideas'),'remove --supplied for ideas')
    if adopt:dep['script']=['brief']
    if voices in ('existing','preset'):dep['voice']=['plan']
    if voices=='silent':dep['mix']=['plan']
    if goal=='audio':dep['qc']=['mix']
    if goal in ('review','pack'):dep['qc']=['brief']
    dep['close']=[end]
    targets=set()
    def add(k):
        if k not in targets:
            targets.add(k)
            for j in dep[k]:add(j)
    add('close')
    return {k:v for k,v in dep.items() if k in targets}
def project(d,a,example=False):
    s=key(a.id); dest=d/'stories'/s
    require(not os.path.lexists(dest),'project already exists')
    require(a.idea.strip(),'need a brief')
    nodes=graph(a.goal,a.voice,a.supplied)
    cfg=dict(id=s,uid=uuid.uuid4().hex,created=now(),title=a.title or s,brief=a.idea,
             genre=a.genre,target=a.goal,voices=a.voice,provided_script=a.supplied,
             format=a.format,series=key(a.series) if a.series else None)
    init(d)
    with tempfile.TemporaryDirectory(dir=dest.parent)as tmp:
        p=P(tmp)/'project';new_tables(p)
        for sub in ['work','handoffs','release','input']:(p/sub).mkdir()
        for step in nodes:(p/'work'/step).mkdir()
        shutil.copyfile(d/'channel.md',p/'standards.md')
        if a.series:
            series=d/'series'/a.series
            require(not series.is_symlink(),'unsafe series')
            series.mkdir(exist_ok=True)
            src=series/'canon.md'
            if src.is_file() and not src.is_symlink():shutil.copyfile(src,p/'canon.md')
        dump(p/'project.json',cfg)
        dump(p/'story-index.json',{j:"" for j in ('premise','setting','engine','lead_goal','turn','ending','sound','visual')})
        (p/'brief.md').write_text("# "+cfg['title']+"\n\n"+cfg['brief']+"\n\n"+(p/'brief.md').read_text(encoding='utf-8'),encoding='utf-8')
        if example:
            sample=HERE/'assets/demo'
            for name in ('cast.csv','cues.csv'):
                shutil.copyfile(sample/name,p/name)
            shutil.copyfile(sample/'script.md',p/'input/script.md')
            build(p,'plan','demo01')
        require(not dest.exists(),'project already exists')
        p.rename(dest)
    return dest
def pathsafe(p,name):
    f=p/relative_name(name)
    require(not P(name).is_absolute() and '..' not in P(name).parts and p in f.resolve().parents and f.is_file() and f.stat().st_size>0,'need nonempty project file '+name)
    return f
def fingerprint(p,name):
    f=pathsafe(p,name);st=f.stat()
    return [st.st_size,st.st_mtime_ns]
def stamp(p,name):
    return [*fingerprint(p,name),digest(p/relative_name(name))]
def matches(p,name,saved,deep):
    size,mtime=fingerprint(p,name)
    if size!=saved[0]:return False
    if not deep and mtime==saved[1]:return True
    return digest(p/relative_name(name))==saved[2]
def history(p):
    require(not (p/'handoffs').is_symlink(),'unsafe handoffs')
    paths=sorted((p/'handoffs').glob('*.json'))
    last={}
    for i,f in enumerate(paths,1):
        require(f.name==f'{i:06d}.json','missing or misordered receipt')
        rec=load(f);require(rec['seq']==i,'invalid receipt')
        if 'files' in rec:
            rec['files']={relative_name(k):v for k,v in rec['files'].items()}
        last[rec['step']]=rec
    return len(paths),last
def context(p,c):
    return {x:digest(p/x) for x in ('standards.md','canon.md') if (p/x).is_file()} | {'uid':c['uid'],'brief':c['brief'],'genre':c['genre'],'format':c['format']}
def state(p,deep=False):
    c=load(p/'project.json');require(c['id']==p.name,'project ID mismatch')
    graph0=graph(c['target'],c['voices'],c['provided_script'])
    seq,last=history(p); flags={}; valid={}
    for step,inputs in graph0.items():
        rec=last.get(step)
        if not all(d in valid for d in inputs): flags[step]='dependency';continue
        if not rec:flags[step]='ready';continue
        require(rec['uid']==c['uid'],'foreign receipt')
        if rec['parents']!={d:valid[d]['seq'] for d in inputs} or (step=='brief' and context(p,c)!=rec['context']):
            flags[step]='stale';continue
        if rec['state']=='hold':flags[step]='hold';continue
        if rec['state']=='reopen':flags[step]='reopened';continue
        try:
            same=all(matches(p,k,v,deep) for k,v in rec['files'].items())
        except (OSError,ValueError):same=False
        if not same:flags[step]='changed';continue
        valid[step]=rec;flags[step]='recorded'
    return c,graph0,seq,last,flags,valid
def status(p,deep=False):
    c,steps,seq,last,flags,ok=state(p,deep)
    def order(k):
        role,_,action,deliver,check=TEAM[k]
        return dict(step=k,role=role,reason=flags[k],inputs={d:list(ok[d]['files']) for d in steps[k]},task=action,deliver=deliver,check=check,work='work/'+k,previous=last[k]['note']if k in last else None)
    choices=[order(k)for k in steps if flags[k]in ('ready','stale','changed','reopened')]
    holds={k:last[k]['note']for k in steps if flags[k]=='hold'}
    return dict(path=str(p),project=c,revision=seq,checks="sha256" if deep else "size+mtime",state=flags,
                ready=choices,waiting=holds,closed='close'in ok,
                latest={k:dict(seq=r['seq'],files=list(r['files']),result=r['note'])for k,r in ok.items()})
def event(p,a):
    c,steps,seq,last,flags,ok=state(p,True)
    k=a.step
    require(k in steps,'stage outside this goal')
    require(seq==a.rev,'stale revision, read status again')
    require(flags[k]!='dependency','missing upstream handoff')
    require(a.note.strip(),'explain result or hold')
    require(k not in ok or a.action=='reopen','already recorded, reopen explicitly')
    files={}
    if a.action=='done':
        require(a.files,'missing evidence')
        for name in a.files:
            name=relative_name(name)
            require(P(name).parts and P(name).parts[0]not in ('handoffs','project.json','standards.md','canon.md'),'bad evidence path')
            files[name]=stamp(p,name)
        if k=='brief':require('brief.md' in files,'include completed brief.md')
        if k in ('master','mix','picture','voice','audition'):
            types={'.mp4','.mov','.mkv','.webm','.m4v'}if k in ('master','picture')else {'.wav','.m4a','.flac','.mp3','.aac','.aif','.ogg','.opus','.mp4'}
            require(any(P(x).suffix.lower()in types for x in files),'include real media; if missing, hold instead')
        if k=='qc':require(any(P(x).suffix.lower()in ('.md','.txt','.json','.csv')for x in files),'QC requires a report')
    rec=dict(seq=seq+1,uid=c['uid'],step=k,state=a.action,time=now(),note=a.note,files=files,context=context(p,c)if k=='brief'else {},
             parents={d:ok[d]['seq']for d in steps[k]})
    f=p/'handoffs'/f"{seq+1:06d}.json"
    with tempfile.TemporaryDirectory(dir=f.parent) as t:
        tmp=P(t)/'receipt';dump(tmp,rec);publish_receipt(tmp,f)
def catalog(d):
    result=[]
    for f in sorted((d/'stories').glob('*/project.json')):
        p=root(d,f.parent.name)
        st=status(p); c=st['project']
        result.append(dict(id=c['id'],title=c['title'],series=c['series'],genre=c['genre'],target=c['target'],ready=[x['step']for x in st['ready']],holds=list(st['waiting']),closed=st['closed'],motifs=load(p/'story-index.json')))
    return result
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root',type=P,help='Workspace path. Defaults to STORY_WORKFORCE_ROOT, nearest workspace or ./Studio')
    commands=ap.add_subparsers(dest='action',required=True)
    for cmd in ('doctor','demo','init','list','new','status','done','hold','reopen','extend'):
        z=commands.add_parser(cmd)
        if cmd=='demo':z.add_argument('id',nargs='?',default='last-stop')
        elif cmd not in ('init','list','doctor'):z.add_argument('id')
        if cmd in ('new','extend'):z.add_argument('--goal',choices=list(GOALS),required=True)
        if cmd=='new':
            z.add_argument('--idea',required=True);z.add_argument('--title');z.add_argument('--genre',default='auto')
            z.add_argument('--format',default='auto');z.add_argument('--voice',choices=['choose','existing','preset','silent'],default='choose')
            z.add_argument('--series');z.add_argument('--supplied',action='store_true')
        if cmd=='status':z.add_argument('--deep',action='store_true')
        if cmd in ('done','hold','reopen','extend'):z.add_argument('--rev',required=True,type=int)
        if cmd in ('done','hold','reopen'):
            z.add_argument('step',choices=list(TEAM));z.add_argument('--note',required=True)
        if cmd=='done':z.add_argument('--files',nargs='+',required=True)
    a=ap.parse_args();d=workspace(a.root)
    if a.action=='doctor':return doctor(d)
    if a.action=='demo':
        a.goal='video';a.voice='choose';a.supplied=True;a.title='ป้ายสุดท้าย'
        a.idea='ทดลองแยกคิวคนขับรถกับเสียงวิทยุ ดูตัวอย่างใน input/script.md'
        a.genre='ลึกลับ';a.format='ละครสั้น';a.series=None
        p=project(d,a,example=True)
        m=load(p/'builds/demo01/manifest.json')
        return dict(path=str(p),title=a.title,events=m['events'],actors=m['actors'],
                    distinct=m['distinct'],replays=m['replays'],plan='builds/demo01/plan.json',
                    shots='builds/demo01/shots.json',voices='builds/demo01/all-jobs.json',
                    next='อ่าน input/script.md และ brief.md ก่อนทำต่อ ตัวอย่างยังไม่มีเสียงหรือวิดีโอ')
    if a.action=='init':init(d);return dict(studio=str(d))
    if a.action=='list':return catalog(d)
    p=project(d,a) if a.action=='new'else root(d,a.id)
    if a.action in ('extend','done','hold','reopen'):
        with writer_lock(p):
            return update(p,a)
    return status(p,getattr(a,'deep',False))
def update(p,a):
    require(not (p/'handoffs').is_symlink(),'unsafe handoffs')
    if a.action=='extend':
        c,old,seq,last,flags,ok=state(p,True)
        nxt=graph(a.goal,c['voices'],c['provided_script'])
        require(seq==a.rev and a.goal!=c['target'] and all(nxt.get(k)==ds for k,ds in old.items() if k!='close'),'extend only to a compatible later goal at current revision')
        previous=c['target']
        c['target']=a.goal
        with tempfile.TemporaryDirectory(dir=p)as t:
            tmp=P(t)/'cfg';dump(tmp,c)
            for k in nxt:(p/'work'/k).mkdir(exist_ok=True)
            receipt=P(t)/'transition'
            dump(receipt,dict(seq=seq+1,uid=c['uid'],step='target',state='extend',time=now(),note=previous+' -> '+a.goal))
            publish_receipt(receipt,p/'handoffs'/f"{seq+1:06d}.json")
            tmp.replace(p/'project.json')
    if a.action in ('done','hold','reopen'):event(p,a)
    return status(p,getattr(a,'deep',False))
def cli():
    utf8_console()
    try:print(json.dumps(main(),ensure_ascii=False,indent=2))
    except (ValueError,KeyError,OSError,TypeError)as e:sys.exit('STOP '+str(e))
if __name__=='__main__':cli()
