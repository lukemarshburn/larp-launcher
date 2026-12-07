# Larp Xbox Sync

A small Windows program that moves your **GTA VI** story saves between the **Xbox cloud** and **Larp** (the CNF PC build):

1. **Pull from Xbox**: downloads your cloud saves and puts them in Larp's save folder.
2. **Play**: starts `series-x.cmd` or `series-s.cmd`.
3. **Push to Xbox**: uploads the saves you changed on the PC back to the Xbox cloud. Your console picks them up the next time GTA VI syncs.

Nothing is decrypted or converted. Larp runs the Xbox Series build of the game, so it keeps the same save containers, with the same files byte for byte, that the Xbox cloud holds. Only the folder layout differs, and the program copies the files between the two layouts.

## Before you start

- Windows 10 or 11, with the **Xbox app** installed and signed in to the account you play GTA VI on. The program signs in through the Xbox app, the same way Save Garage's "Xbox cloud saves" does. You never type a password, and no token is stored.
- Either install **Python 3.10+** from python.org and double-click `LarpXboxSync.cmd`,
  or build a standalone `.exe` once with `powershell -ExecutionPolicy Bypass -File .\build_exe.ps1` (the result is in `dist\`).
- The first time, choose your Larp folder (the one with `series-x.cmd`).

## The routine

| Step | Do this first |
|---|---|
| Pull | On the Xbox: save, quit GTA VI to the Home screen, and wait about a minute for it to sync. |
| Play | — |
| Push | Quit GTA VI on the PC. If GTA VI is running on the Xbox, pushing closes it and any unsaved progress there is lost. |

### Safety checks
- **A pull won't overwrite PC progress you haven't pushed.** It stops and asks first. Before every pull it zips Larp's saves to `%LOCALAPPDATA%\LarpXboxSync\backups\`.
- **A push won't overwrite Xbox progress made since your last pull.** It checks each save's cloud version tag, stops, and asks. Before writing, it downloads a full copy of your cloud saves into the same backups folder.
- A push only replaces saves that **already exist in the cloud**, file for file. It locks your cloud storage while it writes, then reads every file back to check it. A save slot that exists only on the PC is skipped.
- The game's settings container (`SettingsProfileSettings`) is left out unless you tick **Also copy game settings**, so console graphics settings don't land on the PC and vice versa.
- **First run after importing with Save Garage:** if you've already played on the PC, press **Push** first and confirm. With no earlier pull, a push replaces only the cloud saves that differ from the PC ones. After that, the normal pull / play / push cycle runs without prompts.

### Without the Xbox app (pull only)
Download your saves with [xbox-cloud-save-downloader](https://github.com/ardax12/xbox-cloud-save-downloader) (`xbox-save-harvest.exe export --filter "Grand Theft Auto"`). Then click **Pull from an export folder...** and pick the `Grand Theft Auto VI__2035456122` folder it made. That tool is read-only, so pushing always goes through the Xbox app.

### Command line
```
py -m larpsync pull --larp "D:\Games\Larp"
py -m larpsync push
py -m larpsync pull --from-export "D:\saves_output\Grand Theft Auto VI__2035456122"
```
Add `--force` to go ahead after a safety stop.

## Where things are
- Larp's saves: `<Larp>\data\7952987A\saves\0009000000000001\<GTA VI SCID>\<slot>~<hash>\v<N>\` (files `0`, `1`, `manifest`). `SARC0015` is the Autosave; `SARC0000` to `SARC0014` are the manual saves.
- Program data, sync state and backups: `%LOCALAPPDATA%\LarpXboxSync\`.

## Status
- Tested here against a simulated Xbox cloud and Larp folder (`python tests/test_sync.py`).
- **Not yet run against the real Xbox cloud.** The cloud calls follow Save Garage's Xbox cloud code, which players have tested on Xbox Series X|S. Still, keep the backups until your first real push has loaded on the console.

## Credits and licence
GPL-3.0 (see LICENSE).
- `larpsync/windows/*.ps1` are unchanged from [Save Garage](https://github.com/NotHGM/save-garage) (engine/xbox_cloud/windows), by LotteWS, GPL-3.0. `broker.py` and `cloud.py` follow LotteWS's native_bridge.py, storage.py and uploads.py.
- The Larp save layout follows `crates/larp-hle/src/modules/xgamesave.rs` in [gamingwithhomie/larp](https://github.com/gamingwithhomie/larp) (GPL-3.0-or-later).
- Export-folder reading follows the format of [ardax12/xbox-cloud-save-downloader](https://github.com/ardax12/xbox-cloud-save-downloader) (MIT).

This is a fan-made tool, not affiliated with Rockstar Games, Take-Two or Microsoft. Use it only on your own account's saves.
