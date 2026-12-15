#!/usr/bin/env python3
"""MO2 terminal interface and profile operations for Fallout 3 / New Vegas / TTW / Oblivion."""
import time, curses, os, sys, re, shutil, subprocess, tempfile, zipfile, struct, json, hashlib, stat, urllib.request, urllib.error
from pathlib import Path, PurePosixPath
from datetime import datetime

from . import settings, nexus, steam
HOME = Path.home()
GAME = None
DOMAIN = 'newvegas'
EXT = {'.esm', '.esp'}
CONFIGS = ('modlist.txt','plugins.txt','loadorder.txt')

class Problem(Exception): pass

def read(p):
    return p.read_bytes().decode('utf-8-sig').splitlines()
def render(lines, original):
    sep = '\r\n' if b'\r\n' in original else '\n'
    return (b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b'') + (sep.join(lines)+sep).encode('utf-8')
def atomic(p, data):
    with tempfile.NamedTemporaryFile(dir=p.parent, prefix='.mo2-tui-', delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data); f.flush(); os.fsync(f.fileno())
            if p.exists(): os.chmod(tmp, stat.S_IMODE(p.stat().st_mode))
            os.replace(tmp,p)
        finally: tmp.unlink(missing_ok=True)
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def slug(s): return s.strip().lstrip('*').casefold()
def profile_paths(p): return {n:p/n for n in CONFIGS}
def active(lines):
    rows = [x.strip() for x in lines if x.strip() and not x.lstrip().startswith('#')]
    if any(x.startswith('*') for x in rows): rows = [x for x in rows if x.startswith('*')]
    return [x.lstrip('*') for x in rows]
def mod_states(lines):
    return {x[1:]:x[0] for x in lines if x and x[0] in '+-'}
def change_mod(lines, name, state):
    out=list(lines)
    for i,x in enumerate(out):
        if x and x[0] in '+-' and x[1:].casefold()==name.casefold():
            if state: out[i]=state+name
            else: out.pop(i)
            return out
    if state: out.insert(1 if out and out[0].startswith('#') else 0,state+name)
    return out

def instances():
    return sorted(Path(p) for p in settings.load())
def profiles(root):
    return sorted([p for p in (root/'profiles').iterdir() if p.is_dir() and all((p/n).is_file() for n in CONFIGS)])
def mods(root):
    return sorted([p for p in (root/'mods').iterdir() if p.is_dir() and not p.is_symlink()],key=lambda p:p.name.casefold())
def plugins(folder):
    return {p.name.casefold():p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXT} if folder.is_dir() else {}
def index(root, ml, extra=None):
    # MO2 lists highest asset priority first. Overwrite wins over all mods.
    out=plugins(GAME) if GAME is not None else {}
    for name,state in reversed(list(mod_states(ml).items())):
        if state=='+': out.update(plugins(extra[name] if extra and name in extra else root/'mods'/name))
    out.update(plugins(root/'overwrite'))
    return out

def header(p):
    # Classic TES4 has a 20-byte record header; FO3/FNV use 24 bytes.
    header_size=20 if DOMAIN=='oblivion' else 24
    with p.open('rb') as f:
        h=f.read(header_size)
        if len(h)!=header_size or h[:4]!=b'TES4': raise Problem(f'Invalid TES4 plugin: {p.name}')
        length,flags=struct.unpack_from('<II',h,4)
        if length>16*1024*1024: raise Problem(f'Unexpected header size: {p.name}')
        data=f.read(length)
    if len(data)!=length: raise Problem(f'Truncated header: {p.name}')
    pos=0; masters=[]; extended=None
    while pos+6<=len(data):
        tag=data[pos:pos+4]; size=struct.unpack_from('<H',data,pos+4)[0]; pos+=6
        if extended is not None: size,extended=extended,None
        if pos+size>len(data): raise Problem(f'Malformed header: {p.name}')
        payload=data[pos:pos+size]; pos+=size
        if tag==b'XXXX' and size==4: extended=struct.unpack('<I',payload)[0]
        if tag==b'MAST': masters.append(payload.rstrip(b'\0').decode('cp1252',errors='replace'))
    return bool(flags&1) or p.suffix.lower()=='.esm', masters

def issues(root, ml, pl, extra=None):
    ix=index(root,ml,extra); order=active(pl); pos={x.casefold():i for i,x in enumerate(order)}; problems=set()
    for name in order:
        k=name.casefold(); p=ix.get(k)
        if p is None: problems.add(f'{name}: active file not found'); continue
        try: _, required=header(p)
        except (OSError,Problem) as e: problems.add(str(e)); continue
        for m in required:
            mk=m.casefold()
            if mk not in pos: problems.add(f'{name}: missing active master {m}')
            elif mk not in ix: problems.add(f'{name}: missing master file {m}')
            elif pos[mk]>=pos[k]: problems.add(f'{name}: master loads too late: {m}')
    return problems

def arrange(lines, selected, ix, starred=False):
    # Keep existing order; place newly enabled master files in master block and ESPs at end.
    new={x.casefold():x for x in selected}; out=[x for x in lines if slug(x) not in new]
    remaining=list(new.values())
    while remaining:
        names={x.casefold() for x in remaining}; progressed=False
        for name in list(remaining):
            ismaster, deps=header(ix[name.casefold()])
            if any(d.casefold() in names for d in deps): continue
            val=('*' if starred else '')+name
            if ismaster:
                master_positions=[]
                for i,x in enumerate(out):
                    p=ix.get(slug(x))
                    if p and header(p)[0]: master_positions.append(i)
                at=max(master_positions,default=0)+1
                # Allow a dependency flagged as non-master to precede this entry.
                for i,x in enumerate(out):
                    if slug(x) in {d.casefold() for d in deps}: at=max(at,i+1)
                out.insert(at,val)
            else: out.append(val)
            remaining.remove(name); progressed=True; break
        if not progressed: raise Problem('Circular dependency among selected plugins')
    return out

def check_order(root, old, new, extra=None):
    a=issues(root,old['modlist.txt'],old['plugins.txt'])
    b=issues(root,new['modlist.txt'],new['plugins.txt'],extra)
    added=sorted(b-a)
    if added: raise Problem('New dependency problems:\n'+'\n'.join(added[:20]))
    ix=index(root,new['modlist.txt'],extra)
    pos={slug(x):i for i,x in enumerate(new['loadorder.txt']) if x.strip() and not x.startswith('#')}
    for x in active(new['plugins.txt']):
        if x.casefold() not in ix: continue
        if x.casefold() not in pos and x not in active(old['plugins.txt']): raise Problem(f'{x}: missing from loadorder.txt')
        if x not in active(old['plugins.txt']):
            for m in header(ix[x.casefold()])[1]:
                if m.casefold() not in pos or pos[m.casefold()]>=pos[x.casefold()]: raise Problem(f'{x}: invalid loadorder.txt master {m}')

def require_closed():
    # Wine comm names may be truncated; inspect process executable/command line for current user.
    if not Path('/proc').is_dir(): return
    for p in Path('/proc').iterdir():
        if not p.name.isdigit() or int(p.name)==os.getpid(): continue
        try:
            if p.stat().st_uid!=os.getuid(): continue
            comm=(p/'comm').read_text().strip().lower()
            if comm in ('falloutnv.exe','falloutnvlaunc','modorganizer.ex','modorganizer.exe','nvse_loader.exe','fallout3.exe','falloutlauncher','falloutlauncher.exe','fose_loader.exe','fallout3ng.exe','nvforever','oblivion.exe','oblivionlaunche','oblivionlauncher.exe','obse_loader.exe','xobse_loader.exe'):
                raise Problem('Close the game and Mod Organizer 2 before changing profiles.')
            args=(p/'cmdline').read_bytes().split(b'\0')
            for arg in args[:4]:
                s=arg.decode(errors='replace').replace('\\','/').split('/')[-1].lower()
                if s in ('falloutnv.exe','falloutnvlauncher.exe','modorganizer.exe','nvse_loader.exe','fallout3.exe','falloutlauncher.exe','fose_loader.exe','oblivion.exe','oblivionlauncher.exe','obse_loader.exe','xobse_loader.exe'):
                    raise Problem('Close the game and Mod Organizer 2 before changing profiles.')
        except (FileNotFoundError,PermissionError,ProcessLookupError): pass

