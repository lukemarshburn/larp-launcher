# Larp Launcher - GNU GPL v3; see LICENSE.
"""larplauncher [gui|play|pull|push|restore|backups|config|larp-update] ...   (no command opens the window)"""
import argparse
import sys

from . import config, launcher, updates
from .sync import (NeedsConfirm, SyncError, TestingMode, app_dir, backups_dir, larp_running, list_backups, pull,
                   push, restore)


def main(argv=None):
    ap = argparse.ArgumentParser(prog='larplauncher', description='Larp launcher for GTA VI, with Xbox cloud save sync.')
    ap.add_argument('command', nargs='?', default='gui',
                    choices=['gui', 'play', 'pull', 'push', 'restore', 'backups', 'config', 'larp-update'])
    ap.add_argument('--larp', help='your Larp folder (the one with series-x.cmd); remembered')
    ap.add_argument('--from-export', metavar='FOLDER',
                    help='pull from an xbox-save-harvest.exe export folder (ardax12) instead of signing in')
    ap.add_argument('--backup', metavar='PATH', help='for restore: a larp-saves-*.zip or a cloud-* backup folder')
    ap.add_argument('--force', action='store_true', help='go ahead after a safety stop')
    ap.add_argument('--check', action='store_true', help='for larp-update: only report, install nothing')
    ap.add_argument('--undo', action='store_true', help='for larp-update: undo the last Larp update')
    ap.add_argument('--updates', choices=['auto', 'notify', 'off'], help='for config: Larp update mode')
    ap.add_argument('--gpu', choices=['nvidia', 'amd'], help='for config: which Larp build to update to')
    ap.add_argument('--testing', choices=['on', 'off'], help='for config: testing mode (on = never write to the Xbox)')
    a = ap.parse_args(argv)
    cfg = config.load()
    if a.larp:
        cfg['larp'] = a.larp
        config.save(cfg)
    if a.command == 'gui':
        from .gui import run
        return run()
    if a.command == 'config':
        if a.testing:
            cfg['testing_mode'] = a.testing == 'on'
        if a.updates:
            cfg['larp_updates'] = a.updates
        if a.gpu:
            cfg['larp_gpu'] = a.gpu
        config.save(cfg)
        print('larp folder:  %s' % (cfg['larp'] or '(not set)'))
        print('testing mode: %s' % ('ON - nothing is written to the Xbox' if cfg['testing_mode'] else 'off'))
        print('larp updates: %s (%s builds)' % (cfg['larp_updates'], cfg['larp_gpu']))
        return 0
    if a.command == 'backups':
        for p, kind, label in list_backups():
            print('%-5s  %s' % ('PC' if kind == 'larp' else 'Xbox', p))
        return 0
    if not cfg.get('larp'):
        ap.error('give --larp "C:\\path\\to\\Larp" the first time')
    larp, testing, inc = cfg['larp'], cfg['testing_mode'], cfg['include_settings']
    try:
        if a.command == 'pull':
            pull(larp, harvest=a.from_export, force=a.force, include_settings=inc)
        elif a.command == 'push':
            push(larp, testing=testing, force=a.force, include_settings=inc)
        elif a.command == 'larp-update':
            if a.undo:
                rb = updates.rollbacks(backups_dir())
                if not rb:
                    print('No Larp update to undo.')
                    return 1
                updates.rollback(larp, rb[0], running=larp_running)
                rb[0].rename(rb[0].with_name('undone-' + rb[0].name))
            elif a.check:
                res = updates.check(larp, cfg['larp_gpu'], cfg['larp_prerelease'])
                print('installed: %s' % res['installed']['label'])
                print('latest:    %s' % (res['latest']['tag'] if res['latest'] else 'none for this GPU'))
                print('update available' if res['available'] else 'up to date')
                return 4 if res['available'] else 0
            else:
                updates.update_now(larp, cfg['larp_gpu'], cfg['larp_prerelease'], app_dir() / 'downloads',
                                   backups_dir(), running=larp_running)
        elif a.command == 'restore':
            if not a.backup:
                ap.error('restore needs --backup PATH (see: larplauncher backups)')
            restore(larp, a.backup, testing=testing, force=a.force)
        else:   # play
            if cfg['larp_updates'] == 'auto':
                try:
                    updates.update_now(larp, cfg['larp_gpu'], cfg['larp_prerelease'], app_dir() / 'downloads',
                                       backups_dir(), running=larp_running)
                except updates.UpdateError as e:
                    print('Larp update skipped: %s' % e)
            if cfg['auto_pull']:
                pull(larp, force=a.force, include_settings=inc, skip_if_pc_newer=True)
            p, used = launcher.start(larp, cfg['game'], cfg['use_larp_scripts'])
            print('Game started%s. Waiting for it to close...' % (' (%s)' % used if used else ''))
            code = p.wait()
            print('Game closed (exit %d). %s' % (code, launcher.exit_hint(code)))
            if cfg['auto_push']:
                push(larp, testing=testing, include_settings=inc)
    except TestingMode as e:
        print('\nTESTING MODE: %s' % e, file=sys.stderr)
        return 3
    except NeedsConfirm as e:
        print('\nSTOPPED: %s\nRun again with --force to do it anyway.' % e, file=sys.stderr)
        return 2
    except (SyncError, launcher.LaunchError, updates.UpdateError, RuntimeError, OSError) as e:
        print('\nERROR: %s' % e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())