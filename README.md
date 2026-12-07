<p align="center"><img src="docs/logo.png" alt="Larp Launcher" width="480"></p>

A Windows launcher for **[Larp](https://github.com/larpcity/larp)** (the CNF build), with Xbox cloud save sync built in.

<p align="center"><img src="docs/screenshot-play.png" alt="The Play tab" width="720"></p>

Press **PLAY** and it:
1. **Pulls** your latest save from the Xbox cloud into Larp: **off by default**, and when it's on it is skipped whenever the PC save is newer than the Xbox one (no prompt, nothing overwritten).
2. **Starts Larp** with your settings and waits for the game to close.
3. **Pushes** your PC progress back to the Xbox cloud (optional, and **never in testing mode**).

## Testing mode (on by default)
While testing mode is on, **nothing is ever written to the Xbox**:
- Pushes and Xbox-backup restores are refused before any connection is made.
- Every Xbox cloud connection is opened read-only, so anything other than a download is blocked before it's sent.
- An orange banner shows the mode, and the push controls are greyed out.

Pulling still works (it only reads from the cloud), and so does restoring a **PC** backup. Turning testing mode off takes a confirmation. It's stored in `%LOCALAPPDATA%\LarpLauncher\config.json`; if that file is missing or unreadable, testing mode counts as on.

## Game settings
Larp's own `bin\launch.ps1` clears every `LARP_*` setting it inherits, and each Larp update replaces that file, so edits made there get lost. This launcher starts `bin\larp.exe` itself:
- It does exactly what `launch.ps1` does: reads `game-dir.txt` and `options.ini`, sets the same folders and the same `$env:LARP_…` defaults (read from your installed `launch.ps1` each time), uses the same command line, and writes `logs\play.log`.
- Then it adds the settings from the **Game settings** tab: resolution, borderless window, upscaler and its quality, frame generation, HDR (plus UI and peak brightness), controls, button icons, performance panel, texture detail, MFG unlocker, frame-rate cap, stream budget, intro video, and free `LARP_NAME=value` lines for anything else in Larp's `docs/environment-variables.md`.
- "Game default" leaves a setting to the game and the F10 menu. A value set here wins over the F10 row.
- If a future Larp version breaks this, tick **Use Larp's own series-x/s.cmd instead** (your settings are then ignored).

The tab also has buttons for Larp's NVIDIA shader-heap fix (`larp.exe nv-profile`, which asks for admin) and lets you set the game folder (`game-dir.txt`) if it's missing.

## Larp updates
The launcher checks [larpcity/larp releases](https://github.com/larpcity/larp/releases) when it opens (**Larp updates** tab):
- **Ask me** (default): it tells you when a new Larp is out and shows the release notes. **Install automatically** updates Larp before you play (never while the game runs; an update problem never stops you playing). **Don't check** turns it off.
- It installs the `UPDATE` zip for your graphics card: NVIDIA gets `larp-vX-windows-UPDATE.zip`, AMD gets only `-windows-amd-UPDATE.zip` (AMD builds come out separately, so AMD can lag behind). Test builds are skipped unless you tick **Include test builds**.
- Safety: the download must match the SHA-256 GitHub publishes for it, and the new `larp.exe` must match the SHA-256 in `BUILD.txt`. Every file the update replaces is backed up (and the backup checked) first, and if anything fails the old files go back automatically. **Undo the last Larp update** puts the previous version back.
- Never touched: `data\` (saves), `cache\` (shader cache), `logs\`, `options.ini`, `controls.ini`, `game-dir.txt`.
- The installed version is read from Larp's `BUILD.txt`.

## Save sync
Larp runs the Xbox Series build, so its save files are the same bytes as the Xbox cloud's. Nothing is decrypted or converted; only the folder layout differs.

Before anything is overwritten, the launcher stops and asks if either check fails:
- **Which copy is newer.** It reads the save time, mission and completion % from each copy's header and lists them side by side:
  ```
  SARC0015  PC:   2026-12-06 21:40, Hush Money, 41.3%
            Xbox: 2026-12-06 18:05, Mall Rats, 39.8%
            -> PC copy is newer
  ```
- **What changed since the last sync.** For example, PC progress that was never pushed, or Xbox progress made since your last pull.

Then it backs up the side about to change and reads the backup back to check it. If that fails, nothing is changed. After writing, every file is read back and compared.

Backups are in `%LOCALAPPDATA%\LarpLauncher\backups\`. **Saves & backups → Restore a backup...** puts any of them back. It shows what would change first and backs up the current saves before restoring.

Other details:
- A push only replaces saves that already exist in the cloud, and locks your cloud storage while it writes.
- The game's settings container is skipped unless you tick that option.
- **Pull from an export folder...** pulls from a folder made by [xbox-cloud-save-downloader](https://github.com/ardax12/xbox-cloud-save-downloader), if you'd rather not use the Xbox app.

## Setup
- Windows 10 or 11 and a Larp install (the folder with `series-x.cmd`).
- For Xbox sync, the **Xbox app**, signed in to the account you play the game on. Sign-in goes through the Xbox app, the same way Save Garage's "Xbox cloud saves" does: no password is typed here and no token is stored.
- To run it, download **LarpLauncher.exe** from the repo's [Releases](../../releases) page; it needs no Python. Windows SmartScreen may warn because it isn't code-signed: click **More info → Run anyway**, and check it against `SHA256SUMS.txt` if you like. Or run from source: install **Python 3.10+** from python.org and double-click `LarpLauncher.cmd`.
- New releases: push a tag like `v0.2.0`. GitHub Actions then builds the exe on Windows, runs the tests and a smoke test, and publishes it (`.github/workflows/release.yml`).

### Before each session
- **Pull:** on the Xbox, save, quit the game to the Home screen, and wait about a minute for it to sync.
- **Push:** The game must be closed on the PC (the launcher waits for that). If the game is running on the Xbox, pushing closes it there.

### Command line
```
py -m larplauncher                      (opens the window)
py -m larplauncher play --larp "D:\Games\Larp"
py -m larplauncher pull | push
py -m larplauncher backups
py -m larplauncher restore --backup "<path from backups>"
py -m larplauncher config --testing on|off
py -m larplauncher config --updates auto|notify|off --gpu nvidia|amd
py -m larplauncher larp-update [--check | --undo]
```
After a safety stop, add `--force` to go ahead. Testing mode can't be forced past.

## Status
- Tested here with `python tests/test_sync.py`, `tests/test_launcher.py` and `tests/test_updates.py` (41 tests). They run against a simulated Xbox cloud, a stand-in `larp.exe`, the real `launch.ps1` from Larp v1.2.2, a saved copy of the real larpcity/larp release list, and (when present) the real v1.2.3 UPDATE zip. The window was opened on a virtual display and checked from screenshots.
- **Not yet run against the real Xbox cloud or a real Larp install on Windows.** The cloud code follows Save Garage's, which players have tested on Xbox. Keep testing mode on until a few PC sessions behave as expected.

## Credits and licence
GPL-3.0 (see LICENSE).
- `larplauncher/windows/*.ps1` come from [Save Garage](https://github.com/NotHGM/save-garage) (engine/xbox_cloud/windows), by LotteWS, GPL-3.0, with only comment and message wording changed. `broker.py` and `cloud.py` follow LotteWS's native_bridge.py, storage.py and uploads.py. The save-header offsets follow Save Garage's xboxsave.py.
- The launch steps and save layout follow [larpcity/larp](https://github.com/larpcity/larp) (`bin/launch.ps1`, `crates/larp-hle/src/modules/xgamesave.rs`; GPL-3.0-or-later).
- Export-folder reading follows the format of [ardax12/xbox-cloud-save-downloader](https://github.com/ardax12/xbox-cloud-save-downloader) (MIT).

This is a fan-made tool, not affiliated with Rockstar Games, Take-Two, Microsoft, or the Larp project. Use it only on your own account's saves.