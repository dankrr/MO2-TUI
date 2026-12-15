"""Append a standard non-Steam shortcut, retaining existing bytes."""
import os, struct, zlib, shutil, time, tempfile, hashlib, subprocess, stat
from urllib.parse import quote
from . import settings
from pathlib import Path


def instance_executable(root):
    """Locate the portable MO2 executable in the selected instance."""
    root=Path(root).resolve()
    exact=root/'ModOrganizer.exe'
    if exact.is_file(): return exact
    try:
        for path in sorted(root.iterdir()):
            if path.name.casefold()=='modorganizer.exe' and path.is_file(): return path
    except OSError: pass
    return None

def suggested_name(root):
    return Path(root).name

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

def validate_launcher(name,launcher,args=''):
    launcher=Path(launcher).expanduser().resolve()
    if not launcher.is_file(): raise ValueError('Choose an existing launcher file.')
    if launcher.suffix.casefold()=='.exe':
        if launcher.name.casefold()!='modorganizer.exe': raise ValueError('Select ModOrganizer.exe or an executable Linux launcher.')
        with launcher.open('rb') as f:
            if f.read(2)!=b'MZ': raise ValueError('ModOrganizer.exe is not a valid Windows executable.')
    elif not os.access(launcher,os.X_OK):
        raise ValueError('Linux launcher must be executable.')
    if not name.strip() or any(ord(c)<32 for c in name+args+str(launcher)) or '"' in str(launcher): raise ValueError('Invalid shortcut fields')
    return launcher

def steam_running():
    try: steam_closed()
    except ValueError: return True
    return False

def desktop_import(name,launcher):
    """Give Steam's native import handler a title and working directory."""
    launcher=validate_launcher(name,launcher)
    def value(s): return s.replace('\\','\\\\')
    executable=str(launcher)
    if any(ch in executable for ch in ('$',chr(96),'\\','%')):
        raise ValueError('Special characters in this path are not supported by live import. Use the closed-Steam shortcut option.')
    body='[Desktop Entry]\nType=Application\nName='+value(name)+'\nExec="'+executable+'"\nPath='+value(str(launcher.parent))+'\nTerminal=false\n'
    data=Path(os.environ.get('XDG_DATA_HOME',Path.home()/'.local/share'))
    key=hashlib.sha256((str(launcher)+'\0'+name).encode()).hexdigest()[:24]
    dest=data/'applications'/'mo2-tui'/('mo2-'+key+'.desktop')
    if dest.exists() and dest.read_text()!=body:
        raise ValueError('An existing import descriptor differs; refusing to overwrite it.')
    if not dest.exists(): settings.write_private(dest,body.encode())
    return dest

def prepare_import_marker(marker=Path('/tmp/addnonsteamgamefile')):
    # Steam's local URL handler expects this marker. Never follow or truncate a symlink.
    flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW
    try:
        fd=os.open(marker,flags,0o600)
    except FileExistsError:
        info=marker.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_size!=0:
            raise ValueError('Steam import marker is not a safe empty file.')
    else:
        os.close(fd)

def create_live(name,launcher,args='',roots=None):
    """Ask the running native Steam client to import a non-Steam shortcut."""
    launcher=validate_launcher(name,launcher,args)
    if args: raise ValueError('Live import supports no custom arguments yet. Set them in Steam afterward.')
    if os.geteuid()==0: raise ValueError('Run as your normal Steam user, not root.')
    if not steam_running(): raise ValueError('Steam is not running. Open the shortcut menu again for offline creation.')
    command=shutil.which('steam')
    if not command: raise ValueError('Native Steam command not found. Live import is not supported for Flatpak-only Steam yet.')
    # Saved shortcuts may not contain unsaved live entries.
    for root in settings.steam_roots() if roots is None else roots:
        for path in (root/'userdata').glob('*/config/shortcuts.vdf'):
            entries,_=parse(path.read_bytes())
            for entry in entries.values():
                fields={k.lower():v for k,v in entry.items()}
                if str(fields.get('appname','')).casefold()==name.casefold() or str(fields.get('exe','')).strip('"')==str(launcher):
                    raise ValueError('A saved Steam shortcut already has this name or target.')
    descriptor=desktop_import(name,launcher)
    prepare_import_marker()
    # No shell, debugging socket, or direct VDF modification.
    try:
        subprocess.run([command,'steam://addnonsteamgame/'+quote(str(descriptor),safe='')],
                       check=True,timeout=15,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    except (subprocess.TimeoutExpired,subprocess.CalledProcessError) as e:
        raise ValueError('Steam did not acknowledge the command. Check your library before retrying.') from e
    return descriptor

def create(path,name,launcher,args=''):
    steam_closed(); path=Path(path); launcher=validate_launcher(name,launcher,args)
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
