# MO2-TUI

An unofficial native Linux terminal companion for existing Mod Organizer 2 installations of Fallout 3, Fallout: New Vegas, Tale of Two Wastelands (TTW), and The Elder Scrolls IV: Oblivion (classic). Intended for desktop Linux, Steam Deck and SSH.

**Version 0.2.0 — experimental.** Local fixture tests pass; live testing with MO2, Steam and Nexus accounts remains outstanding. Always retain an independent backup of valuable instances and saves.

## Install

Python 3.10+ with curses is required. Install `libarchive` / `bsdtar` for RAR and 7z support. No runtime Python dependencies, Wine or Proton are needed to run the manager itself. Existing game launchers still need their usual runtime.

From the checkout, run `python3 -m mo2_tui`. To install as a command, use `pipx install .` or create a virtual environment and run `python -m pip install .` in it. On Steam Deck, the checkout method works without changing the read-only system partition.

## Getting started

1. Close the game and MO2 before changing profile data. Run the manager in a terminal or via SSH with a PTY (`ssh -t HOST`).
2. Register an existing MO2 data directory containing `mods` and `profiles`, or discover instances by selecting a parent directory in the directory browser. Select the game. The manager detects Steam installations using library and app manifests (including secondary libraries, Flatpak Steam and Fallout 3 GOTY), and checks for the expected base ESM. Press Enter to accept, Up/Down to switch detected installations, or Ctrl+E (or E) to enter a custom `Data` path. If nothing is detected, enter the path manually. TTW uses the New Vegas Nexus domain and game data.
3. In Settings, enter a personal Nexus API key (https://www.nexusmods.com/users/myaccount?tab=api). It is masked, validated before replacement, and stored with mode 0600 under `$XDG_CONFIG_HOME/mo2-tui` (defaults to `~/.config/mo2-tui`). Premium is required for unattended Nexus downloads. Existing external downloader credentials are not automatically read; enter the key once in this app.
4. Select an instance and profile. Use **Batch Nexus download / install** to paste multiple Nexus mod IDs or game-specific URLs. Download only, or download and install into the selected profile. Choose compatibility patches and optional plugin variants manually. Registered instances appear directly in the main menu, and single-profile instances open without an additional selection screen. For instances with multiple profiles, the last opened profile is saved locally and appears first, already highlighted, even after a restart. This does not change MO2's own active profile.
5. Manage installed mods, inspect masters, view active plugins, duplicate profile configuration without copying saves, or undo the most recent completed mod transaction. Space or Enter opens menu items; Left/Esc goes back. Press `/` to filter in place; Ctrl+U clears the filter. Space toggles installed mods or file checkboxes; Enter opens mod actions or applies a multi-selection.

## Instance directory browser

Registration and discovery start in your home directory. Only folders are listed; recognized compatible MO2 instances carry a `[MO2]` marker.

- Up/Down selects the highlighted row.
- Enter opens a directory; choose `...` or press Left to go up one level.
- Space selects exactly one directory and continues. Use the `.` row to select the directory you are currently browsing.
- H shows or hides dot directories (for example, `.local`).
- Esc cancels registration or discovery without saving anything.

Registration rejects directories that do not contain a usable MO2 profile. Discovery accepts a parent directory and lists compatible instances in that directory or its immediate children. Game Data detection and its manual override are unchanged.

## Oblivion (classic) support

Register the existing MO2 data directory for your Oblivion instance and select **The Elder Scrolls IV: Oblivion (Classic)**. Steam discovery uses app ID 22330 and checks for `Oblivion.esm`; custom game Data paths (such as a GOG install) remain available. Use the Nexus `oblivion` domain or numeric IDs. Existing profiles, mod priorities, batch downloads, ordinary Data archives, plugin inspection, reorder, and recoverable changes use the same interface. TES4 records use the classic 20-byte header rather than the Fallout 24-byte header.

Launch through the existing MO2 setup after changing load order: classic Oblivion uses plugin file timestamps at runtime. The TUI changes profile lists, not shared plugin timestamps, game executables or the game Data directory. MO2 must apply the saved order; verify it before starting a game. Modlists using Root Builder or Wrye Bash can still require those tools. Game-root script extender installation, OMOD packages, complex BAIN/FOMOD installers, and automatic Bashed Patch generation are not implemented. Oblivion Remastered is not supported.

## Mod priority and plugin load order

Open **Manage mods, plugins & downloads** from a profile. Tab and Shift+Tab cycle through the three tabs. Each tab remembers its highlighted entry, scroll position and search filter, including across normal exits and restarts. The last opened instance is highlighted on the home screen. These preferences are stored separately in `ui-state.json`; they do not modify MO2 settings.

The Mods tab shows collapsible gold separators with member counts. Space or Enter on a separator expands/collapses it; searching also includes hidden matching mods. Enabled and disabled mods use `[x]` and `[ ]`, and the position counter and scrollbar show list progress. The Mods tab displays the saved MO2 priority order (low to high), including separators, rather than alphabetical folder order. Unlisted folders appear after the saved entries and cannot be moved until enabled in the profile. Use **M** to enter move mode, arrow keys to change position, and **M**, Space or Enter to save; Esc cancels. **D** disables the highlighted mod in this profile; **U** uninstalls it into a recoverable backup after confirmation. Space toggles, Enter opens actions.

The Plugins tab displays active ESP/ESM files in their independent load order. M moves the selected plugin; the base game master stays fixed and invalid master/dependency order is refused. Inactive plugin entries are preserved, and the active order is saved to both `plugins.txt` and `loadorder.txt`. Reordering creates an undo transaction, and MO2 and the game must be closed. This does not automatically sort plugins or resolve record conflicts.

## Daily-use shortcuts

- Routine confirmations default to Accept; Esc cancels. Uninstall, undo, unregister and credential removal default to Cancel.
- In Mods, X marks/unmarks an entry, C clears marks, and A/D/U enable/disable/uninstall marked mods (or the current mod when no marks exist). M previews moving marked mods while keeping their relative priority order. I inspects the highlighted mod. Marked selections are cleared when leaving the Mods tab to prevent unintended operations.
- Batch mod changes use individual existing transactions and dependency checks. They may partially succeed; failures are summarized. Enable prerequisites first, and disable dependents first. Group moves are one transaction.
- Successful routine mod changes and moves display a footer notice instead of an extra acknowledgement screen. Errors remain explicit.
- Downloads lists local archives and their size. Press N to start a new Nexus batch queue, or select an archive and press Enter to install it. The queue works even when no archives exist.
- Optional mouse support: launch with `MO2_TUI_MOUSE=1 python3 -m mo2_tui`. Click a row to highlight it or click a tab to switch; supported terminals report wheel scrolling. Keyboard controls still handle actions. Mouse mode is disabled by default to preserve normal SSH/mobile terminal scrolling.
- Use Home/End for quick jumps. Search matches are underlined when possible; Esc while editing restores the previous filter.

## Terminal colors

The interface uses your terminal's ANSI palette: cyan for navigation and focus, green for enabled mods and successful actions, muted text for disabled entries, yellow for caution or skipped items, red for batch errors, and magenta for contextual subtitles. Focus and checkbox states remain readable without color. Color is automatic when supported by curses; run `NO_COLOR=1 python3 -m mo2_tui` to disable it. No terminal theme changes or extra dependencies are required.

## Batch downloads and installation

In a profile, select **Batch Nexus download / install** and paste IDs, URLs, or a mixture, separated by spaces, commas, semicolons or newlines. For example:

```text
73438 74052
https://www.nexusmods.com/newvegas/mods/73946
https://www.nexusmods.com/newvegas/mods/83781?tab=files&file_id=1000133921
```

Enter adds a line; Ctrl+D or Enter on an empty line reviews the queue. Select download-only or download-and-install. A unique main file is preselected; use Space to toggle variants and patches, then Enter to apply or Esc to skip. A URL with a file_id selects that exact available file. Duplicate mod/file requests are deduplicated and URLs for a different game are rejected. Review the queue before any downloads begin.

Installations run sequentially in queue order, prompting for the mod name, plugin choices and confirmation for each archive. Existing downloads are reused. Each successful installation has its own normal backup/undo transaction; the batch is not atomic, and failed or skipped items are reported in the final summary. Install prerequisites before dependent mods. FOMOD installers and ambiguous archives still require MO2; automatic dependency downloads, compatibility patch suggestions and updates are not supported.

## Steam integration

Exit Steam completely, then open **Create Steam library shortcut**. Select a detected Steam account configuration directory (or enter a custom one), supply the path to an **existing executable Linux launcher** and optional arguments, and enter a display name. Restart Steam after creation. The manager appends a non-Steam shortcut, verifies preservation of parsed existing entries and backs up the previous `shortcuts.vdf` in the same directory. For rollback, close Steam and restore that backup only if you have not made subsequent shortcut changes. For a newly created shortcut file, the backup represents an empty shortcut list.

The tool does **not** generate MO2/Proton launchers, modify official Steam launch options, change app ownership, transfer playtime, download artwork, or set compatibility tools. Configure the launcher and its runtime yourself before registering a shortcut. Flatpak Steam may require user-granted access to launcher paths.

## Safety and limitations

- Local portable-style MO2 data layouts are supported (including global instances when the data lives together in the registered directory). Split/custom mods and profile paths are not supported yet. Registration never installs MO2 or the game.
- ZIP, RAR and 7z data archives with a single unambiguous payload root are supported. FOMOD, complex variant selection, automated updates and arbitrary mod search are not implemented. Use MO2 for those cases. Only install archives from sources you trust.
- Plugins are checked for missing active master files and relative master ordering. This is not LOOT or xEdit; no semantic record conflicts, NVSE/FOSE DLL dependencies, or automatic patch suggestions are checked. Existing issues may remain. Always review options and in-game behavior.
- Existing mod priority is retained for existing entries; newly enabled folders are added at highest priority. New plugins are placed according to their master flags and dependencies. No automatic load-order sorting across all plugins.
- Mod removal is recoverable; the manager refuses removal if another recognized profile enables that mod. Transactions back up changed profile files in `INSTANCE/backups/mo2-tui/`; undo refuses changed profile hashes. Interrupted transactions require manual inspection. Do not run multiple managers or edit MO2 files concurrently. Profile duplication and Steam shortcut creation are separate from the mod transaction undo menu.
- No telemetry, bundled mods, proprietary game files, or credentials. Nexus metadata sidecars are best-effort MO2-compatible.

## Development

```sh
python3 -m unittest discover -s tests -v
python3 -m mo2_tui --help
```

Core modules: `core.py` (TUI and profile operations), `settings.py` (registry), `nexus.py` (API), `steam.py` (shortcut handling). Tests use synthetic temporary instances and mock authentication; no live account required.

## Roadmap

FOMOD support, supported launcher generation, LOOT integration, richer load-order editing, automatic updates, record-level conflict checks, and broader integration tests. Fallout 3, New Vegas, TTW and classic Oblivion are the supported targets.

MIT licensed. Not affiliated with Mod Organizer 2, Bethesda, Valve or Nexus Mods.
