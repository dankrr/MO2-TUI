"""Official Nexus API, with private local credentials."""
import re, json, urllib.request, urllib.parse, urllib.error, os, tempfile, zipfile
from pathlib import Path
from . import settings

def key_path(): return settings.CONFIG/'nexus.key'
def key():
    p=key_path()
    if not p.is_file():
        raise ValueError('Set your Nexus API key in Settings first.')
    return p.read_text().strip()
def api(path, credential=None):
    req=urllib.request.Request('https://api.nexusmods.com/v1'+path,headers={'apikey':credential if credential is not None else key(),'Accept':'application/json','User-Agent':'MO2-TUI/0.2'})
    try:
        with urllib.request.urlopen(req,timeout=45) as r: return json.load(r)
    except urllib.error.HTTPError as e: raise ValueError(f'Nexus API returned HTTP {e.code}') from None
    except (OSError,ValueError): raise ValueError('Nexus API request failed.') from None

def validate(credential=None): return api('/users/validate.json',credential)
def set_key(value):
    if not value or any(c.isspace() for c in value): raise ValueError('Invalid key')
    user=validate(value); settings.write_private(key_path(),value.encode()); return user

def files(domain, mod): return api(f'/games/{domain}/mods/{int(mod)}/files.json')['files']

def parse_batch(value,domain):
    """Return ordered, deduplicated (mod ID, optional file ID) requests."""
    if domain not in ('newvegas','fallout3','oblivion'): raise ValueError('Unsupported Nexus game')
    result=[]
    for token in re.split(r'[\s,;]+',value.strip()):
        if not token: continue
        fid=None
        if re.fullmatch(r'[0-9]+',token):
            mod=int(token)
        else:
            u=urllib.parse.urlsplit(token)
            match=re.fullmatch(r'/([^/]+)/mods/([0-9]+)/?',u.path)
            if u.scheme!='https' or u.netloc.casefold() not in ('nexusmods.com','www.nexusmods.com') or not match:
                raise ValueError('Use positive mod IDs or full HTTPS Nexus mod URLs.')
            if match[1].casefold()!=domain:
                raise ValueError(f'Nexus URL belongs to {match[1]}, not {domain}.')
            mod=int(match[2])
            ids=urllib.parse.parse_qs(u.query,keep_blank_values=True).get('file_id',[])
            if ids:
                if len(ids)!=1 or not re.fullmatch(r'[0-9]+',ids[0]) or int(ids[0])<=0:
                    raise ValueError('Invalid Nexus file_id.')
                fid=int(ids[0])
        if mod<=0: raise ValueError('Mod ID must be positive.')
        entry=(mod,fid)
        if entry not in result: result.append(entry)
    return result

def selectable_files(records):
    rank={'MAIN':0,'OPTIONAL':1,'UPDATE':2,'MISCELLANEOUS':3,'OLD_VERSION':4}
    return sorted((f for f in records if f.get('category_name') in rank),
                  key=lambda f:(rank[f['category_name']],-int(f['file_id'])))

def default_files(records):
    """Only preselect when there is exactly one main file; never guess variants."""
    mains=[int(f['file_id']) for f in records if f.get('category_name')=='MAIN']
    return set(mains) if len(mains)==1 else set()

def download(root,domain,mod,selected):
    fid=int(selected['file_id']); filename=selected['file_name']
    if filename in ('','.','..') or Path(filename).name!=filename or '\\' in filename or any(ord(c)<32 for c in filename): raise ValueError('Invalid archive filename')
    if Path(filename).suffix.lower() not in {'.zip','.7z','.rar'}: raise ValueError('Unsupported archive type')
    dest=root/'downloads'; dest.mkdir(exist_ok=True); target=dest/filename
    if target.exists(): return f'Already downloaded: {target.name}'
    endpoint=f'/games/{domain}/mods/{int(mod)}'; info=api(endpoint+'.json'); links=api(endpoint+f'/files/{fid}/download_link.json')
    if not links: raise ValueError('No download link returned; Premium may be required.')
    url=links[0]['URI'].replace(' ','%20'); u=urllib.parse.urlsplit(url)
    if u.scheme!='https' or not u.hostname: raise ValueError('Unexpected download URL')
    with tempfile.NamedTemporaryFile(dir=dest,prefix='.download-',delete=False) as f:
        tmp=Path(f.name)
        try:
            with urllib.request.urlopen(url,timeout=120) as r:
                total=int(r.headers.get('Content-Length',0)); done=0
                while chunk:=r.read(1024*1024):
                    f.write(chunk); done+=len(chunk)
                if not done or (total and done!=total): raise ValueError('Incomplete download')
            f.flush(); os.fsync(f.fileno())
            if target.suffix.lower()=='.zip' and not zipfile.is_zipfile(tmp): raise ValueError('Invalid ZIP download')
            # Do not overwrite an existing archive.
            os.link(tmp,target)
        except urllib.error.HTTPError as e: raise ValueError(f'Download HTTP {e.code}') from None
        finally: tmp.unlink(missing_ok=True)
    clean=lambda v: str(v).replace('\n',' ').replace('\r',' ')
    meta={'gameName':domain,'modID':mod,'fileID':fid,'name':selected.get('name',''),'modName':info.get('name',''),'version':selected.get('version',''),'repository':'Nexus','installed':'false'}
    settings.write_private(Path(str(target)+'.meta'),('[General]\n'+''.join(f'{k}={clean(v)}\n' for k,v in meta.items())).encode())
    return f'Downloaded {target.name}'
