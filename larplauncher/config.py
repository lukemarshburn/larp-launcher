# Larp Launcher - GNU GPL v3; see LICENSE.
"""The launcher's settings, kept in %LOCALAPPDATA%\\LarpLauncher\\config.json."""
import json

from .sync import app_dir

DEFAULTS = {
    'larp': '',
    # Testing mode: nothing is ever written to the Xbox cloud (pushes and cloud restores are refused, and every
    # cloud connection is opened read-only). On by default; turning it off asks first.
    'testing_mode': True,
    'auto_pull': True,           # pull from the Xbox before each game start
    'auto_push': True,           # push to the Xbox after the game closes (never in testing mode)
    'include_settings': False,
    'use_larp_scripts': False,   # start series-x.cmd / series-s.cmd instead (the settings below are then ignored)
    'game': {
        'console': 'series-x',   # series-x | series-s
        'intro': False,          # launch.ps1 skips the intro (-skipToIIS) unless -Intro
        # each value below: '' = leave it to the game / F10 menu / options.ini
        'frame_rate': '', 'stream_budget': '', 'resolution': '', 'display_mode': '', 'upscaler': '',
        'upscaler_scale': '', 'frame_generation': '', 'hdr': '', 'hdr_paper_white': '', 'hdr_max_nits': '',
        'controls': '', 'prompts': '', 'perf_overlay': '', 'mfg_unlocker': '', 'texture_detail': '',
        'extra_env': '',         # more LARP_X=value lines, one per line
    },
}


def path():
    return app_dir() / 'config.json'


def load():
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        saved = json.loads(path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    for k, v in saved.items():
        if k == 'game' and isinstance(v, dict):
            cfg['game'].update({kk: vv for kk, vv in v.items() if kk in cfg['game']})
        elif k in cfg:
            cfg[k] = v
    if not isinstance(cfg.get('testing_mode'), bool):       # anything unreadable counts as testing mode on
        cfg['testing_mode'] = True
    return cfg


def save(cfg):
    tmp = path().with_suffix('.tmp')
    tmp.write_text(json.dumps(cfg, indent=2), encoding='utf-8')
    tmp.replace(path())