def transaction(root, changes, moves=(), action='change'):
    # moves are source -> destination, with a transaction-local target if destination is None.
    require_closed()
    base=root/'backups'/'mo2-tui'; base.mkdir(parents=True,exist_ok=True)
    b=Path(tempfile.mkdtemp(prefix=f'{time.time_ns():020d}-',dir=base))
    records=[]; completed=[]
    plan=[]
    for i,(p,new) in enumerate(changes.items()):
        old=p.read_bytes(); backup=b/f'config-{i}'; backup.write_bytes(old)
        records.append({'path':str(p),'backup':str(backup),'after':hashlib.sha256(new).hexdigest()})
    for i,(src,dst) in enumerate(moves):
        dst=dst if dst is not None else b/f'removed-{i}'
        if dst.exists() or not src.is_dir(): raise Problem(f'Invalid move: {src} -> {dst}')
        # Staged install sources are temporary. Undo moves installed folders into backup instead.
        undo= b/f'undone-install-{i}' if dst.parent==root/'mods' else src
        plan.append({'src':str(src),'dst':str(dst),'undo':str(undo)})
    journal={'action':action,'configs':records,'moves':plan,'state':'pending'}
    jf=b/'journal.json'; jf.write_text(json.dumps(journal,indent=2))
    try:
        for m in plan:
            Path(m['src']).rename(m['dst']); completed.append(m)
        for p,new in changes.items(): atomic(p,new)
        journal['state']='done'; jf.write_text(json.dumps(journal,indent=2))
    except BaseException:
        for r in records: atomic(Path(r['path']),Path(r['backup']).read_bytes())
        for m in reversed(completed): Path(m['dst']).rename(m['src'])
        journal['state']='failed'; jf.write_text(json.dumps(journal,indent=2)); raise
    return b

def rollback(root):
    require_closed(); base=root/'backups'/'mo2-tui'
    journals=sorted(base.glob('*/journal.json'),reverse=True)
    for jf in journals:
        j=json.loads(jf.read_text())
        if j['state']=='pending': raise Problem(f'Interrupted transaction: inspect {jf} before undo.')
        if j['state']=='done': break
    else: raise Problem('No completed transactions to undo')
    for r in j['configs']:
        if not Path(r['path']).is_file() or digest(Path(r['path']))!=r['after']:
            raise Problem('Configuration has changed since this transaction. Automatic undo refused.\n'+str(jf.parent))
    for m in j['moves']:
        if not Path(m['dst']).is_dir() or Path(m['undo']).exists(): raise Problem('Mod folders changed; automatic undo refused.')
    current={Path(r['path']):Path(r['path']).read_bytes() for r in j['configs']}; completed=[]
    try:
        for m in reversed(j['moves']): Path(m['dst']).rename(m['undo']); completed.append(m)
        for r in j['configs']: atomic(Path(r['path']),Path(r['backup']).read_bytes())
        j['state']='undone'; jf.write_text(json.dumps(j,indent=2))
    except BaseException:
        for p,data in current.items(): atomic(p,data)
        for m in reversed(completed): Path(m['undo']).rename(m['dst'])
        raise
    return f"Undid {j['action']}\n{jf.parent}"

def load_profile(p): return {n:read(f) for n,f in profile_paths(p).items()}
def changes_for(p, new):
    out={}
    for n,f in profile_paths(p).items():
        before=f.read_bytes()
        if read(f)!=new[n]: out[f]=render(new[n],before)
    return out

def apply_mod(root,p,folder,enable,selected=(),stage=None):
    old=load_profile(p); new={k:list(v) for k,v in old.items()}; name=folder.name
    new['modlist.txt']=change_mod(new['modlist.txt'],name,'+' if enable else '-')
    extra={name:stage} if stage else None
    ix=index(root,new['modlist.txt'],extra)
    if enable:
        for plugin in selected:
            if plugin.casefold() not in ix: raise Problem(f'Selected plugin not found: {plugin}')
        added=[x for x in selected if x.casefold() not in {s.casefold() for s in active(old['plugins.txt'])}]
        for k in ('plugins.txt','loadorder.txt'):
            # Preserve star-based profiles if encountered; FNV normally uses plain entries.
            new[k]=arrange(new[k],added,ix,k=='plugins.txt' and any(x.startswith('*') for x in old[k]))
    else:
        gone=set(plugins(folder))-set(ix)
        for k in ('plugins.txt','loadorder.txt'): new[k]=[x for x in new[k] if slug(x) not in gone]
    check_order(root,old,new,extra)
    ch=changes_for(p,new)
    if not ch and stage is None: return 'No changes needed.'
    b=transaction(root,ch,[(stage,folder)] if stage else [],'install '+name if stage else ('enable ' if enable else 'disable ')+name)
    return f'Saved. Backup: {b}'

def remove_mod(root,p,folder):
    ch={}
    for pr in profiles(root):
        old=load_profile(pr); name=folder.name; state=mod_states(old['modlist.txt']).get(name)
        if pr!=p and state=='+': raise Problem(f'Also enabled in {pr.name}. Disable there first.')
        new={k:list(v) for k,v in old.items()}
        new['modlist.txt']=change_mod(new['modlist.txt'],name,None)
        ix=index(root,new['modlist.txt']); gone=set(plugins(folder))-set(ix)
        for k in ('plugins.txt','loadorder.txt'): new[k]=[x for x in new[k] if slug(x) not in gone]
        check_order(root,old,new); ch.update(changes_for(pr,new))
    b=transaction(root,ch,[(folder,None)],'remove '+folder.name)
    return f'Moved to recoverable backup: {b}'


def priority_entries(lines):
    """MO2 serializes the highest priority first; display lowest first."""
    return [(row[1:],row[0]) for row in reversed(lines) if row and row[0] in '+-']

def priority_rows(root,lines):
    folders={p.name:p for p in mods(root)}
    entries=priority_entries(lines)
    rows=[]
    for priority,(name,state) in enumerate(entries):
        folder=folders.pop(name,None)
        if name.casefold().endswith('_separator'):
            label=f'[{priority:03d}] --- {name[:-10]} ---'
        else:
            label=f'[{"ON" if state=="+" else "off"}] {priority:03d}  {name}'
            if folder is None: label+=' (missing)'
        rows.append((label,name,folder))
    for name,folder in folders.items():
        rows.append((f'[off]  ---  {name} (not in profile)',name,folder))
    return rows


def grouped_rows(rows,collapsed,selected):
    """Produce section headings, row labels and names hidden by collapse."""
    result=[]; hidden=set(); section=None
    counts={}
    for label,name,folder in rows:
        if name.casefold().endswith('_separator'):
            section=name; counts[section]=0
        elif section and '(not in profile)' not in label: counts[section]+=1
    section=None
    for label,name,folder in rows:
        if name.casefold().endswith('_separator'):
            section=name
            label=f'{"▶" if name in collapsed else "▼"} {name[:-10]} ({counts[name]})'
        else:
            unlisted='(not in profile)' in label
            if section in collapsed and not unlisted: hidden.add(name)
            label=label.replace('[ON]','[x]',1).replace('[off]','[ ]',1)
            if name in selected: label='* '+label
        result.append((label,name))
    return result,hidden

def shift_group(order,selected,delta):
    """Move selected entries by one slot without reversing their relative order."""
    out=list(order); selected=set(selected)
    if delta<0:
        for i in range(1,len(out)):
            if out[i] in selected and out[i-1] not in selected: out[i-1],out[i]=out[i],out[i-1]
    elif delta>0:
        for i in range(len(out)-2,-1,-1):
            if out[i] in selected and out[i+1] not in selected: out[i],out[i+1]=out[i+1],out[i]
    return out

def reorder_mods(root,p,before,ordered):
    old=load_profile(p)
    current=priority_entries(old['modlist.txt'])
    if current!=before: raise Problem('Mod priority changed; reopen move mode.')
    names=[name for name,state in current]
    if len(set(names))!=len(names) or len(ordered)!=len(names) or set(ordered)!=set(names):
        raise Problem('Invalid or ambiguous mod priority list.')
    if ordered==names: return 'No changes needed.'
    states=dict(current); new={k:list(v) for k,v in old.items()}
    replacement=iter([states[name]+name for name in reversed(ordered)])
    new['modlist.txt']=[next(replacement) if row and row[0] in '+-' else row for row in old['modlist.txt']]
    check_order(root,old,new)
    b=transaction(root,changes_for(p,new),action='reorder mod priority')
    return f'Saved mod priority. Backup: {b}'

def active_plugin_order(profile):
    enabled={name.casefold():name for name in active(profile['plugins.txt'])}
    order=[enabled[slug(x)] for x in profile['loadorder.txt'] if slug(x) in enabled]
    if len(order)!=len(enabled) or len(set(x.casefold() for x in order))!=len(order):
        raise Problem('Active plugins and loadorder.txt disagree; repair in MO2 first.')
    return order

