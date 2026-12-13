import tempfile, struct, zipfile, unittest
from pathlib import Path
from mo2_tui import core as m

def make_plugin(p,masters=(),flag=0):
    data=b''.join(b'MAST'+struct.pack('<H',len(x)+1)+x.encode()+b'\0' for x in masters)
    p.write_bytes(b'TES4'+struct.pack('<II',len(data),flag)+b'\0'*12+data)

class CoreTests(unittest.TestCase):
    def test_lifecycle(self):
        with tempfile.TemporaryDirectory() as t:
            t=Path(t); r=t/'instance'; p=r/'profiles/Extended'; other=r/'profiles/Other'; m.GAME=t/'Data'; m.GAME.mkdir(); make_plugin(m.GAME/'FalloutNV.esm',flag=1)
            for q in (p,other):
                q.mkdir(parents=True); (q/'modlist.txt').write_text('# mods\n'); (q/'plugins.txt').write_text('# plugins\nFalloutNV.esm\n'); (q/'loadorder.txt').write_text('FalloutNV.esm\n')
            (r/'mods').mkdir(); (r/'downloads').mkdir()
            stage=r/'stage'; stage.mkdir(); make_plugin(stage/'Test.esp',['FalloutNV.esm'])
            print('install:',m.apply_mod(r,p,r/'mods/Test',True,['Test.esp'],stage)); assert 'Test.esp' in m.active(m.read(p/'plugins.txt')); assert (r/'mods/Test/Test.esp').exists(); assert not m.issues(r,m.read(p/'modlist.txt'),m.read(p/'plugins.txt'))
            print('disable:',m.apply_mod(r,p,r/'mods/Test',False)); assert 'Test.esp' not in m.active(m.read(p/'plugins.txt'))
            print('undo:',m.rollback(r)); assert 'Test.esp' in m.active(m.read(p/'plugins.txt'))
            dependent=r/'mods/Dependent'; dependent.mkdir(); make_plugin(dependent/'Dependent.esp',['Test.esp']); m.apply_mod(r,p,dependent,True,['Dependent.esp'])
            try: m.apply_mod(r,p,r/'mods/Test',False); raise AssertionError('should refuse')
            except m.Problem as e: print('dependency refusal:',e)
            m.apply_mod(r,p,dependent,False)
            m.apply_mod(r,other,r/'mods/Test',True,['Test.esp'])
            try: m.remove_mod(r,p,r/'mods/Test'); raise AssertionError('should refuse')
            except m.Problem as e: print('cross-profile refusal:',e)
            m.apply_mod(r,other,r/'mods/Test',False)
            print('remove:',m.remove_mod(r,p,r/'mods/Test')); assert not (r/'mods/Test').exists()
            print('restore:',m.rollback(r)); assert (r/'mods/Test/Test.esp').exists()
            z=r/'downloads/test.zip'; st=r/'extract'; st.mkdir()
            with zipfile.ZipFile(z,'w') as f: f.writestr('Data/Test.esp',b'x')
            assert m.extract(z,st)==st/'Data'
            with zipfile.ZipFile(z,'w') as f: f.writestr('../bad',b'x')
            try: m.extract(z,st); raise AssertionError('should refuse')
            except m.Problem: print('unsafe archive refused')
            print('PASS')
