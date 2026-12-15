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
                self.assertEqual(len(settings.load()),len(settings.GAMES))
                settings.unregister(root/'ttw'); self.assertEqual(len(settings.load()),len(settings.GAMES)-1)
                self.assertEqual(len(settings.discover(root)),len(settings.GAMES))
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

    def test_nexus_batch_parsing(self):
        self.assertEqual(nexus.parse_batch(
            '73438, https://www.nexusmods.com/newvegas/mods/74052?tab=files\n'
            '73438; https://nexusmods.com/newvegas/mods/73946?tab=files&file_id=123',
            'newvegas'),[(73438,None),(74052,None),(73946,123)])
        self.assertEqual(nexus.parse_batch('1 2 1','fallout3'),[(1,None),(2,None)])
        for invalid in ('0','https://example.com/newvegas/mods/1',
                        'https://www.nexusmods.com/fallout3/mods/1',
                        'https://www.nexusmods.com/newvegas/mods/1?file_id=0'):
            with self.assertRaises(ValueError): nexus.parse_batch(invalid,'newvegas')
    def test_nexus_batch_selection(self):
        ui=object.__new__(core.UI); ui.choose=Mock()
        main={'file_id':1,'category_name':'MAIN','name':'Main'}
        patch_file={'file_id':2,'category_name':'OPTIONAL','name':'Patch'}
        ui.choose.side_effect=[2,'@apply']
        self.assertEqual(ui.select_nexus_files(42,[main,patch_file]),[main,patch_file])
        self.assertEqual(ui.select_nexus_files(42,[main,patch_file],2),[patch_file])
        self.assertEqual(nexus.default_files([main,dict(main,file_id=3)]),set())
        with self.assertRaises(core.Problem): ui.select_nexus_files(42,[main],2)
    def test_nexus_batch_download_install(self):
        ui=object.__new__(core.UI)
        ui.s=Mock(); ui.frame=Mock(); ui.message=Mock()
        ui.batch_input=Mock(return_value='1 2 1 3')
        ui.choose=Mock(return_value='install'); ui.confirm=Mock(return_value=True)
        ui.select_nexus_files=Mock(side_effect=lambda mod,records,exact:records)
        ui.install_archive=Mock(return_value='Saved')
        def record(domain,mod):
            return [{'file_id':mod,'category_name':'MAIN','file_name':f'{mod}.zip'}]
        with tempfile.TemporaryDirectory() as t:
            root=Path(t); profile=root/'profiles/Default'
            with patch.object(core,'DOMAIN','newvegas'), patch.object(core,'require_closed'), \
                 patch.object(nexus,'files',side_effect=record), \
                 patch.object(nexus,'download',side_effect=['Downloaded 1.zip',ValueError('failed'),'Already downloaded: 3.zip']) as download:
                ui.download(root,profile)
                self.assertEqual(download.call_count,3)
                self.assertEqual([c.args[2].name for c in ui.install_archive.call_args_list],['1.zip','3.zip'])
                self.assertIn('download failed',ui.message.call_args.args[1])
                self.assertIn('installed and enabled',ui.message.call_args.args[1])

    def test_menu_space_filter_and_cursor(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock(); state={}
        items=[('Alpha',1),('Beta',2),('Gamma',3)]
        ui.s.get_wch.side_effect=[core.curses.KEY_DOWN,' ']
        self.assertEqual(ui.choose('Mods',items,state=state),2)
        ui.s.get_wch.side_effect=[' ']
        self.assertEqual(ui.choose('Mods',[('Alpha',1),('Beta enabled',2),('Gamma',3)],state=state,space_action=True),('@space',2))
        ui.s.get_wch.side_effect=['/','g','a','m','\n',' ']
        self.assertEqual(ui.choose('Mods',items,state=state),3)
        self.assertEqual(state['query'],'gam')
        ui.s.get_wch.side_effect=['\x15',core.curses.KEY_DOWN,' ']
        self.assertEqual(ui.choose('Mods',items,state=state),2)
        ui.s.get_wch.side_effect=[core.curses.KEY_LEFT]
        self.assertIsNone(ui.choose('Mods',items,state=state))
    def test_multiselect_space_keeps_highlight(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock()
        records=[{'file_id':1,'category_name':'MAIN','name':'Main'},
                 {'file_id':2,'category_name':'OPTIONAL','name':'Patch'},
                 {'file_id':3,'category_name':'OPTIONAL','name':'Extra'}]
        ui.s.get_wch.side_effect=[core.curses.KEY_DOWN,' ',core.curses.KEY_DOWN,' ','\n']
        self.assertEqual(ui.select_nexus_files(7,records),records)
    def test_confirmation_single_screen(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock()
        ui.s.getch.side_effect=[32]
        self.assertFalse(ui.confirm('Remove?','Details'))
        ui.s.getch.side_effect=[core.curses.KEY_RIGHT,32]
        self.assertTrue(ui.confirm('Install?','Details'))
        ui.s.getch.side_effect=[ord('y')]
        self.assertTrue(ui.confirm('Install?','Details'))
        ui.s.getch.side_effect=[27]
        self.assertFalse(ui.confirm('Install?','Details'))
    def test_main_menu_opens_single_profile_directly(self):
        ui=object.__new__(core.UI); ui.choose=Mock(); ui.profile_menu=Mock()
        root=Path('/tmp/viva'); profile=root/'profiles/Default'
        records={str(root):{'game':'newvegas','data':'/tmp/Data'}}
        ui.choose.side_effect=[('instance',str(root)),'exit']
        with patch.object(settings,'load',return_value=records), patch.object(core,'profiles',return_value=[profile]), patch.object(core,'GAME',None), patch.object(core,'DOMAIN','newvegas'), patch.object(settings,'load_ui_state',return_value={}), patch.object(settings,'save_ui_state'):
            ui.run()
        ui.profile_menu.assert_called_once_with(root,profile)
        self.assertEqual(ui.choose.call_count,2)

    def test_terminal_color_roles(self):
        ui=object.__new__(core.UI)
        self.assertEqual(ui.item_role('[ON] Test mod'),'success')
        self.assertEqual(ui.item_role('[off] Test mod'),'muted')
        self.assertEqual(ui.item_role('[x] MAIN | File'),'success')
        self.assertEqual(ui.item_role('Remove mod from instance'),'warning')
        self.assertEqual(ui.result_role('Mod 42: download failed (HTTP 401)'),'error')
        self.assertEqual(ui.result_role('Example.zip: installed and enabled'),'success')
        self.assertEqual(ui.result_role('Example.zip: installation skipped'),'warning')
        ui.palette={'success':256}
        self.assertEqual(ui.style('success',core.curses.A_BOLD),256|core.curses.A_BOLD)
        self.assertEqual(ui.style('error',core.curses.A_REVERSE),core.curses.A_REVERSE)
    def test_terminal_palette_fallback(self):
        with patch.dict(os.environ,{'NO_COLOR':'1'}), patch.object(core.curses,'has_colors') as has_colors:
            self.assertEqual(core.UI.init_palette(),{})
            has_colors.assert_not_called()
        with patch.dict(os.environ,{},clear=True), patch.object(core.curses,'has_colors',return_value=False):
            self.assertEqual(core.UI.init_palette(),{})
        with patch.dict(os.environ,{},clear=True), patch.object(core.curses,'has_colors',return_value=True), \
             patch.object(core.curses,'start_color'), patch.object(core.curses,'use_default_colors',side_effect=core.curses.error):
            self.assertEqual(core.UI.init_palette(),{})
        with patch.dict(os.environ,{},clear=True), patch.object(core.curses,'has_colors',return_value=True), \
             patch.object(core.curses,'start_color'), patch.object(core.curses,'use_default_colors'), \
             patch.object(core.curses,'COLORS',8,create=True), patch.object(core.curses,'COLOR_PAIRS',8,create=True), \
             patch.object(core.curses,'init_pair') as init, patch.object(core.curses,'color_pair',side_effect=lambda n:n*256):
            palette=core.UI.init_palette()
            self.assertEqual(palette['accent'],256)
            self.assertEqual(palette['success'],512)
            self.assertEqual(palette['error'],1024)
            init.assert_any_call(2,core.curses.COLOR_GREEN,-1)

    def test_remember_profile_per_instance(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            root=base/'viva'; other=base/'ttw'
            def make_profile(instance,name):
                p=instance/'profiles'/name
                p.mkdir(parents=True)
                for n in ('modlist.txt','plugins.txt','loadorder.txt'): (p/n).touch()
                return p
            first=make_profile(root,'Default')
            last=make_profile(root,'Viva New Vegas Extended')
            outside=make_profile(other,'Default')
            with patch.object(settings,'CONFIG',base/'config'):
                settings.write_private(settings.CONFIG/'instances.json',json.dumps({
                    str(root):{'game':'newvegas','data':'/game/Data'},
                    str(other):{'game':'ttw','data':'/game/Data'}
                }).encode())
                settings.remember_profile(root,last)
                settings.remember_profile(root,outside)
                record=settings.load()[str(root)]
                self.assertEqual(record['last_profile'],last.name)
                self.assertNotIn('last_profile',settings.load()[str(other)])
                self.assertEqual(settings.preferred_profiles([first,last],record['last_profile']),[last,first])
                self.assertEqual(settings.preferred_profiles([first],record['last_profile']),[first])
                self.assertEqual(settings.preferred_profiles([first,last]),[first,last])

    def test_move_mode_preview_and_cancel(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock()
        order=['Alpha','Beta','Gamma']
        ui.s.getch.side_effect=[core.curses.KEY_UP,ord('m')]
        self.assertEqual(ui.move_order('Move',order,'Beta'),['Beta','Alpha','Gamma'])
        ui.s.getch.side_effect=[core.curses.KEY_DOWN,27]
        self.assertIsNone(ui.move_order('Move',order,'Beta'))
        self.assertEqual(order,['Alpha','Beta','Gamma'])
    def test_mod_action_hotkeys(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock(); state={}
        keys={ord('m'):'@move',ord('d'):'@disable',ord('U'):'@remove'}
        items=[('[ON] Alpha','Alpha'),('[ON] Beta','Beta')]
        ui.s.get_wch.side_effect=[core.curses.KEY_DOWN,'m']
        self.assertEqual(ui.choose('Mods',items,state=state,space_action=True,shortcuts=keys),('@move','Beta'))
        ui.s.get_wch.side_effect=['d']
        self.assertEqual(ui.choose('Mods',items,state=state,space_action=True,shortcuts=keys),('@disable','Beta'))
        ui.s.get_wch.side_effect=['U']
        self.assertEqual(ui.choose('Mods',items,state=state,space_action=True,shortcuts=keys),('@remove','Beta'))

    def test_tab_switch_preserves_filter_and_focus(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock()
        mods=[('Casino first','a'),('Casino second','b'),('Other','c')]
        mod_state={}; plugin_state={}
        ui.s.get_wch.side_effect=['/','C','a','s', '\n',core.curses.KEY_DOWN,'\t']
        self.assertEqual(ui.choose('Mods',mods,state=mod_state,tab='Mods'),'@tab')
        self.assertEqual(mod_state['query'],'Cas')
        self.assertEqual(mod_state['value'],'b')
        ui.s.get_wch.side_effect=['\t']
        self.assertEqual(ui.choose('Plugins',[('First.esp','p')],state=plugin_state,tab='Plugins'),'@tab')
        self.assertEqual(plugin_state['value'],'p')
        ui.s.get_wch.side_effect=['\n']
        self.assertEqual(ui.choose('Mods',mods,state=mod_state,tab='Mods'),'b')
    def test_tab_switch_with_no_matches(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock(); state={'query':'missing','value':'a'}
        ui.s.get_wch.side_effect=['\t']
        self.assertEqual(ui.choose('Mods',[('Alpha','a')],state=state,tab='Mods'),'@tab')
        self.assertEqual(state['query'],'missing')
        self.assertNotIn('value',state)
    def test_combined_manager_reuses_tab_state(self):
        ui=object.__new__(core.UI)
        root=Path('/tmp/instance'); profile=root/'profiles/Default'
        ui.mod_menu=Mock(side_effect=['@tab',None])
        ui.plugin_menu=Mock(return_value='@tab')
        ui.download_menu=Mock(return_value='@tab')
        with patch.object(settings,'load_ui_state',return_value={}), patch.object(settings,'save_ui_state'):
            ui.manage(root,profile)
        first=ui.mod_menu.call_args_list[0].args[2]
        second=ui.mod_menu.call_args_list[1].args[2]
        self.assertIs(first,second)
        self.assertIsNot(first,ui.plugin_menu.call_args.args[2])
        self.assertEqual(ui.mod_menu.call_count,2)
        self.assertEqual(ui.plugin_menu.call_count,1)

    def test_routine_accept_and_escape(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock()
        ui.s.getch.side_effect=[10,27,10]
        self.assertTrue(ui.confirm('Install?','Details',default_accept=True))
        self.assertFalse(ui.confirm('Install?','Details',default_accept=True))
        self.assertFalse(ui.confirm('Uninstall?','Details'))

    def test_collapsed_sections_search_and_marking(self):
        rows=[('[000] --- Utilities ---','Utilities_separator',None),
              ('[ON] 001 First','First',Path('/tmp/First')),
              ('[off] 002 Second','Second',Path('/tmp/Second')),
              ('[003] --- Gameplay ---','Gameplay_separator',None),
              ('[ON] 004 Third','Third',Path('/tmp/Third'))]
        items,hidden=core.grouped_rows(rows,{'Utilities_separator'},{'Second'})
        self.assertEqual(hidden,{'First','Second'})
        self.assertEqual(items[0],('▶ Utilities (2)','Utilities_separator'))
        self.assertTrue(items[2][0].startswith('* [ ]'))
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock()
        ui.s.get_wch.side_effect=[core.curses.KEY_DOWN,'\n']
        self.assertEqual(ui.choose('Mods',items,hidden=hidden,tab='Mods'),'Gameplay_separator')
        ui.s.get_wch.side_effect=['/','S','e','c','\n','\n']
        self.assertEqual(ui.choose('Mods',items,hidden=hidden,tab='Mods'),'Second')

    def test_group_move_preserves_relative_order(self):
        original=['A','B','C','D','E']
        self.assertEqual(core.shift_group(original,{'B','D'},-1),['B','A','D','C','E'])
        self.assertEqual(core.shift_group(original,{'B','D'},1),['A','C','B','E','D'])
        self.assertEqual(original,['A','B','C','D','E'])
        self.assertEqual(core.shift_group(original,{'A','B'},-1),original)

    def test_download_queue_shortcut_works_without_archives(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock()
        ui.s.get_wch.side_effect=['n']
        self.assertEqual(ui.choose('Downloads',[],tab='Downloads',global_shortcuts={ord('n'):'@new'}),'@new')

    def test_manager_state_persists(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(settings,'CONFIG',Path(tmp)):
            ui=object.__new__(core.UI)
            root=Path(tmp)/'viva'; profile=root/'profiles/Extended'
            key='profile:'+str(profile)
            settings.save_ui_state(key,{'tab':'Mods','Mods':{'query':'casino','collapsed':['Utilities_separator']}})
            def mods_menu(root,p,state):
                self.assertEqual(state['query'],'casino')
                state.update(value='Casino',at=3,top=1)
                return '@tab'
            ui.mod_menu=Mock(side_effect=mods_menu)
            ui.plugin_menu=Mock(return_value='@tab')
            ui.download_menu=Mock(return_value=None)
            ui.manage(root,profile)
            saved=settings.load_ui_state()[key]
            self.assertEqual(saved['tab'],'Downloads')
            self.assertEqual(saved['Mods']['value'],'Casino')
            self.assertEqual(saved['Mods']['collapsed'],['Utilities_separator'])
            self.assertEqual(saved['Mods']['top'],1)
            (settings.CONFIG/'ui-state.json').write_text('broken')
            self.assertEqual(settings.load_ui_state(),{})

    def test_mouse_tab_and_escape_search(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock(); state={}
        items=[('Alpha','a'),('Beta','b')]
        ui.s.get_wch.side_effect=['/','B','\x1b',core.curses.KEY_DOWN,core.curses.KEY_MOUSE]
        with patch.object(core.curses,'getmouse',return_value=(0,25,3,0,core.curses.BUTTON1_CLICKED)):
            self.assertEqual(ui.choose('Mods',items,state=state,tab='Mods'),'@tab:Downloads')
        self.assertEqual(state['query'],'')
        self.assertEqual(state['value'],'b')

    def test_oblivion_steam_discovery_and_nexus_domain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); apps=root/'steamapps'
            data=apps/'common/Oblivion/Data'; data.mkdir(parents=True)
            (apps/'appmanifest_22330.acf').write_text('"AppState" { "appid" "22330" "installdir" "Oblivion" }')
            self.assertEqual(settings.steam_game_data('oblivion',[root]),[])
            (data/'Oblivion.esm').touch()
            self.assertEqual(settings.steam_game_data('oblivion',[root]),[data])
            self.assertEqual(settings.steam_game_data('newvegas',[root]),[])
        self.assertEqual(nexus.parse_batch('123 https://www.nexusmods.com/oblivion/mods/456?file_id=789','oblivion'),[(123,None),(456,789)])
        with self.assertRaises(ValueError):
            nexus.parse_batch('https://www.nexusmods.com/oblivionremastered/mods/456','oblivion')


    def test_directory_browser_navigation_and_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp); games=home/'Games'; games.mkdir()
            viva=games/'viva'; (viva/'mods').mkdir(parents=True)
            profile=viva/'profiles/Default'; profile.mkdir(parents=True)
            for name in core.CONFIGS: (profile/name).touch()
            (home/'.hidden').mkdir(); (home/'file.txt').touch()
            self.assertEqual(settings.directory_children(home),[games])
            self.assertEqual(settings.directory_children(home,True),[home/'.hidden',games])
            self.assertTrue(settings.is_mo2_directory(viva))
            ui=object.__new__(core.UI); ui.choose=Mock(side_effect=[games,'@parent',games,('@space',viva)])
            ui.message=Mock()
            with patch.object(core.Path,'home',return_value=home):
                self.assertEqual(ui.directory_browser(),viva)
            first=ui.choose.call_args_list[0]
            self.assertEqual(first.args[1][0],('...  (parent directory)','@parent'))
            self.assertEqual(first.args[2],str(home))
            self.assertIn(('viva/  [MO2]',viva),ui.choose.call_args.args[1])
            ui.message.assert_not_called()

    def test_directory_browser_invalid_hidden_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp); child=home/'.local'; child.mkdir()
            ui=object.__new__(core.UI); ui.message=Mock()
            ui.choose=Mock(side_effect=['@hidden',('@space',child),None])
            self.assertIsNone(ui.directory_browser(start=home))
            self.assertNotIn(('.local/',child),ui.choose.call_args_list[0].args[1])
            self.assertIn(('.local/',child),ui.choose.call_args_list[1].args[1])
            self.assertEqual(ui.message.call_args.args[0],'Not an MO2 instance')
            ui.choose=Mock(side_effect=[child,('@space','@current')])
            self.assertEqual(ui.directory_browser(discover=True,start=home),child)

    def test_directory_browser_keys(self):
        ui=object.__new__(core.UI); ui.s=Mock(); ui.s.getmaxyx.return_value=(24,80)
        ui.frame=Mock(); ui.line=Mock()
        items=[('...','@parent'),('Games/',Path('/home/test/Games'))]
        ui.s.get_wch.side_effect=[core.curses.KEY_DOWN,'\n']
        self.assertEqual(ui.choose('Browse',items,search=False,space_action=True,directory=True),items[1][1])
        ui.s.get_wch.side_effect=[core.curses.KEY_DOWN,' ']
        self.assertEqual(ui.choose('Browse',items,search=False,space_action=True,directory=True),('@space',items[1][1]))
        ui.s.get_wch.side_effect=[core.curses.KEY_LEFT]
        self.assertEqual(ui.choose('Browse',items,search=False,space_action=True,directory=True),'@parent')
        ui.s.get_wch.side_effect=['\x1b']
        self.assertIsNone(ui.choose('Browse',items,search=False,space_action=True,directory=True))

    def test_register_browser_cancel_leaves_registry_unchanged(self):
        ui=object.__new__(core.UI); ui.directory_browser=Mock(return_value=None)
        ui.choose=Mock(); ui.game_data_menu=Mock()
        with patch.object(settings,'register') as register:
            ui.register_menu()
            register.assert_not_called()
        ui.choose.assert_not_called()
        ui.game_data_menu.assert_not_called()


    def test_downloads_newest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); downloads=root/'downloads'; downloads.mkdir()
            for name,mtime in [('a-old.zip',100),('z-new.7z',300),('b-middle.rar',200),('z-new.7z.meta',400)]:
                path=downloads/name; path.touch(); os.utime(path,(mtime,mtime))
            self.assertEqual([p.name for p in core.archives(root)],['z-new.7z','b-middle.rar','a-old.zip'])

    def test_downloads_focus_new_archive_and_keep_unchanged_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); downloads=root/'downloads'; downloads.mkdir()
            old=downloads/'old.zip'; old.touch(); os.utime(old,(100,100))
            cursor={'value':old.name,'query':'old','at':0,'top':0,'newest_archive':[old.name,old.stat().st_mtime_ns]}
            ui=object.__new__(core.UI); ui.choose=Mock(return_value=None)
            profile=root/'profiles/Default'
            ui.download_menu(root,profile,cursor)
            self.assertEqual(cursor['query'],'old')
            def add_archive(*args):
                new=downloads/'new.zip'; new.touch(); os.utime(new,(200,200))
            ui.download=Mock(side_effect=add_archive)
            ui.choose=Mock(side_effect=['@new',None])
            ui.download_menu(root,profile,cursor)
            self.assertEqual(cursor['value'],'new.zip')
            self.assertEqual(cursor['query'],'')
            self.assertEqual(cursor['top'],0)
            self.assertEqual(ui.choose.call_args.args[1][0][1],'new.zip')


    def test_steam_instance_executable_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'lstseed'; root.mkdir()
            (root/'helper.exe').write_bytes(b'MZ')
            self.assertIsNone(steam.instance_executable(root))
            exe=root/'ModOrganizer.exe'; exe.write_bytes(b'MZ')
            exe.chmod(0o644)
            self.assertEqual(steam.instance_executable(root),exe)
            self.assertEqual(steam.suggested_name(root),'lstseed')

    def test_steam_windows_mo2_shortcut(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(steam,'steam_closed'):
            root=Path(tmp); instance=root/'Last Seed'; instance.mkdir()
            exe=instance/'ModOrganizer.exe'; exe.write_bytes(b'MZ'); exe.chmod(0o644)
            vdf=root/'shortcuts.vdf'
            steam.create(vdf,'Last Seed',exe)
            entries,_=steam.parse(vdf.read_bytes())
            entry=entries['0']
            self.assertEqual(entry['AppName'],'Last Seed')
            self.assertEqual(entry['Exe'],'"'+str(exe)+'"')
            self.assertEqual(entry['StartDir'],'"'+str(instance)+'"')
            self.assertEqual(entry['LaunchOptions'],'')
            helper=instance/'helper.exe'; helper.write_bytes(b'MZ')
            with self.assertRaises(ValueError): steam.create(vdf,'Helper',helper)
            self.assertEqual(len(steam.parse(vdf.read_bytes())[0]),1)

    def test_profile_steam_shortcut_default_custom_name_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'lstseed'; root.mkdir()
            profile=root/'profiles/Extended'
            exe=root/'ModOrganizer.exe'; exe.write_bytes(b'MZ')
            account=Path(tmp)/'Steam/userdata/123/config'; account.mkdir(parents=True)
            ui=object.__new__(core.UI); ui.choose=Mock(return_value=account/'shortcuts.vdf')
            ui.ask=Mock(side_effect=['','Last Seed',None]); ui.confirm=Mock(return_value=True); ui.message=Mock()
            with patch.object(steam,'steam_closed'), patch.object(settings,'steam_roots',return_value=[Path(tmp)/'Steam']), \
                 patch.object(steam,'create',return_value=(123,Path('/backup'))) as create:
                ui.steam_menu(root,profile)
                ui.ask.assert_called_once_with('Steam library name (Enter for lstseed)')
                create.assert_called_once_with(account/'shortcuts.vdf','lstseed',str(exe),'')
                self.assertIn('Proton',ui.confirm.call_args.args[1])
                create.reset_mock()
                ui.steam_menu(root,profile)
                create.assert_called_once_with(account/'shortcuts.vdf','Last Seed',str(exe),'')
                create.reset_mock()
                ui.steam_menu(root,profile)
                create.assert_not_called()

    def test_live_steam_shortcut_uses_current_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'lstseed'; root.mkdir()
            exe=root/'ModOrganizer.exe'; exe.write_bytes(b'MZ')
            ui=object.__new__(core.UI); ui.choose=Mock(); ui.ask=Mock(return_value='')
            ui.confirm=Mock(return_value=True); ui.message=Mock()
            with patch.object(steam,'steam_running',return_value=True), \
                 patch.object(steam,'create_live',return_value=3456789012) as live, \
                 patch.object(steam,'create') as offline:
                ui.steam_menu(root,root/'profiles/Extended')
                live.assert_called_once_with('lstseed',str(exe),'')
                ui.choose.assert_not_called()
                offline.assert_not_called()
                self.assertIn('3456789012',ui.message.call_args.args[1])

    def test_live_shortcut_api_confirms_name_and_does_not_retry(self):
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); instance=root/'Last Seed'; instance.mkdir()
            exe=instance/'ModOrganizer.exe'; exe.write_bytes(b'MZ')
            transport=Mock()
            with patch.dict(sys.modules,{'websocket':transport}), \
                 patch.object(steam,'steam_running',return_value=True), \
                 patch.object(steam.os,'geteuid',return_value=1000), \
                 patch.object(steam,'steam_debug_pages',return_value=['ws://127.0.0.1:8080/devtools/page/test']), \
                 patch.object(steam,'evaluate',side_effect=[True,{'id':3456789012,'name':'Last Seed'}]) as evaluate:
                self.assertEqual(steam.create_live('Last Seed',exe,roots=[]),3456789012)
                expression=evaluate.call_args.args[1]
                for field in ('AddShortcut','SetShortcutName','SetShortcutExe','SetShortcutStartDir','SetShortcutLaunchOptions','display_name'):
                    self.assertIn(field,expression)
                self.assertIn(str(exe),expression)
                self.assertEqual(evaluate.call_count,2)
                evaluate.reset_mock(side_effect=True)
                evaluate.side_effect=[True,{'id':3456789012,'error':'Shortcut name was not confirmed'}]
                with self.assertRaisesRegex(ValueError,'Check your Steam library'):
                    steam.create_live('Last Seed',exe,roots=[])
                self.assertEqual(evaluate.call_count,2)

    def test_live_import_refuses_saved_duplicate(self):
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); instance=root/'lstseed'; instance.mkdir()
            exe=instance/'ModOrganizer.exe'; exe.write_bytes(b'MZ')
            config=root/'userdata/123/config'; config.mkdir(parents=True)
            with patch.object(steam,'steam_closed'):
                steam.create(config/'shortcuts.vdf','Last Seed',exe)
            with patch.dict(sys.modules,{'websocket':Mock()}), \
                 patch.object(steam,'steam_running',return_value=True), \
                 patch.object(steam.os,'geteuid',return_value=1000), \
                 patch.object(steam,'steam_debug_pages') as pages:
                with self.assertRaisesRegex(ValueError,'already has this name or target'):
                    steam.create_live('Last Seed',exe,roots=[root])
                pages.assert_not_called()