def reorder_plugins(root,p,before,ordered):
    old=load_profile(p)
    current=active_plugin_order(old)
    if current!=before: raise Problem('Plugin load order changed; reopen move mode.')
    if len(ordered)!=len(current) or set(ordered)!=set(current):
        raise Problem('Invalid plugin load order.')
    if ordered==current: return 'No changes needed.'
    base={'falloutnv.esm','fallout3.esm','oblivion.esm'}
    if any(x.casefold() in base and ordered.index(x)!=current.index(x) for x in current):
        raise Problem('The base game master cannot be moved.')
    ix=index(root,old['modlist.txt'])
    def violations(order):
        regular=False; result=set()
        for name in order:
            path=ix.get(name.casefold())
            if path is None: raise Problem(f'Active plugin not found: {name}')
            master,_=header(path)
            if master and regular: result.add(name.casefold())
            if not master: regular=True
        # Compare dependency order using the real loadorder, not just plugins.txt.
        result.update(issues(root,old['modlist.txt'],order))
        return result
    added=violations(ordered)-violations(current)
    if added: raise Problem('Invalid plugin order (master or dependency):\n'+'\n'.join(sorted(added)[:20]))
    new={k:list(v) for k,v in old.items()}
    for key in ('loadorder.txt','plugins.txt'):
        slots={x.casefold() for x in current}
        entries={slug(x):x for x in old[key] if slug(x) in slots}
        if len(entries)!=len(slots): raise Problem(f'Active entries disagree in {key}.')
        replacement=iter(entries[x.casefold()] for x in ordered)
        new[key]=[next(replacement) if slug(x) in slots else x for x in old[key]]
    check_order(root,old,new)
    b=transaction(root,changes_for(p,new),action='reorder plugins')
    return f'Saved plugin load order. Backup: {b}'

def clone_profile(root, profile, name):
    require_closed()
    if not name or name in ('.','..') or '/' in name or '\\' in name or any(ord(c)<32 for c in name): raise Problem('Invalid profile name')
    dest=root/'profiles'/name
    if any(x.name.casefold()==name.casefold() for x in dest.parent.iterdir()): raise Problem('Profile already exists')
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage=Path(temp)/name; stage.mkdir()
        for p in profile.iterdir():
            if p.is_file() and not p.is_symlink() and (p.name in CONFIGS or p.suffix.lower() in ('.ini','.txt') or p.name=='settings.ini'):
                shutil.copy2(p,stage/p.name)
        if not all((stage/n).is_file() for n in CONFIGS): raise Problem('Incomplete profile')
        stage.rename(dest)
    return dest

def archives(root):
    # Most recent downloads first, with a stable name tie-breaker.
    return sorted([p for p in (root/'downloads').iterdir() if p.is_file() and p.suffix.lower() in {'.zip','.7z','.rar'}],
                  key=lambda p:(-p.stat().st_mtime_ns,p.name.casefold(),p.name)) if (root/'downloads').is_dir() else []

def safe_member(n):
    p=PurePosixPath(n.replace('\\','/'))
    if p.is_absolute() or '..' in p.parts or (p.parts and ':' in p.parts[0]) or '\\' in n or any(ord(c)<32 for c in n): raise Problem(f'Unsafe archive member: {n!r}')

def extract(archive,stage):
    if archive.suffix.lower()=='.zip':
        with zipfile.ZipFile(archive) as z:
            for i in z.infolist():
                safe_member(i.filename)
                if stat.S_ISLNK(i.external_attr>>16): raise Problem('Archive contains symlinks')
            z.extractall(stage)
    else:
        tar=shutil.which('bsdtar')
        if not tar: raise Problem('RAR/7z extraction requires bsdtar (libarchive).')
        listing=subprocess.run([tar,'-tf',str(archive)],capture_output=True,text=True,check=True).stdout
        for n in listing.splitlines(): safe_member(n)
        subprocess.run([tar,'--no-same-owner','--no-same-permissions','-xf',str(archive),'-C',str(stage)],check=True,capture_output=True)
    for p in stage.rglob('*'):
        if DOMAIN=='oblivion' and p.is_file() and (p.name.casefold() in ('oblivion.exe','oblivionlauncher.exe','obse_loader.exe','xobse_loader.exe','obse_steam_loader.dll') or re.fullmatch(r'(?:x?obse)_1_2_\d+\.dll',p.name.casefold())):
            raise Problem('Game-root executable or script extender detected. Install it using MO2/root tools, not as a Data mod.')
        if p.is_symlink() or not (p.is_file() or p.is_dir()) or (p.is_file() and p.stat().st_nlink>1): raise Problem('Archive contains link or special file')
        if p.name.casefold()=='fomod': raise Problem('FOMOD detected. Install with MO2 GUI to choose options.')
    # Refuse ambiguous multi-option archives. Support Data wrapper and single nested folder.
    markers={'meshes','textures','sound','music','nvse','config','keywords','menus','scripts','interface','mcm','video','shaders','strings','lsdata','obse','distantlod','trees','fonts'}
    base=stage
    while True:
        children=list(base.iterdir()); dirs=[p for p in children if p.is_dir()]
        root_payload=any(p.is_file() and p.suffix.lower() in EXT|{'.bsa'} or p.is_dir() and p.name.casefold() in markers for p in children)
        if root_payload: break
        if len(dirs)==1: base=dirs[0]; continue
        raise Problem('Cannot identify one unambiguous MO2 data folder. Use MO2 GUI.')
    for d in base.iterdir():
        if d.is_dir() and d.name.casefold() not in markers and any(x.suffix.lower() in EXT for x in d.rglob('*') if x.is_file()): raise Problem('Multiple plugin option directories; use MO2 GUI.')
    return base

