import tempfile, struct, zipfile, unittest
from pathlib import Path
from unittest.mock import patch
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


    def test_mo2_mod_priority_reorder_and_undo(self):
        with tempfile.TemporaryDirectory() as t, patch.object(m,'require_closed'):
            root=Path(t); p=root/'profiles/Default'; p.mkdir(parents=True)
            for name in ('Alpha','Beta','Section_separator','Unlisted'):
                (root/'mods'/name).mkdir(parents=True)
            old=b'\xef\xbb\xbf# modlist\r\n+Beta\r\n-Section_separator\r\n-Alpha\r\n'
            (p/'modlist.txt').write_bytes(old)
            (p/'plugins.txt').write_text('# plugins\n')
            (p/'loadorder.txt').write_text('# loadorder\n')
            before=m.priority_entries(m.read(p/'modlist.txt'))
            self.assertEqual(before,[('Alpha','-'),('Section_separator','-'),('Beta','+')])
            self.assertEqual([name for _,name,_ in m.priority_rows(root,m.read(p/'modlist.txt'))],
                             ['Alpha','Section_separator','Beta','Unlisted'])
            m.reorder_mods(root,p,before,['Beta','Alpha','Section_separator'])
            self.assertEqual(m.priority_entries(m.read(p/'modlist.txt')),
                             [('Beta','+'),('Alpha','-'),('Section_separator','-')])
            self.assertEqual((p/'modlist.txt').read_bytes(),b'\xef\xbb\xbf# modlist\r\n-Section_separator\r\n-Alpha\r\n+Beta\r\n')
            with self.assertRaises(m.Problem):
                m.reorder_mods(root,p,before,['Alpha','Beta','Section_separator'])
            m.rollback(root)
            self.assertEqual((p/'modlist.txt').read_bytes(),old)
    def test_plugin_load_order_reorder_and_dependency_guard(self):
        with tempfile.TemporaryDirectory() as t, patch.object(m,'require_closed'):
            root=Path(t); p=root/'profiles/Default'; p.mkdir(parents=True)
            data=root/'Data'; data.mkdir(); (root/'mods').mkdir()
            make_plugin(data/'FalloutNV.esm',flag=1)
            make_plugin(data/'First.esp',['FalloutNV.esm'])
            make_plugin(data/'Dependent.esp',['First.esp'])
            make_plugin(data/'Independent.esp',['FalloutNV.esm'])
            make_plugin(data/'Disabled.esp')
            make_plugin(data/'Extra.esm',['FalloutNV.esm'],flag=1)
            order=['FalloutNV.esm','Extra.esm','First.esp','Dependent.esp','Independent.esp']
            (p/'modlist.txt').write_text('# mods\n')
            original_plugins='# plugins\n'+'\n'.join('*'+n for n in order[:3])+'\nDisabled.esp\n'+'\n'.join('*'+n for n in order[3:])+'\n'
            original_load='# order\n'+'\n'.join(order[:3])+'\nDisabled.esp\n'+'\n'.join(order[3:])+'\n'
            (p/'plugins.txt').write_text(original_plugins)
            (p/'loadorder.txt').write_text(original_load)
            with patch.object(m,'GAME',data):
                self.assertEqual(m.active_plugin_order(m.load_profile(p)),order)
                with self.assertRaises(m.Problem):
                    m.reorder_plugins(root,p,order,[order[0],order[1],order[3],order[2],order[4]])
                with self.assertRaises(m.Problem):
                    m.reorder_plugins(root,p,order,[order[0],order[2],order[1],order[3],order[4]])
                with self.assertRaises(m.Problem):
                    m.reorder_plugins(root,p,order,[order[1],order[0],*order[2:]])
                new=order[:3]+[order[4],order[3]]
                m.reorder_plugins(root,p,order,new)
                self.assertEqual(m.active_plugin_order(m.load_profile(p)),new)
                self.assertEqual(m.active(m.read(p/'plugins.txt')),new)
                self.assertEqual(m.read(p/'loadorder.txt')[4],'Disabled.esp')
                self.assertEqual(m.read(p/'plugins.txt')[4],'Disabled.esp')
                m.rollback(root)
                self.assertEqual((p/'plugins.txt').read_text(),original_plugins)
                self.assertEqual((p/'loadorder.txt').read_text(),original_load)


    def test_oblivion_plugin_header_and_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(m,'DOMAIN','oblivion'), patch.object(m,'require_closed'):
            root=Path(tmp); p=root/'profiles/Default'; p.mkdir(parents=True)
            data=root/'Data'; data.mkdir(); (root/'mods').mkdir()
            def tes4(path,masters=(),flag=0):
                sub=b'HEDR'+struct.pack('<H',12)+struct.pack('<fII',1.0,0,0)
                for name in masters:
                    payload=name.encode()+b'\0'
                    sub+=b'MAST'+struct.pack('<H',len(payload))+payload+b'DATA'+struct.pack('<H',8)+b'\0'*8
                path.write_bytes(b'TES4'+struct.pack('<II',len(sub),flag)+b'\0'*8+sub)
            tes4(data/'Oblivion.esm',flag=1)
            (p/'modlist.txt').write_text('# mods\n')
            (p/'plugins.txt').write_text('Oblivion.esm\n')
            (p/'loadorder.txt').write_text('Oblivion.esm\n')
            stage=root/'stage'; stage.mkdir(); tes4(stage/'Example.esp',['Oblivion.esm'])
            self.assertEqual(m.header(stage/'Example.esp'),(False,['Oblivion.esm']))
            self.assertEqual(m.header(data/'Oblivion.esm'),(True,[]))
            with patch.object(m,'GAME',data):
                m.apply_mod(root,p,root/'mods/Example',True,['Example.esp'],stage)
                self.assertEqual(m.active_plugin_order(m.load_profile(p)),['Oblivion.esm','Example.esp'])
                self.assertFalse(m.issues(root,m.read(p/'modlist.txt'),m.read(p/'plugins.txt')))
                order=['Oblivion.esm','Example.esp']
                with self.assertRaises(m.Problem):
                    m.reorder_plugins(root,p,order,order[::-1])
                m.apply_mod(root,p,root/'mods/Example',False)
                self.assertEqual(m.active_plugin_order(m.load_profile(p)),['Oblivion.esm'])
                m.rollback(root)
                self.assertEqual(m.active_plugin_order(m.load_profile(p)),order)
    def test_oblivion_obse_data_archive_and_root_refusal(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(m,'DOMAIN','oblivion'):
            root=Path(tmp)
            z=root/'plugin.zip'; dest=root/'stage'; dest.mkdir()
            with zipfile.ZipFile(z,'w') as f: f.writestr('Data/OBSE/Plugins/Test.dll',b'data')
            self.assertEqual(m.extract(z,dest),dest/'Data')
            bad=root/'root.zip'; other=root/'stage2'; other.mkdir()
            with zipfile.ZipFile(bad,'w') as f: f.writestr('obse_loader.exe',b'exe')
            with self.assertRaises(m.Problem): m.extract(bad,other)
