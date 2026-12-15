"""Local instance registry; no machine-specific defaults."""
import json, os, tempfile, re
from pathlib import Path

HOME = Path.home()
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', HOME/'.config'))/'mo2-tui'
GAMES = {'newvegas': ('Fallout: New Vegas', 22380, 'FalloutNV.esm'), 'fallout3': ('Fallout 3', 22300, 'Fallout3.esm'), 'ttw': ('Tale of Two Wastelands', 22380, 'FalloutNV.esm'), 'oblivion': ('The Elder Scrolls IV: Oblivion (Classic)', 22330, 'Oblivion.esm')}

def write_private(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp=Path(f.name)
        try:
            f.write(data); f.flush(); os.fsync(f.fileno()); os.chmod(temp,0o600); os.replace(temp,path)
        finally: temp.unlink(missing_ok=True)

def load():
    p=CONFIG/'instances.json'
    return json.loads(p.read_text()) if p.exists() else {}

def register(root, game, data):
    root=Path(root).expanduser().resolve(); data=Path(data).expanduser().resolve()
    if game not in GAMES: raise ValueError('Unsupported game')
    if not all((root/n).is_dir() for n in ('mods','profiles')): raise ValueError('Select an existing MO2 data directory containing mods and profiles.')
    if not any(p.is_dir() and all((p/n).is_file() for n in ('modlist.txt','plugins.txt','loadorder.txt')) for p in (root/'profiles').iterdir()): raise ValueError('No usable MO2 profile found.')
    if not (data/GAMES[game][2]).is_file(): raise ValueError('Game Data directory does not contain expected base master.')
    records=load(); previous=records.get(str(root),{})
    records[str(root)]={'game':game,'data':str(data)}
    if previous.get('game')==game and isinstance(previous.get('last_profile'),str):
        records[str(root)]['last_profile']=previous['last_profile']
    write_private(CONFIG/'instances.json',json.dumps(records,indent=2).encode()); return root

def remember_profile(root, profile):
    """Remember a profile name in the local registry only, not in MO2 itself."""
    root=Path(root).expanduser().resolve()
    profile=Path(profile)
    if profile.parent.resolve()!=(root/'profiles').resolve() or not all((profile/n).is_file() for n in ('modlist.txt','plugins.txt','loadorder.txt')):
        return
    records=load()
    record=records.get(str(root))
    if record is None or record.get('last_profile')==profile.name: return
    record['last_profile']=profile.name
    write_private(CONFIG/'instances.json',json.dumps(records,indent=2).encode())

def preferred_profiles(available, last_profile=None):
    """Return last-used valid profile first, leaving the other entries in order."""
    return sorted(available,key=lambda p:p.name!=last_profile)

def unregister(root):
    records=load(); records.pop(str(root),None); write_private(CONFIG/'instances.json',json.dumps(records,indent=2).encode())

def directory_children(path,show_hidden=False):
    """List accessible directory entries, without recursively scanning their contents."""
    result=[]
    for child in Path(path).iterdir():
        if not show_hidden and child.name.startswith('.'): continue
        try:
            if child.is_dir(): result.append(child)
        except OSError: continue
    return sorted(result,key=lambda p:(p.name.casefold(),p.name))

def is_mo2_directory(path):
    """Identify supported portable-style MO2 instances without writing to them."""
    root=Path(path)
    try:
        return (root/'mods').is_dir() and (root/'profiles').is_dir() and any(
            p.is_dir() and all((p/n).is_file() for n in ('modlist.txt','plugins.txt','loadorder.txt'))
            for p in (root/'profiles').iterdir())
    except OSError:
        return False

def discover(base):
    base=Path(base).expanduser(); candidates=[base]
    if base.is_dir(): candidates.extend(base.iterdir())
    return sorted(p for p in candidates if is_mo2_directory(p))

def steam_roots():
    xdg=Path(os.environ.get('XDG_DATA_HOME', HOME/'.local/share'))
    candidates=[HOME/'.local/share/Steam', xdg/'Steam', HOME/'.steam/steam',
                HOME/'.steam/root', HOME/'.var/app/com.valvesoftware.Steam/.local/share/Steam']
    roots=[]
    for p in candidates:
        try:
            if (p/'steamapps').is_dir() or (p/'userdata').is_dir():
                root=p.resolve()
                if root not in roots: roots.append(root)
        except (OSError,RuntimeError):
            continue
    return roots

def read_text_vdf(path):
    """Parse the text KeyValues subset used by Steam's library/app manifests."""
    source=Path(path).read_text(encoding='utf-8-sig')
    token=re.compile(r'\s+|//[^\n]*|"(?:\\.|[^"\\])*"|[{}]|[^\s{}"]+')
    tokens=[]; offset=0
    while offset<len(source):
        m=token.match(source,offset)
        if not m: raise ValueError('Invalid Steam KeyValues syntax')
        value=m.group(); offset=m.end()
        if not value.isspace() and not value.startswith('//'): tokens.append(value)
    def decode(value):
        if value.startswith('"'):
            return re.sub(r'\\(["\\])',r'\1',value[1:-1])
        return value
    def obj(i,nested=False,depth=0):
        if depth>32: raise ValueError('Steam KeyValues nesting limit')
        out={}
        while i<len(tokens):
            k=tokens[i]; i+=1
            if k=='}':
                if nested: return out,i
                raise ValueError('Unexpected closing brace')
            if k=='{' or i>=len(tokens): raise ValueError('Missing KeyValues field')
            v=tokens[i]; i+=1
            if v=='{': v,i=obj(i,True,depth+1)
            elif v=='}': raise ValueError('Missing KeyValues value')
            else: v=decode(v)
            out[decode(k).casefold()]=v
        if nested: raise ValueError('Unclosed KeyValues object')
        return out,i
    return obj(0)[0]

def steam_libraries(roots=None):
    """Return unique Steam library roots, including modern and legacy VDF entries."""
    libraries=[]
    def add(p):
        try:
            p=Path(p)
            if not p.is_absolute() or not (p/'steamapps').is_dir(): return
            p=p.resolve()
            if p not in libraries: libraries.append(p)
        except (OSError,RuntimeError,ValueError):
            pass
    for root in steam_roots() if roots is None else roots:
        root=Path(root)
        add(root)
        try:
            folders=read_text_vdf(root/'steamapps/libraryfolders.vdf').get('libraryfolders',{})
            if not isinstance(folders,dict): continue
            for key,value in folders.items():
                if not key.isdigit(): continue
                if isinstance(value,dict): value=value.get('path')
                if isinstance(value,str): add(value)
        except (OSError,ValueError):
            continue
    return libraries

def steam_game_data(game,roots=None):
    """Find installed game Data directories without writing any Steam files."""
    if game not in GAMES: raise ValueError('Unsupported game')
    ids=(22300,22370) if game=='fallout3' else (GAMES[game][1],)
    master=GAMES[game][2]
    results=[]
    for library in steam_libraries(roots):
        for appid in ids:
            try:
                state=read_text_vdf(library/'steamapps'/f'appmanifest_{appid}.acf').get('appstate',{})
                if not isinstance(state,dict) or state.get('appid')!=str(appid): continue
                name=state.get('installdir')
                if not isinstance(name,str) or name in ('','.','..') or '/' in name or '\\' in name: continue
                data=(library/'steamapps/common'/name/'Data').resolve()
                if (data/master).is_file() and data not in results: results.append(data)
            except (OSError,ValueError,RuntimeError):
                continue
    return results

def load_ui_state():
    """Optional UI preferences must never prevent managing an instance."""
    try:
        value=json.loads((CONFIG/'ui-state.json').read_text())
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):
        return {}

def save_ui_state(key,value):
    """Store presentation state separately from MO2 profiles and API credentials."""
    try:
        data=load_ui_state()
        data[key]=value
        write_private(CONFIG/'ui-state.json',json.dumps(data,indent=2).encode())
    except (OSError,ValueError,TypeError):
        pass
