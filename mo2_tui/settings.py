"""Local instance registry; no machine-specific defaults."""
import json, os, tempfile
from pathlib import Path

HOME = Path.home()
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', HOME/'.config'))/'mo2-tui'
GAMES = {'newvegas': ('Fallout: New Vegas', 22380, 'FalloutNV.esm'), 'fallout3': ('Fallout 3', 22300, 'Fallout3.esm'), 'ttw': ('Tale of Two Wastelands', 22380, 'FalloutNV.esm')}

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
    records=load(); records[str(root)]={'game':game,'data':str(data)}
    write_private(CONFIG/'instances.json',json.dumps(records,indent=2).encode()); return root

def unregister(root):
    records=load(); records.pop(str(root),None); write_private(CONFIG/'instances.json',json.dumps(records,indent=2).encode())

def discover(base):
    base=Path(base).expanduser(); candidates=[base]
    if base.is_dir(): candidates.extend(base.iterdir())
    return sorted(p for p in candidates if (p/'mods').is_dir() and (p/'profiles').is_dir())

def steam_roots():
    candidates=[HOME/'.local/share/Steam', HOME/'.steam/steam', HOME/'.var/app/com.valvesoftware.Steam/.local/share/Steam']
    return sorted(set(p.resolve() for p in candidates if (p/'userdata').is_dir()))
