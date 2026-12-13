import tempfile, unittest, struct, os
from pathlib import Path
from unittest.mock import patch, Mock
from mo2_tui import settings, nexus, steam, core

class IntegrationTests(unittest.TestCase):
    def test_registry_games(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            with patch.object(settings,'CONFIG',root/'config'):
                for game in settings.GAMES:
                    r=root/game; (r/'mods').mkdir(parents=True); p=r/'profiles/Default'; p.mkdir(parents=True)
                    for n in core.CONFIGS: (p/n).touch()
                    data=r/'Data'; data.mkdir(); (data/settings.GAMES[game][2]).touch()
                    self.assertEqual(settings.register(r,game,data),r)
                self.assertEqual(len(settings.load()),3)
                settings.unregister(root/'ttw'); self.assertEqual(len(settings.load()),2)
                self.assertEqual(len(settings.discover(root)),3)
    def test_nexus_key_refresh(self):
        with tempfile.TemporaryDirectory() as t, patch.object(settings,'CONFIG',Path(t)), patch.object(nexus,'validate',return_value={'is_premium':True}):
            nexus.set_key('dummy-first'); nexus.set_key('dummy-second')
            self.assertEqual(nexus.key(),'dummy-second')
            self.assertEqual(nexus.key_path().stat().st_mode & 0o777,0o600)
            with patch.object(nexus,'validate',side_effect=ValueError('invalid')):
                with self.assertRaises(ValueError): nexus.set_key('invalid')
            self.assertEqual(nexus.key(),'dummy-second')
    def test_steam_shortcut_preserves_existing(self):
        with tempfile.TemporaryDirectory() as t, patch.object(steam,'steam_closed'):
            r=Path(t); p=r/'shortcuts.vdf'; launcher=r/'launch.sh'; launcher.write_text('#!/bin/sh\n'); launcher.chmod(0o755)
            id1,b1=steam.create(p,'Test one',launcher); first=p.read_bytes()
            id2,b2=steam.create(p,'Test two',launcher,'--profile test')
            self.assertNotEqual(id1,id2); self.assertEqual(b2.read_bytes(),first)
            self.assertEqual(len(steam.parse(p.read_bytes())[0]),2)
            with self.assertRaises(ValueError): steam.create(p,'Test one',launcher)
            self.assertEqual(len(steam.parse(p.read_bytes())[0]),2)
    def test_clone(self):
        with tempfile.TemporaryDirectory() as t:
            r=Path(t); p=r/'profiles/Default'; p.mkdir(parents=True)
            for n in core.CONFIGS: (p/n).write_text('test\n')
            (p/'saves').mkdir(); (p/'saves/save.fos').touch()
            q=core.clone_profile(r,p,'New'); self.assertTrue((q/'plugins.txt').is_file()); self.assertFalse((q/'saves').exists())
    def test_invalid_vdf(self):
        with self.assertRaises(ValueError): steam.parse(b'invalid')
    def test_fo3_master(self):
        with tempfile.TemporaryDirectory() as t:
            r=Path(t); data=r/'Data'; data.mkdir(); f=data/'Fallout3.esm'; f.write_bytes(b'TES4'+struct.pack('<II',0,1)+b'\0'*12)
            with patch.object(core,'GAME',data):
                self.assertFalse(core.issues(r,[],['Fallout3.esm']))

    def test_steam_game_discovery(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            primary=root/'Steam'; secondary=root/'Other Library'; legacy=root/'Legacy'
            for lib in (primary,secondary,legacy): (lib/'steamapps').mkdir(parents=True)
            def install(lib,appid,name,master):
                apps=lib/'steamapps'; data=apps/'common'/name/'Data'
                data.mkdir(parents=True)
                (data/master).touch()
                (apps/f'appmanifest_{appid}.acf').write_text(
                    f'"AppState" {{ "appid" "{appid}" "installdir" "{name}" }}')
                return data
            nv=install(secondary,22380,'Fallout New Vegas','FalloutNV.esm')
            fo3=install(legacy,22370,'Fallout 3 goty','Fallout3.esm')
            bad=install(primary,22380,'Broken Install','NotFallout.esm')
            (primary/'steamapps/libraryfolders.vdf').write_text(
                f'"libraryfolders" {{ // comment\n "0" {{ "path" "{primary}" }} '
                f'"1" {{ "path" "{secondary}" "apps" {{ "22380" "1" }} }} '
                f'"2" "{legacy}" "3" {{ "path" "{secondary}" }} }}')
            self.assertEqual(settings.steam_game_data('newvegas',[primary]),[nv])
            self.assertEqual(settings.steam_game_data('ttw',[primary]),[nv])
            self.assertEqual(settings.steam_game_data('fallout3',[primary]),[fo3])
            (bad/'FalloutNV.esm').touch()
            self.assertEqual(settings.steam_game_data('newvegas',[primary]),[bad,nv])
            (primary/'steamapps/libraryfolders.vdf').write_text('"broken" {')
            self.assertEqual(settings.steam_game_data('newvegas',[primary]),[bad])
            self.assertEqual(settings.steam_game_data('fallout3',[primary]),[])
    def test_steam_data_path_selection(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock(); ui.ask=Mock()
        first=Path('/steam/first/Data'); second=Path('/steam/second/Data')
        with patch.object(settings,'steam_game_data',return_value=[first,second]):
            ui.s.getch.side_effect=[core.curses.KEY_DOWN,10]
            self.assertEqual(ui.game_data_menu('newvegas'),str(second))
            ui.s.getch.side_effect=[5]
            ui.ask.return_value='/custom/Data'
            self.assertEqual(ui.game_data_menu('newvegas'),'/custom/Data')
            ui.ask.assert_called_with('Custom game Data directory (contains base ESM)',str(first))
            ui.s.getch.side_effect=[ord('e'),27]; ui.ask.return_value=None
            self.assertIsNone(ui.game_data_menu('newvegas'))
        with patch.object(settings,'steam_game_data',return_value=[]):
            ui.ask.return_value='/manual/Data'
            self.assertEqual(ui.game_data_menu('ttw'),'/manual/Data')
