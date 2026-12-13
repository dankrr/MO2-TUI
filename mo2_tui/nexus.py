"""Official Nexus API, with private local credentials."""
import json, urllib.request, urllib.parse, urllib.error, os, tempfile, zipfile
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
