# Larp Xbox Sync - GNU GPL v3; see LICENSE.
"""larpsync pull|push|gui [--larp FOLDER] [--from-export FOLDER] [--force] [--include-settings]"""
import argparse
import json
import sys

from .sync import NeedsConfirm, SyncError, app_dir, pull, push


def config_path():
    return app_dir() / 'config.json'


def load_config():
    try:
        return json.loads(config_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    config_path().write_text(json.dumps(cfg, indent=2), encoding='utf-8')


def main(argv=None):
    ap = argparse.ArgumentParser(prog='larpsync', description='Move your GTA VI save between the Xbox cloud and Larp.')
    ap.add_argument('command', nargs='?', default='gui', choices=['pull', 'push', 'gui'])
    ap.add_argument('--larp', help='your Larp folder (the one with series-x.cmd); remembered after the first time')
    ap.add_argument('--from-export', metavar='FOLDER',
                    help='pull from an xbox-save-harvest.exe export folder (ardax12) instead of signing in')
    ap.add_argument('--force', action='store_true', help='overwrite even when the other side has newer progress')
    ap.add_argument('--include-settings', action='store_true', help='also copy the game\'s settings container')
    a = ap.parse_args(argv)
    cfg = load_config()
    if a.larp:
        cfg['larp'] = a.larp
        save_config(cfg)
    if a.command == 'gui':
        from .gui import run
        return run()
    if not cfg.get('larp'):
        ap.error('give --larp "C:\\path\\to\\Larp" the first time')
    try:
        if a.command == 'pull':
            pull(cfg['larp'], harvest=a.from_export, force=a.force, include_settings=a.include_settings)
        else:
            push(cfg['larp'], force=a.force, include_settings=a.include_settings)
    except NeedsConfirm as e:
        print('\nSTOPPED: %s\nRun again with --force to do it anyway.' % e, file=sys.stderr)
        return 2
    except (SyncError, RuntimeError, OSError) as e:
        print('\nERROR: %s' % e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
