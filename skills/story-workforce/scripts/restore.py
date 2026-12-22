"""Verify or restore compacted intermediate files without altering existing files."""
import argparse, base64, gzip, hashlib, json, os, shutil, sys, tempfile
from pathlib import Path as P
from portable import restore_missing, relative_name, utf8_console

def require(ok, reason):
    if not ok: raise ValueError(reason)

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(2**20),b''):h.update(b)
    return h.hexdigest()

def inside(project, name):
    p = project / relative_name(name)
    require(not P(name).is_absolute() and '..' not in P(name).parts and
            project in p.resolve().parents and not p.is_symlink(), 'unsafe path '+name)
    return p

def unpack(project, patch, state, write=False):
    with gzip.open(patch,'rt',encoding='utf-8') as stream:
        rec=json.load(stream)
    require(rec['format']==1,'unsupported recipe')
    dest=inside(project,rec['file'])
    base=inside(project,rec['base'])
    require(dest!=base and base.is_file(),'missing base '+str(base))
    st=base.stat()
    key=(base,st.st_size,st.st_ino,st.st_mtime_ns)
    if key not in state:state[key]=digest(base)
    require(state[key]==rec['base_sha256'],'base changed '+str(base))
    if write and dest.exists():
        require(digest(dest)==rec['sha256'],'changed file, will not replace '+str(dest))
        return 'present'
    if write:
        require(dest.parent.is_dir() and shutil.disk_usage(dest.parent).free>rec['bytes'],'check free space and parent')
    h=hashlib.sha256()
    size=0
    with tempfile.TemporaryDirectory(dir=dest.parent if write else None) as tmp:
        stage=P(tmp)/'output'
        with base.open('rb') as src, (stage.open('xb') if write else open(os.devnull,'wb')) as out:
            for op in rec['blocks']:
                if isinstance(op,str):
                    data=base64.b64decode(op,validate=True)
                    h.update(data);size+=len(data);out.write(data)
                else:
                    offset,left=op
                    require(0<=offset and 0<left<=st.st_size-offset,'invalid offset')
                    src.seek(offset)
                    while left:
                        part=src.read(min(left,2**20))
                        require(len(part)>0,'short read')
                        h.update(part);out.write(part);size+=len(part);left-=len(part)
        require(h.hexdigest()==rec['sha256'] and size==rec['bytes'],'reconstruction failed')
        if write:
            require(digest(stage)==rec['sha256'],'bad staged copy')
            os.chmod(stage,rec['mode']&0o777)
            os.utime(stage,ns=(rec['mtime_ns'],rec['mtime_ns']))
            restore_missing(stage,dest)
    return 'restored' if write else 'verified'

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('project',type=P)
    ap.add_argument('--prefix',default='')
    ap.add_argument('--write',action='store_true',help='recreate missing files in place')
    ap.add_argument('--list',action='store_true')
    args=ap.parse_args()
    p=args.project.resolve()
    report=json.loads((p/'notes/storage.json').read_text(encoding='utf-8'))
    state={}
    items=[x for x in report['compacted'] if x['file'].startswith(args.prefix)]
    require(items,'no matches')
    for x in items:
        recipe=inside(p,x['recipe'])
        require(digest(recipe)==x['recipe_sha256'],'recipe changed')
        if args.list:print(x['bytes'],x['file'],x['base'])
        else:print(unpack(p,recipe,state,args.write),x['file'],flush=True)

if __name__=='__main__':
    utf8_console()
    try:main()
    except (ValueError,TypeError,EOFError,KeyError,OSError) as err:sys.exit('STOP '+str(err))
