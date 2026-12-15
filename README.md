# MO2-TUI

A lightweight, terminal-based mod manager for Linux and Steam Deck that works with your existing Mod Organizer 2 (MO2) setup.

## Why I made this

I made this project around the way I use my Steam Deck. I like to SSH into my Deck from another device while it stays in Game Mode. Having to switch to Desktop Mode and open Mod Organizer 2 just to download, enable or move a mod gets old pretty quickly.

MO2-TUI lets me do those everyday tasks from a terminal, without leaving Game Mode. You can also use it directly on a Linux desktop.

## Supported games

- Fallout 3
- Fallout: New Vegas
- Tale of Two Wastelands (TTW)
- The Elder Scrolls IV: Oblivion (original, not Remastered)

## What can it do?

- Download and install multiple Nexus mods using their IDs or links.
- Enable, disable, uninstall and reorder mods.
- Manage plugin load order and check for missing dependencies.
- Switch between Mods, Plugins and Downloads with Tab.
- Collapse mod categories and manage several mods at once.
- Remember your last used instance, profile and menu position.
- Back up profile changes so you can undo mistakes.

## Getting started

You'll need an existing MO2 instance, Python 3.10 or newer, and Git. For RAR and 7z archives, you'll also need `bsdtar` (provided by libarchive).

If you're using SSH, connect to your Deck as usual. Make sure the game and MO2 are closed before changing mods, but you can leave your Deck in Game Mode.

Run these commands on your Deck or Linux PC:

```bash
git clone https://github.com/dankrr/MO2-TUI.git
cd MO2-TUI
python3 -m mo2_tui
```

To update later, open the same folder and run `git pull --ff-only`.

### First-time setup

1. Choose **Register existing MO2 instance**.
2. Browse from your home directory. Press Enter to open a folder and Space to select your instance. Compatible folders are marked `[MO2]`.
3. Pick your game. The program will look for its Steam installation automatically. Press Ctrl+E if you need to use a custom game Data path.
4. To download mods, open Settings and enter your [Nexus Mods API key](https://www.nexusmods.com/users/myaccount?tab=api). Direct Nexus downloads require Premium. You can still manage local mods without it.
5. Open your instance, choose your profile and start managing mods.

Your API key is stored locally and isn't shared.

## Controls

| Key | Action |
| --- | --- |
| Arrow keys | Navigate |
| Enter | Open or accept |
| Space | Toggle a mod, expand a category or select a folder |
| Esc | Cancel or go back |
| Tab | Switch between Mods, Plugins and Downloads |
| / | Search the current list |
| M | Move a mod or plugin; use arrows, then Enter to save |
| A / D | Enable / disable mods |
| U | Uninstall mods |
| X / C | Mark multiple mods / clear marks |
| I | Inspect a mod |
| N | Start a Nexus download queue in Downloads |
| H | Show hidden folders in the directory browser |

In the directory browser, Enter on `...` goes up a level. Space on `.` selects the current folder.

## Downloading mods

Open the Downloads tab and press **N**, or choose **Batch Nexus download / install**. Paste one or more mod IDs or full Nexus links, separated by spaces or new lines. Press Ctrl+D to review the queue, choose the files you want, then download or install them.

You can also install archives you've already downloaded. Downloads are sorted newest first, and the newest archive is highlighted when the list changes.

## Add your MO2 instance to Steam

Open your instance and profile and choose **Create Steam library entry**. Enter a name, or press Enter to use the instance folder name. MO2-TUI finds `ModOrganizer.exe` and prepares a regular non-Steam shortcut.

If Steam is running, the TUI can create a shortcut through the local Steam client API. It requires the optional Python package `websocket-client` (`sudo pacman -S python-websocket-client` on Arch) and Steam's existing loopback CEF debugging interface at `127.0.0.1:8080`. MO2-TUI never enables that interface or exposes it to the network. No Decky plugin, temporary desktop entry or live VDF edit is needed. The TUI reports the returned shortcut ID after checking its name in Steam. Live support remains experimental.

If the API is unavailable, close Steam and use the backed-up offline shortcut file method. If an entry already points at this MO2 executable, rename or remove it in Steam rather than adding a duplicate.

In Steam, open the new entry's Properties > Compatibility and select the Proton version that works with your MO2 setup. If needed, configure its existing prefix before launching. MO2 opens its own configured profile.

## A few things to know

MO2-TUI is still experimental. It works alongside MO2 rather than replacing every feature. Keep backups of your modlists and saves, and use only trusted mod archives.

- FOMOD, complex installers, automatic mod updates, LOOT and full conflict detection are not supported yet. Use MO2 for those tasks.
- Batch changes can partially succeed. Each successful mod change has its own backup.
- Keep launching games through your existing MO2 setup. For original Oblivion, MO2 must apply the saved plugin load order to file timestamps before play.

## Development

Contributions and feedback are welcome. Run the tests with:

```bash
python3 -m unittest discover -s tests -v
```

MIT licensed. An unofficial project, not affiliated with Mod Organizer 2, Valve, Bethesda or Nexus Mods.
