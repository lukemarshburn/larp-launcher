# Larp Launcher - GNU GPL v3; see LICENSE.
"""The launcher's settings, kept in %LOCALAPPDATA%\\LarpLauncher\\config.json."""
import json

from .sync import app_dir

DEFAULTS = {
    'larp': '',
    # Testing mode: nothing is ever written to the Xbox cloud (pushes and cloud restores are refused, and every
    # cloud connection is opened read-only). On by default; turning it off asks first.
    'testing_mode': True,
    'auto_pull': False,          # pull from the Xbox before each game start (off by default; never over a newer PC save)
    'config_version': 2,
    'auto_push': True,           # push to the Xbox after the game closes (never in testing mode)
    'include_settings': False,
    'use_larp_scripts': False,   # start series-x.cmd / series-s.cmd instead (the settings below are then ignored)
    # Larp updates from github.com/larpcity/larp/releases: 'auto' installs them (before playing, never while the
    # game runs), 'notify' asks, 'off' never checks.
    'larp_updates': 'notify',
    'larp_gpu': 'nvidia',        # which UPDATE zip: nvidia (windows) or amd (windows-amd)
    'larp_prerelease': False,    # also offer test (pre-release) builds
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
    if saved and saved.get('config_version', 1) < 2:         # v0.1/v0.2 pulled by default: switch that off once
        cfg['auto_pull'] = False
        cfg['config_version'] = 2
    if not isinstance(cfg.get('testing_mode'), bool):       # anything unreadable counts as testing mode on
        cfg['testing_mode'] = True
    if cfg.get('larp_updates') not in ('auto', 'notify', 'off'):
        cfg['larp_updates'] = 'notify'
    if cfg.get('larp_gpu') not in ('nvidia', 'amd'):
        cfg['larp_gpu'] = 'nvidia'
    return cfg


def save(cfg):
    tmp = path().with_suffix('.tmp')
    tmp.write_text(json.dumps(cfg, indent=2), encoding='utf-8')
    tmp.replace(path())