class UI:
    def __init__(self,s):
        self.s=s; s.keypad(True); curses.curs_set(0)
        if hasattr(curses,'set_escdelay'): curses.set_escdelay(100)
        self.palette=self.init_palette()
        if os.environ.get('MO2_TUI_MOUSE')=='1':
            try: curses.mousemask(curses.ALL_MOUSE_EVENTS)
            except curses.error: pass
    @staticmethod
    def init_palette():
        # Keep terminal background and honor its ANSI theme. Never require color.
        if os.environ.get('NO_COLOR'): return {}
        try:
            if not curses.has_colors(): return {}
            curses.start_color()
            curses.use_default_colors()
        except curses.error: return {}
        palette={}
        roles=[('accent',curses.COLOR_CYAN),('success',curses.COLOR_GREEN),
               ('warning',curses.COLOR_YELLOW),('error',curses.COLOR_RED),
               ('detail',curses.COLOR_MAGENTA),('info',curses.COLOR_BLUE)]
        for index,(role,fg) in enumerate(roles,1):
            if index>=curses.COLOR_PAIRS or fg>=curses.COLORS: continue
            try:
                curses.init_pair(index,fg,-1)
                palette[role]=curses.color_pair(index)
            except curses.error: continue
        return palette
    def style(self,role='',flags=0):
        return getattr(self,'palette',{}).get(role,0)|flags
    @staticmethod
    def item_role(label):
        if label.startswith(('▶','▼')): return 'warning'
        if label.startswith(('[ON]','[x]')): return 'success'
        if label.startswith(('[off]','[ ]')): return 'muted'
        if label.startswith(('Remove ','Unregister ','Undo ','Remove stored')): return 'warning'
        if label.startswith('Open '): return 'accent'
        return ''
    @staticmethod
    def result_role(line):
        text=line.casefold()
        if any(x in text for x in (': file lookup or selection failed',': download failed',': installation refused')): return 'error'
        if text.startswith(('downloaded ','already downloaded:','validated.')) or text.endswith(': installed and enabled'): return 'success'
        if text.endswith((': skipped',': installation skipped')): return 'warning'
        return ''
    def line(self,y,x,text,attr=0):
        h,w=self.s.getmaxyx()
        if y>=0 and y<h and x<w-1:
            try: self.s.addnstr(y,x,str(text),w-x-1,attr)
            except curses.error: pass
    def frame(self,title,sub=''):
        self.s.erase()
        self.line(0,1,' MO2 TUI | Fallout & Oblivion ',self.style('accent',curses.A_BOLD))
        role='error' if any(word in title.casefold() for word in ('failed','refused')) else 'accent'
        self.line(1,1,title,self.style(role,curses.A_BOLD))
        self.line(2,1,sub,self.style('detail'))
    def choose(self,title,items,sub='',search=True,state=None,multi=False,space_action=False,shortcuts=None,tab=None,hidden=None,global_shortcuts=None,directory=False):
        # Caller-owned state keeps the highlighted item and filter across actions.
        state={} if state is None else state
        query=state.get('query','') if search else ''
        at=state.get('at',0); top=state.get('top',0); editing=False
        visible=[(label,value) for label,value in items if query.casefold() in label.casefold() and (query or not hidden or value not in hidden)]
        if 'value' in state:
            at=next((i for i,(_,v) in enumerate(visible) if v==state['value']),at)
        while True:
            visible=[(label,value) for label,value in items if query.casefold() in label.casefold() and (query or not hidden or value not in hidden)]
            h,w=self.s.getmaxyx(); extra=1 if tab else 0; rows=max(1,h-7-extra)
            at=max(0,min(at,len(visible)-1))
            top=max(0,min(top,at,max(0,len(visible)-rows)))
            if at>=top+rows: top=at-rows+1
            self.frame(title,sub)
            if tab:
                for name,x in (('Mods',2),('Plugins',12),('Downloads',24)):
                    selected=name==tab
                    self.line(3,x,f' {name} ',self.style('accent',curses.A_REVERSE|curses.A_BOLD) if selected else curses.A_DIM)
            position=f'{at+1 if visible else 0}/{len(visible)}'
            if search:
                self.line(3+extra,1,f'Filter: {query}'+('▏' if editing else '')+f'  ({len(visible)}/{len(items)}) | {position}',
                          self.style('accent',curses.A_BOLD) if editing else curses.A_DIM)
            else: self.line(3+extra,1,f'{len(visible)} items',curses.A_DIM)
            if not visible: self.line(4+extra,2,'No matching items' if query else 'Nothing here yet.',self.style('warning'))
            for i,(label,value) in enumerate(visible[top:top+rows],top):
                role=self.item_role(label.lstrip('* '))
                flags=curses.A_DIM if role=='muted' else 0
                if i==at:
                    # Use reverse video for the whole focused row, even without color.
                    text=('› '+label).ljust(max(0,w-3))
                    attr=self.style('accent',curses.A_REVERSE|curses.A_BOLD)
                else:
                    text='  '+label
                    attr=self.style(role,flags)
                self.line(4+extra+i-top,2,text,attr)
                if query and i!=at and len(text.casefold())==len(text):
                    match=text.casefold().find(query.casefold())
                    if match>=0: self.line(4+extra+i-top,2+match,text[match:match+len(query)],attr|curses.A_UNDERLINE|curses.A_BOLD)
            if len(visible)>rows and w>8:
                thumb=max(1,rows*rows//len(visible)); start=top*(rows-thumb)//max(1,len(visible)-rows)
                for i in range(rows): self.line(4+extra+i,w-2,'┃' if start<=i<start+thumb else '│',self.style('accent') if start<=i<start+thumb else curses.A_DIM)
            if editing:
                hint='Type to filter | Enter: done | Esc: cancel typing | Ctrl+U: clear'
            elif directory: hint='Enter: open | Space: select | Esc: cancel'
            elif multi: hint='Space: toggle | Enter: apply | Esc: cancel'
            elif tab=='Mods': hint='M: move D: off U: uninstall A: enable X: mark I: info'
            elif tab=='Downloads': hint='N: Nexus queue | Enter: install | Esc: back'
            elif shortcuts: hint='M: move plugin | Esc/Left: back'
            elif space_action: hint='Space: enable/disable | Enter: actions | Esc/Left: back'
            else: hint='Space/Enter/Right: open | Esc/Left: back'
            self.line(h-3,1,hint,self.style('accent'))
            if directory: self.line(h-2,1,'↑↓: move | Left: parent | H: hidden folders',curses.A_DIM)
            else: self.line(h-2,1,('Tab: switch | ' if tab else '')+('Space: toggle | C: clear marks | /: search' if tab=='Mods' else '↑↓: move | /: search | Esc: back') if tab else '↑↓: move | PgUp/PgDn: scroll'+(' | /: search | Ctrl+U: clear' if search else ''),curses.A_DIM)
            notice=getattr(self,'notice',None)
            if notice: self.line(h-1,1,notice,self.style('success',curses.A_BOLD))
            self.s.refresh(); raw=self.s.get_wch()
            self.notice=None
            key=ord(raw) if isinstance(raw,str) else raw
            if key==getattr(curses,'KEY_MOUSE',-1):
                try: _,mx,my,_,buttons=curses.getmouse()
                except curses.error: continue
                if buttons & getattr(curses,'BUTTON4_PRESSED',0): at-=3; continue
                if buttons & getattr(curses,'BUTTON5_PRESSED',0): at+=3; continue
                if buttons & (curses.BUTTON1_CLICKED|curses.BUTTON1_PRESSED|curses.BUTTON1_DOUBLE_CLICKED):
                    if tab and my==3:
                        destination=next((name for name,x in (('Mods',2),('Plugins',12),('Downloads',24)) if x<=mx<x+len(name)+2),None)
                        if destination and destination!=tab:
                            state.update(query=query,at=at,top=top)
                            if visible: state['value']=visible[at][1]
                            else: state.pop('value',None)
                            return '@tab:'+destination
                    row=my-(4+extra)+top
                    if 4+extra<=my<4+extra+rows and 0<=row<len(visible): at=row; editing=False
                continue
            if tab and key in (9,getattr(curses,'KEY_BTAB',-1)):
                state.update(query=query,at=at,top=top)
                if visible: state['value']=visible[at][1]
                else: state.pop('value',None)
                return '@backtab' if key==getattr(curses,'KEY_BTAB',-1) else '@tab'
            if editing:
                if key==27: query,at,top=edit_start; editing=False
                elif key in (10,13,curses.KEY_ENTER): editing=False
                elif key in (8,127,curses.KEY_BACKSPACE): query=query[:-1]; at=top=0
                elif key==21: query=''; at=top=0
                elif key in (curses.KEY_UP,curses.KEY_DOWN,curses.KEY_PPAGE,curses.KEY_NPAGE):
                    editing=False
                    at+= {curses.KEY_UP:-1,curses.KEY_DOWN:1,curses.KEY_PPAGE:-rows,curses.KEY_NPAGE:rows}[key]
                elif isinstance(raw,str) and raw.isprintable(): query+=raw; at=top=0
                continue
            if directory and key==curses.KEY_LEFT: return '@parent'
            if key in (27,curses.KEY_LEFT):
                state.update(query=query,at=at,top=top)
                if visible: state['value']=visible[at][1]
                else: state.pop('value',None)
                return None
            if key in (curses.KEY_UP,ord('k')): at-=1
            elif key in (curses.KEY_DOWN,ord('j')): at+=1
            elif key==curses.KEY_PPAGE: at-=rows
            elif key==curses.KEY_NPAGE: at+=rows
            elif key==curses.KEY_HOME: at=0
            elif key==curses.KEY_END: at=len(visible)-1
            elif key==ord('/') and search: edit_start=(query,at,top); editing=True
            elif key==21 and search: query=''; at=top=0
            elif global_shortcuts and key in global_shortcuts:
                state.update(query=query,at=at,top=top)
                if visible: state['value']=visible[at][1]
                return global_shortcuts[key]
            elif shortcuts and key in shortcuts and visible:
                value=visible[at][1]
                state.update(query=query,at=at,top=top,value=value)
                return (shortcuts[key],value)
            elif key in (10,13,curses.KEY_ENTER,32,curses.KEY_RIGHT):
                if multi and key in (10,13,curses.KEY_ENTER):
                    state.update(query=query,at=at,top=top)
                    return '@apply'
                if multi and key==curses.KEY_RIGHT: continue
                if not visible: continue
                value=visible[at][1]
                state.update(query=query,at=at,top=top,value=value)
                if space_action and key==32: return ('@space',value)
                return value
    def ask(self,label,default=''):
        value=default; pos=len(value); offset=0
        curses.curs_set(1)
        try:
            while True:
                h,w=self.s.getmaxyx(); width=max(1,w-5)
                offset=max(0,min(offset,pos))
                if pos>=offset+width: offset=pos-width+1
                self.frame(label,'Enter: accept | Ctrl+U: clear | Esc: cancel')
                self.line(4,1,'> '+value[offset:offset+width],self.style('accent',curses.A_BOLD))
                try: self.s.move(4,3+pos-offset)
                except curses.error: pass
                self.s.refresh(); key=self.s.get_wch()
                if key=='\x1b': return None
                if key in ('\n','\r') or key==curses.KEY_ENTER: return value.strip()
                if key in ('\b','\x7f',curses.KEY_BACKSPACE):
                    if pos: value=value[:pos-1]+value[pos:]; pos-=1
                elif key==curses.KEY_DC: value=value[:pos]+value[pos+1:]
                elif key==curses.KEY_LEFT: pos=max(0,pos-1)
                elif key==curses.KEY_RIGHT: pos=min(len(value),pos+1)
                elif key in (curses.KEY_HOME,'\x01'): pos=0
                elif key in (curses.KEY_END,'\x05'): pos=len(value)
                elif key=='\x15': value=''; pos=offset=0
                elif isinstance(key,str) and key.isprintable():
                    value=value[:pos]+key+value[pos:]; pos+=1
        finally: curses.curs_set(0)
    def message(self,title,message):
        import textwrap
        top=0
        while True:
            h,w=self.s.getmaxyx(); rows=max(1,h-5)
            lines=[(s,self.result_role(line)) for line in str(message).splitlines() for s in (textwrap.wrap(line,width=max(12,w-4),replace_whitespace=False) or [''])]
            top=max(0,min(top,max(0,len(lines)-rows)))
            self.frame(title)
            for i,(line,role) in enumerate(lines[top:top+rows]): self.line(i+3,2,line,self.style(role))
            self.line(h-1,1,'↑↓: scroll | Space/Enter/Esc: return',self.style('accent')); self.s.refresh()
            key=self.s.getch()
            if key in (10,13,27,32,curses.KEY_ENTER,curses.KEY_LEFT): return
            if key==curses.KEY_UP: top-=1
            elif key==curses.KEY_DOWN: top+=1
            elif key==curses.KEY_PPAGE: top-=rows
            elif key==curses.KEY_NPAGE: top+=rows
    def confirm(self,title,body,default_accept=False):
        import textwrap
        top=0; yes=default_accept
        while True:
            h,w=self.s.getmaxyx(); rows=max(1,h-7)
            lines=[s for line in str(body).splitlines() for s in (textwrap.wrap(line,width=max(12,w-4),replace_whitespace=False) or [''])]
            top=max(0,min(top,max(0,len(lines)-rows)))
            self.frame(title)
            for i,line in enumerate(lines[top:top+rows]): self.line(i+3,2,line)
            self.line(h-4,2,'[ Cancel ]',self.style('warning',0 if yes else curses.A_REVERSE))
            self.line(h-4,17,'[ Accept ]',self.style('success',curses.A_REVERSE if yes else 0))
            self.line(h-2,1,'←→: choose | Space/Enter: accept | Y/N | Esc: cancel',self.style('accent'))
            self.line(h-1,1,'↑↓ / PgUp/PgDn: scroll details',curses.A_DIM)
            self.s.refresh(); key=self.s.getch()
            if key in (27,ord('n'),ord('N')): return False
            if key in (ord('y'),ord('Y')): return True
            if key in (10,13,32,curses.KEY_ENTER): return yes
            if key==curses.KEY_LEFT: yes=False
            elif key==curses.KEY_RIGHT: yes=True
            elif key==9: yes=not yes
            elif key==curses.KEY_UP: top-=1
            elif key==curses.KEY_DOWN: top+=1
            elif key==curses.KEY_PPAGE: top-=rows
            elif key==curses.KEY_NPAGE: top+=rows
    def select_plugins(self,folder):
        files=list(plugins(folder).values()); selected=set(); cursor={}
        if not files: return []
        if len(files)==1: return [files[0].name]
        while True:
            choices=[(f'[{"x" if p.name in selected else " "}] {p.name}',p.name) for p in files]
            choice=self.choose('Choose plugins to activate',choices,f'{len(selected)} selected | Review optional variants.',state=cursor,multi=True)
            if choice is None: return None
            if choice=='@apply': return sorted(selected)
            if choice in selected: selected.remove(choice)
            else: selected.add(choice)
    def batch_input(self):
        """Accept multiline pastes without starting downloads on each newline."""
        rows=[]; value=''
        curses.curs_set(1)
        try:
            while True:
                h,w=self.s.getmaxyx()
                self.frame('Nexus batch queue','Paste mod IDs or full URLs (spaces, commas or newlines)')
                visible=rows[-max(1,h-8):]
                for i,row in enumerate(visible): self.line(3+i,1,row,self.style('success'))
                self.line(max(4,h-4),1,'> '+value[-max(1,w-5):],self.style('accent',curses.A_BOLD))
                self.line(h-2,1,'Enter: add line | Ctrl+D: review | Ctrl+U: clear line | Esc: cancel',self.style('accent'))
                self.s.refresh(); key=self.s.get_wch()
                if key=='\x1b': return None
                if key=='\x04': return '\n'.join(rows+[value])
                if key in ('\n','\r') or key==curses.KEY_ENTER:
                    if value.strip(): rows.append(value); value=''
                    elif rows: return '\n'.join(rows)
                elif key=='\x15': value=''
                elif key in ('\b','\x7f',curses.KEY_BACKSPACE): value=value[:-1]
                elif isinstance(key,str) and key.isprintable(): value+=key
        finally: curses.curs_set(0)
    def select_nexus_files(self,mod,records,exact=None):
        if exact is not None:
            chosen=[f for f in records if int(f['file_id'])==exact]
            if len(chosen)!=1: raise Problem(f'Mod {mod}: requested file ID not available.')
            return chosen
        selected=nexus.default_files(records); cursor={}
        while True:
            items=[]
            for f in records:
                fid=int(f['file_id'])
                items.append((f"[{'x' if fid in selected else ' '}] {f.get('category_name')} | {f.get('name')} v{f.get('version')} | {fid}",fid))
            choice=self.choose(f'Nexus mod {mod}: select files',items,f'{len(selected)} selected | Esc skips this mod',state=cursor,multi=True)
            if choice in (None,'@skip'): return []
            if choice=='@apply':
                return [f for f in records if int(f['file_id']) in selected]
            if choice in selected: selected.remove(choice)
            else: selected.add(choice)
    def download(self,root,p):
        value=self.batch_input()
        if not value: return
        requests=nexus.parse_batch(value,DOMAIN)
        if not requests: return
        mode=self.choose('Batch action',[('Download only','download'),('Download, install and enable in this profile','install')],p.name,search=False)
        if mode is None: return
        if mode=='install': require_closed()
        queue=[]; seen=set(); results=[]; cache={}
        for mod,exact in requests:
            try:
                self.frame('Fetching Nexus files',str(mod)); self.s.refresh()
                if mod not in cache: cache[mod]=nexus.files(DOMAIN,mod)
                records=nexus.selectable_files(cache[mod])
                # An explicitly requested archived file may not be in the general list.
                if exact is not None: records=cache[mod]
                chosen=self.select_nexus_files(mod,records,exact)
                if not chosen: results.append(f'Mod {mod}: skipped')
                for f in chosen:
                    pair=(mod,int(f['file_id']))
                    if pair not in seen:
                        seen.add(pair); queue.append((mod,f))
            except (Problem,ValueError,OSError,KeyError) as e:
                results.append(f'Mod {mod}: file lookup or selection failed ({e})')
        if not queue:
            self.message('Batch summary','\n'.join(results) or 'No files selected.')
            return
        review='\n'.join(f"{mod} / {f['file_id']} | {f.get('name')} v{f.get('version')}" for mod,f in queue)
        if not self.confirm('Run batch queue?',f'{mode} | {p.name}\n{review}\nFiles run in this order. Installation is per mod, not one atomic batch.',default_accept=True): return
        downloaded=[]
        for mod,f in queue:
            try:
                self.frame('Downloading',f['file_name']); self.s.refresh()
                result=nexus.download(root,DOMAIN,mod,f)
                results.append(result)
                downloaded.append((mod,f,root/'downloads'/f['file_name']))
            except (Problem,ValueError,OSError,KeyError) as e:
                results.append(f"Mod {mod} / file {f['file_id']}: download failed ({e})")
        if mode=='install':
            for mod,f,archive in downloaded:
                try:
                    result=self.install_archive(root,p,archive)
                    results.append(f'{archive.name}: '+('installed and enabled' if result else 'installation skipped'))
                except (Problem,OSError,ValueError,subprocess.CalledProcessError,zipfile.BadZipFile) as e:
                    results.append(f'{archive.name}: installation refused ({e})')
        self.message('Batch summary','\n'.join(results))
    def install(self,root,p):
        archive=self.choose('Install downloaded archive',[(f.name,f) for f in archives(root)],f'{root.name} | {p.name}')
        if archive is None: return
        result=self.install_archive(root,p,archive)
        if result: self.notice='Installed successfully.'
    def install_archive(self,root,p,archive):
        require_closed(); default=re.split(r'[- ]\d{4,}(?:[- ]|$)',archive.stem,maxsplit=1)[0].strip()
        name=self.ask('Name of new MO2 mod folder',default)
        if not name: return
        if name in ('.','..') or '/' in name or '\\' in name or name[0] in '+-#' or any(ord(c)<32 for c in name): raise Problem('Invalid mod folder name')
        dest=root/'mods'/name
        if any(x.name.casefold()==name.casefold() for x in (root/'mods').iterdir()): raise Problem('Mod already exists. This version does not overwrite existing mods.')
        self.frame('Inspecting archive',archive.name); self.s.refresh()
        with tempfile.TemporaryDirectory(dir=root,prefix='.mo2-tui-stage-') as tmp:
            stage=extract(archive,Path(tmp))
            chosen=self.select_plugins(stage)
            if chosen is None: return
            if not self.confirm('Install and enable?',f'{name}\nProfile: {p.name}\nPlugins: '+(', '.join(chosen) or '(none)')+'\nArchive: '+archive.name,default_accept=True): return
            # Keep Nexus identity for update tracking in MO2 when sidecar is present.
            meta=Path(str(archive)+'.meta')
            if meta.is_file() and not (stage/'meta.ini').exists():
                import configparser
                c=configparser.ConfigParser(interpolation=None); c.read(meta,encoding='utf-8-sig')
                g=c['General'] if c.has_section('General') else {}
                clean=lambda x:str(x).replace('\n',' ').replace('\r',' ')
                (stage/'meta.ini').write_text('[General]\n'+'\n'.join(f'{k}={clean(v)}' for k,v in {'gameName':DOMAIN,'modid':g.get('modid','0'),'version':g.get('version',''),'installationFile':archive.name,'repository':'Nexus'}.items())+'\n')
            return apply_mod(root,p,dest,True,chosen,stage)
    def move_order(self,title,names,target,labels=None):
        """Preview moving one selected entry; save once or cancel without writes."""
        order=list(names)
        if target not in order: raise Problem('Entry is not in the saved order.')
        at=order.index(target); top=0
        while True:
            h,w=self.s.getmaxyx(); rows=max(1,h-6)
            top=max(0,min(top,at,max(0,len(order)-rows)))
            if at>=top+rows: top=at-rows+1
            self.frame(title,'Move mode | changes are not saved until confirmed')
            for i,name in enumerate(order[top:top+rows],top):
                label=labels.get(name,name) if labels else name
                self.line(3+i-top,2,f'{"›" if i==at else " "} {i:03d}  {label}',
                          self.style('accent',curses.A_REVERSE|curses.A_BOLD) if i==at else 0)
            self.line(h-3,1,'↑↓: move selected | PgUp/PgDn: move by page',self.style('accent'))
            self.line(h-2,1,'M/Space/Enter: save | Esc/Left: cancel',curses.A_DIM)
            self.s.refresh(); key=self.s.getch()
            if key in (27,curses.KEY_LEFT): return None
            if key in (ord('m'),ord('M'),32,10,13,curses.KEY_ENTER): return order
            delta={curses.KEY_UP:-1,curses.KEY_DOWN:1,ord('k'):-1,ord('j'):1,
                   curses.KEY_PPAGE:-rows,curses.KEY_NPAGE:rows}.get(key)
            if delta is not None:
                dest=max(0,min(len(order)-1,at+delta))
                order.insert(dest,order.pop(at)); at=dest
    def plugin_menu(self,root,p,cursor=None):
        cursor={} if cursor is None else cursor
        while True:
            order=active_plugin_order(load_profile(p))
            chosen=self.choose('Active plugin load order',[(f'{i:02X}  {name}',name) for i,name in enumerate(order)],
                               f'{root.name} | {p.name} | '+('MO2 applies timestamps at launch' if DOMAIN=='oblivion' else 'active plugins'),state=cursor,shortcuts={ord('m'):'@move',ord('M'):'@move'},tab='Plugins')
            if chosen is None: return
            if isinstance(chosen,str) and chosen.startswith(('@tab','@backtab')): return chosen
            try:
                if isinstance(chosen,tuple):
                    name=chosen[1]
                    if name.casefold() in ('falloutnv.esm','fallout3.esm','oblivion.esm'): raise Problem('The base game master cannot be moved.')
                    moved=self.move_order('Move plugin',order,name)
                    if moved is not None and moved!=order:
                        reorder_plugins(root,p,order,moved); self.notice='Plugin load order saved.'
                else:
                    ix=index(root,read(p/'modlist.txt'))
                    path=ix.get(chosen.casefold())
                    if path is None: raise Problem('Active plugin file not found.')
                    master,deps=header(path)
                    self.message(chosen,('Master' if master else 'Plugin')+'\nMasters: '+(', '.join(deps) or '(none)'))
            except (Problem,OSError,ValueError) as e: self.message('Action refused / failed',str(e))
    def manage(self,root,p):
        key='profile:'+str(p)
        saved=settings.load_ui_state().get(key,{})
        if not isinstance(saved,dict): saved={}
        tabs=('Mods','Plugins','Downloads')
        cursors={}
        for name in tabs:
            value=saved.get(name,{})
            cursors[name]=value if isinstance(value,dict) else {}
        tab=saved.get('tab','Mods')
        if tab not in tabs: tab='Mods'
        try:
            while True:
                try:
                    if tab=='Mods': result=self.mod_menu(root,p,cursors[tab])
                    elif tab=='Plugins': result=self.plugin_menu(root,p,cursors[tab])
                    else: result=self.download_menu(root,p,cursors[tab])
                except (Problem,OSError,ValueError,subprocess.CalledProcessError,zipfile.BadZipFile) as e:
                    self.message('Manager action refused / failed',str(e))
                    if tab=='Mods': return
                    tab='Mods'; continue
                if isinstance(result,str) and result.startswith('@tab:') and result[5:] in tabs:
                    tab=result[5:]; continue
                if result not in ('@tab','@backtab'): return
                tab=tabs[(tabs.index(tab)+(1 if result=='@tab' else -1))%len(tabs)]
        finally:
            settings.save_ui_state(key,dict(cursors,tab=tab))
    def download_menu(self,root,p,cursor):
        while True:
            files=archives(root)
            # A persisted cursor/filter should not hide a newly arrived archive.
            newest=[files[0].name,files[0].stat().st_mtime_ns] if files else None
            if newest!=cursor.get('newest_archive'):
                cursor.update(query='',at=0,top=0,newest_archive=newest)
                if files: cursor['value']=files[0].name
                else: cursor.pop('value',None)
            chosen=self.choose('Downloaded archives — newest first',[(f'{f.name}  ({f.stat().st_size/1048576:.1f} MiB)',f.name) for f in files],
                               f'{root.name} | {p.name}',state=cursor,tab='Downloads',global_shortcuts={ord('n'):'@new',ord('N'):'@new'})
            if chosen is None or (isinstance(chosen,str) and chosen.startswith(('@tab','@backtab'))): return chosen
            try:
                if chosen=='@new': self.download(root,p)
                else:
                    archive=next((f for f in files if f.name==chosen),None)
                    if archive is None: raise Problem('Archive no longer exists.')
                    if self.install_archive(root,p,archive): self.notice='Installed successfully.'
            except (Problem,OSError,ValueError,subprocess.CalledProcessError,zipfile.BadZipFile) as e:
                self.message('Download / installation failed',str(e))
    def move_group(self,names,marked):
        order=list(names); at=next(i for i,n in enumerate(order) if n in marked); top=0
        while True:
            h,w=self.s.getmaxyx(); rows=max(1,h-6)
            top=max(0,min(top,at,max(0,len(order)-rows)))
            if at>=top+rows: top=at-rows+1
            self.frame('Move marked mods',f'{len(marked)} selected | Relative order preserved')
            for i,name in enumerate(order[top:top+rows],top):
                self.line(3+i-top,2,f'{"*" if name in marked else " "} {i:03d} {name}',
                          self.style('accent',curses.A_REVERSE) if name in marked else 0)
            self.line(h-3,1,'↑↓: move group | M/Space/Enter: save | Esc: cancel',self.style('accent'))
            self.s.refresh(); key=self.s.getch()
            if key in (27,curses.KEY_LEFT): return None
            if key in (ord('m'),ord('M'),32,10,13,curses.KEY_ENTER): return order
            if key in (curses.KEY_UP,curses.KEY_DOWN,ord('k'),ord('j')):
                order=shift_group(order,marked,-1 if key in (curses.KEY_UP,ord('k')) else 1)
                at=next(i for i,n in enumerate(order) if n in marked)
    def mod_menu(self,root,p,cursor):
        collapsed=set(cursor.get('collapsed',[])); marked=set()
        shortcuts={ord(k):action for letters,action in [('mM','@move'),('dD','@disable'),('uU','@remove'),
                   ('aA','@enable'),('xX','@mark'),('iI','@info')] for k in letters}
        while True:
            raw=read(p/'modlist.txt'); ml=mod_states(raw); rows=priority_rows(root,raw)
            folders={n:f for _,n,f in rows if f is not None and not n.casefold().endswith('_separator')}
            marked.intersection_update(folders)
            items,hidden=grouped_rows(rows,collapsed,marked)
            chosen=self.choose('Installed mods — priority order',items,
                               f'{root.name} | {p.name} | {len(marked)} marked',state=cursor,space_action=True,shortcuts=shortcuts,
                               tab='Mods',hidden=hidden,global_shortcuts={ord('c'):'@clear',ord('C'):'@clear'})
            if chosen is None or (isinstance(chosen,str) and chosen.startswith(('@tab','@backtab'))): return chosen
            if chosen=='@clear': marked.clear(); continue
            direct,name=chosen if isinstance(chosen,tuple) else (None,chosen)
            folder=folders.get(name)
            try:
                if name.casefold().endswith('_separator'):
                    if direct in (None,'@space'):
                        if name in collapsed: collapsed.remove(name)
                        else: collapsed.add(name)
                        cursor['collapsed']=sorted(collapsed)
                        # Filtering still reveals matching rows from collapsed groups.
                        cursor['query']=''
                    else: raise Problem('Separator is read-only. Space expands or collapses it.')
                    continue
                if folder is None: raise Problem('Missing mod: this entry is read-only.')
                if direct=='@mark':
                    if name in marked: marked.remove(name)
                    else: marked.add(name)
                    continue
                targets=[n for _,n,_ in rows if n in marked] if marked and direct in ('@move','@disable','@enable','@remove') else [name]
                if direct=='@move':
                    before=priority_entries(raw); names=[n for n,_ in before]
                    if any(n not in names for n in targets): raise Problem('Enable unlisted mods before moving them.')
                    labels={n:f'[{"x" if s=="+" else " "}] {n}' for n,s in before}
                    moved=self.move_group(names,set(targets)) if len(targets)>1 else self.move_order('Move mod priority',names,targets[0],labels)
                    if moved is not None and moved!=names:
                        reorder_mods(root,p,before,moved); self.notice='Mod priority saved.'
                    continue
                enabled=ml.get(name)=='+'
                action={'@space':'toggle','@disable':'disable','@enable':'enable','@remove':'remove','@info':'info'}.get(direct)
                if action is None:
                    action=self.choose(folder.name,[('Inspect files and masters','info'),('Disable in this profile' if enabled else 'Enable in this profile','toggle'),('Enable selected plugins','enable'),('Remove mod from instance (recoverable)','remove')],search=False)
                if action is None: continue
                if action=='info':
                    out=[]
                    for f in plugins(folder).values():
                        try: out.append(f.name+'\n  Masters: '+(', '.join(header(f)[1]) or '(none)'))
                        except Problem as e: out.append(str(e))
                    self.message(folder.name,'\n'.join(out) or 'No ESM/ESP plugins in root; likely asset or script-only mod.')
                    continue
                if action=='toggle': action='disable' if enabled else 'enable'
                if action=='disable': targets=[n for n in targets if ml.get(n)=='+']
                if not targets: continue
                # Plan explicit plugin selections first, then confirm a single operation.
                plans=[]
                for n in targets:
                    selected=self.select_plugins(folders[n]) if action=='enable' else []
                    if selected is None: break
                    plans.append((n,selected))
                if len(plans)!=len(targets): continue
                details='\n'.join(n+(' | '+(', '.join(sel) or 'No plugins') if action=='enable' else '') for n,sel in plans)
                if action=='remove': details+='\nRecoverable uninstall; refuses mods enabled in another profile.'
                if len(plans)>1: details+='\nEach mod has its own transaction; failures do not undo earlier changes.'
                if not self.confirm(f'{action.capitalize()} {len(plans)} mod(s)?',f'{p.name}\n{details}',default_accept=action!='remove'): continue
                failures=[]; done=0
                # Disable/remove higher-priority entries first; enable in saved order.
                for n,selected in (reversed(plans) if action in ('disable','remove') else plans):
                    try:
                        if action=='remove': remove_mod(root,p,folders[n])
                        else: apply_mod(root,p,folders[n],action=='enable',selected)
                        done+=1; marked.discard(n)
                    except (Problem,OSError,ValueError) as e: failures.append(f'{n}: {e}')
                if failures: self.message('Mod action summary',f'{done} completed.\n'+'\n'.join(failures))
                else: self.notice=f'{done} mod(s) '+{'enable':'enabled','disable':'disabled','remove':'uninstalled'}[action]+'.'
            except (Problem,OSError,ValueError,subprocess.CalledProcessError,zipfile.BadZipFile) as e: self.message('Action refused / failed',str(e))
    def profile_menu(self,root,p):
        cursor={}
        while True:
            state=mod_states(read(p/'modlist.txt')); count=sum(x=='+' for x in state.values())
            action=self.choose(f'{root.name} / {p.name}',[
                (f'Manage mods, plugins & downloads ({count} enabled)','manage'),('Batch Nexus download / install','download'),('Install downloaded archive','install'),('Create Steam library entry','steam'),('Audit active plugin dependencies','audit'),('Duplicate profile (configuration only)','clone'),('Undo last TUI transaction in this instance','undo')],f'{len(active(read(p/"plugins.txt")))} active plugins',search=False,state=cursor)
            if action is None: return
            try:
                if action=='manage': self.manage(root,p)
                elif action=='download': self.download(root,p)
                elif action=='install': self.install(root,p)
                elif action=='steam': self.steam_menu(root,p)
                elif action=='audit':
                    old=load_profile(p); found=sorted(issues(root,old['modlist.txt'],old['plugins.txt']))
                    self.message('Master dependency audit','\n'.join(found) if found else 'No missing active masters, missing plugin files or master-order problems detected.\nThis is not a record-level conflict check.')
                elif action=='clone':
                    name=self.ask('New profile name')
                    if name and self.confirm('Duplicate profile?', 'Copy profile configuration and INI files; do not copy saves. Original remains unchanged.',default_accept=True):
                        self.message('Profile',str(clone_profile(root,p,name)))
                elif action=='undo' and self.confirm('Undo latest change?',f'Undo most recent completed TUI action for {root.name}, even if it targeted a different profile. Refuses if the affected configuration was modified afterward.'):
                    self.message('Rollback',rollback(root))
            except (Problem,OSError,ValueError,subprocess.CalledProcessError,zipfile.BadZipFile) as e: self.message('Action refused / failed',str(e))
    def secret(self,label):
        value=''; curses.curs_set(1)
        try:
            while True:
                self.frame(label,'Input hidden; Enter to validate, Esc to cancel.')
                self.line(4,1,'*'*min(len(value),max(1,self.s.getmaxyx()[1]-3))); self.s.refresh()
                k=self.s.get_wch()
                if k=='\x1b': return None
                if k in ('\n','\r') or k==curses.KEY_ENTER: return value.strip()
                if k in ('\b','\x7f',curses.KEY_BACKSPACE): value=value[:-1]
                elif isinstance(k,str) and k.isprintable(): value+=k
        finally: curses.curs_set(0)
    def settings_menu(self):
        cursor={}
        while True:
            a=self.choose('Settings',[('Set or refresh Nexus API key','key'),('Validate Nexus account','validate'),('Remove stored key','remove')],search=False,state=cursor)
            if a is None: return
            try:
                if a=='key':
                    k=self.secret('Personal Nexus API key')
                    if k: self.message('Nexus', 'Validated. Premium: '+str(bool(nexus.set_key(k).get('is_premium'))))
                elif a=='validate': self.message('Nexus','Validated. Premium: '+str(bool(nexus.validate().get('is_premium'))))
                elif self.confirm('Remove stored credential?','Removes the MO2 TUI key only. Any legacy downloader key is separate.'):
                    nexus.key_path().unlink(missing_ok=True)
            except (ValueError,OSError) as e: self.message('Settings',str(e))
    def game_data_menu(self,game):
        import textwrap
        candidates=settings.steam_game_data(game)
        if not candidates:
            return self.ask('No Steam install detected; enter game Data directory')
        at=0
        while True:
            h,w=self.s.getmaxyx()
            self.frame('Steam game installation detected',settings.GAMES[game][0])
            self.line(3,1,f'Installation {at+1} of {len(candidates)}')
            path=str(candidates[at])
            for i,row in enumerate(textwrap.wrap(path,width=max(1,w-4),break_on_hyphens=False)):
                self.line(5+i,2,row,self.style('success'))
            self.line(h-3,1,'Space/Enter: accept | Ctrl+E / E: custom path',self.style('accent'))
            self.line(h-2,1,'Up/Down: switch installation | Esc: cancel',curses.A_DIM)
            self.s.refresh(); key=self.s.getch()
            if key==27: return None
            if key in (10,13,32,curses.KEY_ENTER,curses.KEY_RIGHT): return path
            if key in (curses.KEY_UP,ord('k')): at=(at-1)%len(candidates)
            elif key in (curses.KEY_DOWN,ord('j')): at=(at+1)%len(candidates)
            elif key in (5,ord('e'),ord('E')):
                custom=self.ask('Custom game Data directory (contains base ESM)',path)
                if custom: return custom
    def directory_browser(self,discover=False,start=None):
        """Browse directories only; Space returns exactly one selected path."""
        current=Path.home() if start is None else Path(start).expanduser()
        current=current.absolute()
        show_hidden=False; cursor={}
        while True:
            try:
                children=settings.directory_children(current,show_hidden)
            except OSError as e:
                self.message('Cannot open directory',str(e))
                return None
            items=[('...  (parent directory)','@parent')] if current.parent!=current else []
            items.append(('.  (select this directory)','@current'))
            for child in children:
                label=child.name+'/'
                if settings.is_mo2_directory(child): label+='  [MO2]'
                items.append((label,child))
            title='Choose directory to discover instances' if discover else 'Choose MO2 instance directory'
            selected=self.choose(title,items,str(current),search=False,state=cursor,space_action=True,
                                 directory=True,global_shortcuts={ord('h'):'@hidden',ord('H'):'@hidden'})
            if selected is None: return None
            if selected=='@hidden':
                show_hidden=not show_hidden
                continue
            commit=isinstance(selected,tuple) and selected[0]=='@space'
            target=selected[1] if commit else selected
            if target=='@parent':
                if not commit and current.parent!=current:
                    previous=current; current=current.parent; cursor={'value':previous}
                continue
            if target=='@current':
                if not commit: continue
                target=current
            if not isinstance(target,Path): continue
            if commit:
                if not target.is_dir():
                    self.message('Directory unavailable','The selected directory no longer exists.')
                    continue
                if not discover and not settings.is_mo2_directory(target):
                    self.message('Not an MO2 instance','Select a folder containing mods, profiles and a usable MO2 profile.')
                    continue
                try: return target.resolve()
                except (OSError,RuntimeError) as e:
                    self.message('Cannot select directory',str(e))
                    continue
            try:
                # Check access before leaving the current directory.
                settings.directory_children(target,show_hidden)
            except OSError as e:
                self.message('Cannot open directory',str(e))
                continue
            current=target; cursor={}
    def register_menu(self,discover=False):
        base=self.directory_browser(discover=discover)
        if base is None: return
        if discover:
            candidates=settings.discover(base)
            if not candidates:
                self.message('No MO2 instances found','Choose a different parent directory.')
                return
            root=self.choose('Discovered instances',[(str(p),p) for p in candidates])
        else:
            root=base
        if root is None: return
        game=self.choose('Game',[(v[0],k) for k,v in settings.GAMES.items()],search=False)
        if game is None: return
        data=self.game_data_menu(game)
        if data: self.message('Registered',str(settings.register(root,game,data)))
    def steam_menu(self,root=None,p=None):
        live=steam.steam_running()
        target=None
        if not live:
            accounts=[]
            for r in settings.steam_roots():
                for directory in sorted((r/'userdata').glob('*/config')):
                    if directory.parent.name.isdigit(): accounts.append((str(directory),directory/'shortcuts.vdf'))
            custom='@custom'
            target=self.choose('Steam account config',accounts+[('Enter custom Steam account config directory',custom)])
            if target is None: return
            if target==custom:
                value=self.ask('Steam userdata account config directory')
                if not value: return
                target=Path(value).expanduser()/'shortcuts.vdf'
        default_name=steam.suggested_name(root) if root is not None else ''
        exe=steam.instance_executable(root) if root is not None else None
        if exe is not None:
            launcher=str(exe)
        else:
            launcher=self.ask('Enter path to ModOrganizer.exe or existing Linux launcher')
        if not launcher: return
        label=f'Steam library name (Enter for {default_name})' if default_name else 'Steam library display name'
        name=self.ask(label)
        if name is None: return
        name=name or default_name
        if not name: return
        windows=Path(launcher).suffix.casefold()=='.exe'
        args=''
        if not windows:
            args=self.ask('Optional launcher arguments')
            if args is None: return
        context=f'Instance: {root.name}\n' if root is not None else ''
        advice=('\nIn Steam, select Properties > Compatibility and force the Proton version used by this instance. '
                'If needed, configure its existing prefix before launching. MO2 opens its configured profile.') if windows else ''
        if live:
            if args: self.message('Live shortcut import','Custom arguments must be set in Steam after import.'); return
            if self.confirm('Add to running Steam?',f'{context}Name: {name}\nTarget: {launcher}\nAdds to the currently signed-in Steam account. Check the library afterward.'+advice,default_accept=True):
                descriptor=steam.create_live(name,launcher)
                self.message('Import requested',f'Steam received the import request for {name}.\nCheck your library before retrying. The client does not return an AppID or confirm creation.\nImport descriptor: {descriptor}'+advice)
        elif self.confirm('Create non-Steam shortcut?',f'{context}Name: {name}\nTarget: {launcher}\n{args}\n{target}\nSteam is closed.'+advice,default_accept=True):
            appid,b=steam.create(target,name,launcher,args)
            self.message('Shortcut created',f'ID: {appid}\nBackup: {b}\nRestart Steam to see entry.'+advice)
    def run(self):
        global GAME,DOMAIN
        cursor={}
        last_instance=settings.load_ui_state().get('last_instance')
        if isinstance(last_instance,str): cursor['value']=('instance',last_instance)
        while True:
            try:
                records=settings.load()
                items=[(f"Open {Path(p).name}  |  {settings.GAMES[v['game']][0]}",('instance',p)) for p,v in records.items()]
                items.extend([('Register existing MO2 instance','register'),('Discover instances','discover'),
                              ('Unregister instance (keeps files)','unregister'),('Create Steam library shortcut','steam'),
                              ('Settings / Nexus authentication','settings'),('Exit','exit')])
                a=self.choose('Instances & tools',items,'Choose an instance to manage its profiles.',search=False,state=cursor)
                if a in (None,'exit'): return
                if a=='settings': self.settings_menu(); continue
                if a in ('register','discover'): self.register_menu(a=='discover'); continue
                if a=='steam': self.steam_menu(); continue
                if a=='unregister':
                    root=self.choose('Unregister instance',[(str(p),Path(p)) for p in records])
                    if root is not None and self.confirm('Unregister?',str(root)): settings.unregister(root)
                    continue
                if not isinstance(a,tuple) or a[0]!='instance': continue
                root=Path(a[1]); record=records[str(root)]
                settings.save_ui_state('last_instance',str(root))
                GAME=Path(record['data']); DOMAIN='newvegas' if record['game']=='ttw' else record['game']
                profile_cursor={}; available=profiles(root)
                last=record.get('last_profile')
                if len(available)==1:
                    settings.remember_profile(root,available[0])
                    self.profile_menu(root,available[0])
                    continue
                while True:
                    available=settings.preferred_profiles(profiles(root),last)
                    items=[(x.name+('  (last used)' if x.name==last else ''),x) for x in available]
                    p=self.choose('Select profile',items,root.name,state=profile_cursor)
                    if p is None: break
                    settings.remember_profile(root,p)
                    last=p.name
                    profile_cursor.update(value=p,query='',at=0,top=0)
                    self.profile_menu(root,p)
            except (Problem,OSError,ValueError,KeyError,subprocess.CalledProcessError,zipfile.BadZipFile) as e: self.message('Action failed',str(e))

def main():
    if len(sys.argv)>1 and sys.argv[1] in ('--help','-h'):
        print('mo2-tui: interactive Fallout 3 / New Vegas / TTW / Oblivion MO2 companion. Run in a terminal with a TTY.'); return
    if not sys.stdin.isatty(): sys.exit('Run mo2-tui in a terminal (SSH: ssh -t ...).')
    try: curses.wrapper(lambda s:UI(s).run())
    except KeyboardInterrupt: pass
