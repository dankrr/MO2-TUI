"""Append a standard non-Steam shortcut, retaining existing bytes."""
import os, struct, zlib, time, tempfile, json, urllib.request
from urllib.parse import urlsplit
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

def steam_debug_pages():
    """Read the already-enabled local Steam debugger; never enable or expose it."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs): return None
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    try:
        with opener.open('http://127.0.0.1:8080/json/list',timeout=3) as response:
            pages=json.loads(response.read(1024*1024))
    except (OSError,ValueError) as e:
        raise ValueError('Steam local debugging interface is unavailable. Close Steam for offline creation instead.') from e
    titles={'SharedJSContext':0,'Steam Big Picture Mode':1,'Steam':2}
    result=[]
    for page in pages:
        if page.get('type')!='page' or page.get('title') not in titles: continue
        url=page.get('webSocketDebuggerUrl','')
        parsed=urlsplit(url)
        if parsed.scheme=='ws' and parsed.netloc=='127.0.0.1:8080' and parsed.path.startswith('/devtools/page/') and not parsed.query and not parsed.fragment:
            result.append((titles[page['title']],url))
    return [url for _,url in sorted(result)]

def evaluate(ws,expression,request_id=1):
    ws.send(json.dumps({'id':request_id,'method':'Runtime.evaluate','params':{
        'expression':expression,'awaitPromise':True,'returnByValue':True}}))
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        ws.settimeout(max(0.1,deadline-time.monotonic()))
        message=json.loads(ws.recv())
        if message.get('id')!=request_id: continue
        result=message.get('result',{})
        if 'error' in message or 'exceptionDetails' in result:
            raise ValueError('Steam client rejected the shortcut API request.')
        return result.get('result',{}).get('value')
    raise ValueError('Steam client did not respond.')

def create_live(name,launcher,args='',roots=None):
    """Create a normal non-Steam shortcut through the running Steam UI."""
    launcher=validate_launcher(name,launcher,args)
    if os.geteuid()==0: raise ValueError('Run as your normal Steam user, not root.')
    if not steam_running(): raise ValueError('Steam is not running. Open the menu again for offline creation.')
    try: import websocket
    except ImportError as e:
        raise ValueError('Live creation needs websocket-client (Arch: python-websocket-client).') from e
    # Check persisted entries without editing them. Unsaved live duplicates may not be visible here.
    for root in settings.steam_roots() if roots is None else roots:
        for path in (root/'userdata').glob('*/config/shortcuts.vdf'):
            entries,_=parse(path.read_bytes())
            for entry in entries.values():
                fields={k.lower():v for k,v in entry.items()}
                if str(fields.get('appname','')).casefold()==name.casefold() or str(fields.get('exe','')).strip('"')==str(launcher):
                    raise ValueError('A saved shortcut already has this name or target. Rename or remove the existing entry in Steam before trying again.')
    # Probe only known Steam UI pages. Never retry a mutation in another page.
    ws=None
    probe="""(()=>{const a=window.SteamClient?.Apps; return !!a &&
        ['AddShortcut','SetShortcutName','SetShortcutExe','SetShortcutStartDir','SetShortcutLaunchOptions'].every(k=>typeof a[k]==='function')
        && typeof window.appStore?.GetAppOverviewByAppID==='function';})()"""
    for url in steam_debug_pages():
        candidate=None
        try:
            candidate=websocket.create_connection(url,timeout=3,suppress_origin=True,http_no_proxy=['127.0.0.1'])
            if evaluate(candidate,probe) is True:
                ws=candidate
                break
        except Exception: pass
        if candidate is not None: candidate.close()
    if ws is None:
        raise ValueError('No Steam UI page exposes the required shortcut API. Use offline creation instead.')
    payload=json.dumps({'name':name,'exe':str(launcher),'directory':str(launcher.parent),'args':args},ensure_ascii=True)
    # Steam may ignore some AddShortcut fields. Wait for its overview, then
    # apply each property explicitly, and check the resulting display name.
    expression="""(async (p)=>{
        const a=window.SteamClient.Apps;
        const overview=id=>window.appStore.GetAppOverviewByAppID(id);
        const sleep=()=>new Promise(resolve=>setTimeout(resolve,250));
        const id=await a.AddShortcut(p.name,p.exe,"","");
        if (!Number.isInteger(id)||id<=0) return {error:"Steam did not return a shortcut ID"};
        try {
            for(let i=0;i<12&&!overview(id);i++) await sleep();
            if(!overview(id)) return {id,error:"Shortcut registration was not confirmed"};
            await a.SetShortcutName(id,p.name);
            await a.SetShortcutExe(id,p.exe);
            await a.SetShortcutStartDir(id,p.directory);
            await a.SetShortcutLaunchOptions(id,p.args);
            for(let i=0;i<12;i++){
                if(overview(id)?.display_name===p.name) return {id,name:p.name};
                await sleep();
            }
            return {id,error:"Shortcut name was not confirmed"};
        }catch(e){return {id,error:"Steam rejected shortcut settings"};}
    })("""+payload+")"
    try:
        result=evaluate(ws,expression,2)
    except Exception as e:
        raise ValueError('Live creation result uncertain. Check your Steam library before retrying.') from e
    finally: ws.close()
    if not isinstance(result,dict) or result.get('name')!=name or not isinstance(result.get('id'),int) or result['id']<=0:
        detail=result.get('error','Unconfirmed result') if isinstance(result,dict) else 'Unconfirmed result'
        appid=result.get('id') if isinstance(result,dict) else None
        raise ValueError(f'{detail} (ID: {appid}). Check your Steam library before retrying.')
    return result['id']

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
