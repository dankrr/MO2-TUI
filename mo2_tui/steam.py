"""Append a standard non-Steam shortcut, retaining existing bytes."""
import os, struct, zlib, shutil, time, tempfile, re
from pathlib import Path


def launcher_candidates(root,profile,home=None):
    """Suggest existing executable scripts, never execute or modify them."""
    root=Path(root).resolve(); profile=Path(profile)
    home=Path.home() if home is None else Path(home)
    # Search only shallow launcher locations, never installed mods or downloads.
    locations=[(root,True),(root/'bin',True),(root/'scripts',True),
               (root.parent,False),(root.parent/'bin',False),(root.parent/'scripts',False),
               (home/'.local/bin',False),(home/'bin',False)]
    def normalized(name): return re.sub(r'[^a-z0-9]+','-',name.casefold()).strip('-')
    names={normalized(root.name),normalized(profile.name)}-{'','default','mo2','instance','profiles'}
    found={}
    for directory,local in locations:
        try: children=sorted(directory.iterdir(),key=lambda p:p.name.casefold())
        except OSError: continue
        for path in children:
            try:
                if not path.is_file() or not os.access(path,os.X_OK) or path.suffix.casefold()=='.exe': continue
                stem=normalized(path.stem)
                if re.search(r'(^|-)(uninstall|install|update|setup|remove|download|backup|restore)(-|$)',stem): continue
                with path.open('rb') as f: prefix=f.read(65536)
                if not prefix.startswith(b'#!'): continue
                named=any(re.search(r'(?:^|-)'+re.escape(n)+r'(?:-|$)',stem) for n in names if len(n)>=3)
                references=str(root).encode() in prefix
                launchish=bool(re.search(r'(?:^|-)(launch|launcher|start|play|run|mo2|modorganizer2|modorganizer)(?:-|$)',stem))
                if not (references or (named and launchish) or (local and launchish)): continue
                score=0 if references else 1 if named and launchish else 2
                real=path.resolve()
                if real not in found or score<found[real]: found[real]=score
            except (OSError,RuntimeError): continue
    return sorted(found,key=lambda p:(found[p],str(p).casefold(),str(p)))

def suggested_name(root,profile,game_name=''):
    """Prefer a meaningful profile name, falling back to the instance name."""
    root=Path(root); profile=Path(profile)
    name=profile.name if profile.name.casefold() not in ('default','') else root.name
    if name.casefold() in ('default','mo2','instance','') and game_name: return game_name
    return name

def steam_closed():
    for p in Path('/proc').glob('[0-9]*/comm'):
        try:
            if p.stat().st_uid==os.getuid() and p.read_text().strip() in ('steam','steamwebhelper'): raise ValueError('Exit Steam completely before editing shortcuts.')
        except (FileNotFoundError, PermissionError, ProcessLookupError): pass

def parse(data):
    def cstr(i):
        j=data.index(b'\0',i); return data[i:j].decode('utf-8','surrogateescape'),j+1
    def obj(i,depth=0):
        if depth>32: raise ValueError('VDF nesting limit')
        out={}
        while i<len(data):
            t=data[i]; i+=1
            if t==8: return out,i
            k,i=cstr(i)
            if k in out: raise ValueError('Duplicate VDF field')
            if t==0: v,i=obj(i,depth+1)
            elif t==1: v,i=cstr(i)
            elif t in (2,3,4,6): v=struct.unpack_from('<I',data,i)[0]; i+=4
            elif t in (7,10): v=struct.unpack_from('<Q',data,i)[0]; i+=8
            else: raise ValueError(f'Unsupported VDF field {t}')
            out[k]=v
        raise ValueError('Unterminated VDF')
    head=b'\0shortcuts\0'
    if not data.startswith(head): raise ValueError('Unexpected shortcuts.vdf header')
    entries,end=obj(len(head))
    if data[end:]!=b'\x08': raise ValueError('Unexpected shortcuts.vdf ending')
    return entries,end-1

def create(path,name,launcher,args=''):
    steam_closed(); path=Path(path); launcher=Path(launcher).expanduser().resolve()
    if not launcher.is_file() or not os.access(launcher,os.X_OK) or launcher.suffix.casefold()=='.exe': raise ValueError('Choose an existing executable Linux launcher, not a Windows EXE.')
    if not name.strip() or any(ord(c)<32 for c in name+args+str(launcher)) or '"' in str(launcher): raise ValueError('Invalid shortcut fields')
    if not path.parent.is_dir(): raise ValueError('Invalid Steam account config directory')
    data=path.read_bytes() if path.exists() else b'\0shortcuts\0\x08\x08'
    entries,end=parse(data); exe='"'+str(launcher)+'"'; appid=zlib.crc32((exe+name).encode())|0x80000000
    for entry in entries.values():
        if not isinstance(entry,dict): raise ValueError('Unexpected shortcut entry')
        fields={k.lower():v for k,v in entry.items()}
        if str(fields.get('appname','')).casefold()==name.casefold() or fields.get('appid')==appid: raise ValueError('Shortcut name or ID already exists')
    idx=max((int(x) for x in entries if x.isdigit()),default=-1)+1
    s=lambda k,v:b'\x01'+k.encode()+b'\0'+v.encode()+b'\0'
    n=lambda k,v:b'\x02'+k.encode()+b'\0'+struct.pack('<I',v)
    row=b'\0'+str(idx).encode()+b'\0'+n('appid',appid)
    for k,v in {'AppName':name,'Exe':exe,'StartDir':'"'+str(launcher.parent)+'"','icon':'','ShortcutPath':'','LaunchOptions':args,'DevkitGameID':'','FlatpakAppID':''}.items(): row+=s(k,v)
    for k,v in {'IsHidden':0,'AllowDesktopConfig':1,'AllowOverlay':1,'OpenVR':0,'Devkit':0,'DevkitOverrideAppID':0,'LastPlayTime':0}.items(): row+=n(k,v)
    row+=b'\0tags\0\x08\x08'; updated=data[:end]+row+data[end:]; parsed,_=parse(updated)
    if any(parsed[k]!=v for k,v in entries.items()): raise ValueError('Shortcut preservation check failed')
    backup=path.with_name(path.name+f'.mo2-tui-{time.time_ns()}.bak'); backup.write_bytes(data)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        try:
            f.write(updated); f.flush(); os.fsync(f.fileno()); steam_closed()
            if path.exists() and path.read_bytes()!=data: raise ValueError('Steam configuration changed; retry')
            os.replace(tmp,path)
        finally: tmp.unlink(missing_ok=True)
    return appid,backup
