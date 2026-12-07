# Larp Launcher - GNU GPL v3; see LICENSE.
"""Starts Larp the way its own bin\\launch.ps1 does, with the launcher's settings added.

Larp's launch.ps1 removes every inherited LARP_* variable, and a Larp UPDATE zip replaces that file, so settings
can't be handed through series-x.cmd and lines added to launch.ps1 are lost on update. Larp's docs say variables
are inherited when larp.exe run is started directly, so this module does what launch.ps1 does (game-dir.txt,
options.ini, the same folders and switches, the same command line, logs\\play.log) and adds the settings on top.
The literal `$env:LARP_X = 'value'` lines of the installed launch.ps1 are read at each start, so defaults a new Larp
version adds there are kept."""
import os
import re
import subprocess
from pathlib import Path

GAME_EXE = 'game_scarlett_master.exe'
# what launch.ps1 sets as literals today (Larp v1.2.2), used when it can't be read
FALLBACK_SWITCHES = {'LARP_DS_TRIGGERS': '1', 'LARP_PROMPTS': 'auto', 'LARP_TRAINER': '1'}
# set from paths/options here, never taken from launch.ps1 or the extra lines
OWN = {'LARP_CACHE_DIR', 'LARP_DATA_DIR', 'LARP_DLSS_PATH', 'LARP_FSR_PATH', 'LARP_FRAME_RATE', 'LARP_GAME_DIR'}

# launcher setting -> (variable, {choice shown: value}); '' always means "leave it to the game"
SETTINGS = {
    'resolution': ('LARP_RESOLUTION', ['4k', '1440p', '1080p', '936p', '720p', '3440x1440', '5120x1440']),
    'display_mode': ('LARP_DISPLAY_MODE', ['windowed', 'borderless']),
    'upscaler': ('LARP_UPSCALER', ['dlss', 'fsr', 'dittosr', 'off']),
    'upscaler_scale': ('LARP_UPSCALER_SCALE', ['native', 'ultra quality', 'quality', 'balanced', 'performance',
                                               'ultra performance']),
    'frame_generation': ('LARP_FRAME_GENERATION', ['off', '2x', '3x', '4x']),
    'hdr': ('LARP_HDR', ['1', '0']),
    'hdr_paper_white': ('LARP_HDR_PAPER_WHITE', None),      # 80..500
    'hdr_max_nits': ('LARP_HDR_MAX_NITS', None),            # 200..10000
    'controls': ('LARP_CONTROLS', ['auto', 'mnk', 'pad']),
    'prompts': ('LARP_PROMPTS', ['auto', 'xbox', 'playstation', 'keys']),
    'perf_overlay': ('LARP_PERF_OVERLAY', ['small', 'medium', 'off']),
    'mfg_unlocker': ('LARP_MFG_UNLOCKER', ['1', '0']),
    'texture_detail': ('LARP_TEXTURE_DETAIL', ['0', '1', '2']),
}
RANGES = {'hdr_paper_white': (80, 500), 'hdr_max_nits': (200, 10000), 'stream_budget': (1, 9999999)}


class LaunchError(RuntimeError):
    pass


def game_dir(larp):
    f = Path(larp) / 'game-dir.txt'
    if not f.is_file():
        return None
    lines = f.read_text(encoding='utf-8-sig').strip().splitlines()
    return Path(lines[0].strip().strip('"')) if lines and lines[0].strip() else None


def set_game_dir(larp, folder):
    """What configure.ps1 does: write the game folder (the one with game_scarlett_master.exe) to game-dir.txt."""
    folder = Path(folder)
    if not (folder / GAME_EXE).is_file():
        raise LaunchError('There is no %s in %s.' % (GAME_EXE, folder))
    (Path(larp) / 'game-dir.txt').write_text(str(folder.resolve()) + '\n', encoding='utf-8')


def check_install(larp):
    """Problems that stop a start, as a list of messages (empty = ready)."""
    larp = Path(larp)
    out = []
    if not (larp / 'bin' / 'larp.exe').is_file():
        out.append('bin\\larp.exe is missing: choose the Larp folder (the one with series-x.cmd).')
    g = game_dir(larp)
    if g is None:
        out.append('No game folder set yet (game-dir.txt): choose the folder with %s.' % GAME_EXE)
    elif not (g / GAME_EXE).is_file():
        out.append('The game folder in game-dir.txt has no %s: %s' % (GAME_EXE, g))
    return out


def read_options_ini(larp):
    """launch.ps1's options.ini: frame_rate and stream_budget (defaults 60 and default)."""
    opt = {'frame_rate': '60', 'stream_budget': 'default'}
    f = Path(larp) / 'options.ini'
    if f.is_file():
        for line in f.read_text(encoding='utf-8-sig', errors='replace').splitlines():
            t = re.sub(r'[;#].*$', '', line).strip()
            if '=' in t:
                k, v = (x.strip().lower() for x in t.split('=', 1))
                if k in opt:
                    opt[k] = v
    return opt


def launch_ps1_switches(larp):
    """The literal $env:LARP_X = 'value' lines of the installed bin\\launch.ps1 (not commented out)."""
    f = Path(larp) / 'bin' / 'launch.ps1'
    try:
        text = f.read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return dict(FALLBACK_SWITCHES)
    found = {}
    for line in text.splitlines():
        m = re.match(r"\s*\$env:(LARP_[A-Z0-9_]+)\s*=\s*['\"]([^'\"]*)['\"]\s*$", line)
        if m and m.group(1) not in OWN:
            found[m.group(1)] = m.group(2)
    return found or dict(FALLBACK_SWITCHES)


def parse_extra(text):
    """LARP_X=value lines (blank lines and # comments skipped). Only LARP_ variables are taken."""
    out = {}
    for n, line in enumerate((text or '').splitlines(), 1):
        t = line.strip()
        if not t or t.startswith('#'):
            continue
        t = re.sub(r'^\$env:', '', t)
        if '=' not in t:
            raise LaunchError('Extra settings line %d is not NAME=value: %s' % (n, line))
        k, v = (x.strip() for x in t.split('=', 1))
        v = v.strip('\'"')
        if not re.fullmatch(r'LARP_[A-Z0-9_]+', k):
            raise LaunchError('Extra settings line %d: only LARP_ variables can be set (%s).' % (n, k))
        if k in OWN:
            raise LaunchError('Extra settings line %d: %s is set by the launcher itself.' % (n, k))
        out[k] = v
    return out


def build(larp, game, base_env=None):
    """(command list, environment, working folder, log path) for one start of Larp with settings game."""
    larp = Path(larp).resolve()
    problems = check_install(larp)
    if problems:
        raise LaunchError(' '.join(problems))
    title = game_dir(larp)
    assert title is not None                              # check_install refused a missing game-dir.txt
    title = title / GAME_EXE
    bin_ = larp / 'bin'
    opt = read_options_ini(larp)
    frame_rate = str(game.get('frame_rate') or opt['frame_rate'])
    if not (frame_rate.isdigit() and 1 <= int(frame_rate) <= 1000):
        raise LaunchError('Frame rate must be a number (30, 40 or 60), not %r.' % frame_rate)
    budget = str(game.get('stream_budget') or opt['stream_budget'])
    if budget != 'default' and not re.fullmatch(r'[1-9][0-9]{0,6}', budget):
        raise LaunchError('Stream budget must be "default" or a number of MB, not %r.' % budget)

    env = {k: v for k, v in (base_env if base_env is not None else os.environ).items() if not k.upper().startswith('LARP_')}
    env.update(LARP_CACHE_DIR=str(larp / 'cache'), LARP_DATA_DIR=str(larp / 'data'), LARP_FRAME_RATE=frame_rate,
               LARP_DLSS_PATH=str(bin_ / 'dlss'), LARP_FSR_PATH=str(bin_ / 'fsr'))
    env.update(launch_ps1_switches(larp))
    for key, (var, choices) in SETTINGS.items():
        v = str(game.get(key) or '').strip()
        if not v:
            continue
        if choices is not None and v not in choices:
            raise LaunchError('%s: %r is not one of %s.' % (key, v, ', '.join(choices)))
        if key in RANGES:
            lo, hi = RANGES[key]
            if not (v.isdigit() and lo <= int(v) <= hi):
                raise LaunchError('%s must be a number from %d to %d.' % (key, lo, hi))
        env[var] = v
    env.update(parse_extra(game.get('extra_env')))

    cmd = [str(bin_ / 'larp.exe'), 'run', str(title), '--execute']
    if game.get('console') == 'series-s':
        cmd += ['--console', 'series-s']
    if budget != 'default':
        cmd += ['--stream-budget', budget]
    cmd += ['--']
    if not game.get('intro'):
        cmd += ['-skipToIIS']
    for d in (larp / 'cache', larp / 'data', larp / 'logs'):
        d.mkdir(parents=True, exist_ok=True)
    return cmd, env, larp, larp / 'logs' / 'play.log'


def summary(cmd, env):
    """The settings a start uses, for the log (LARP_ variables only, folders left out)."""
    keys = sorted(k for k in env if k.startswith('LARP_') and k not in OWN - {'LARP_FRAME_RATE'})
    return ' '.join('%s=%s' % (k[5:].lower(), env[k]) for k in keys)


def start(larp, game, use_larp_scripts=False):
    """Start the game. Returns the Popen; its return code is larp.exe's exit code (wait on it)."""
    larp = Path(larp)
    flags = 0x08000000 if os.name == 'nt' else 0            # CREATE_NO_WINDOW: larp.exe opens its own window
    if use_larp_scripts:
        script = larp / ('series-s.cmd' if game.get('console') == 'series-s' else 'series-x.cmd')
        if not script.is_file():
            raise LaunchError('%s is missing.' % script)
        ps1 = larp / 'bin' / 'launch.ps1'
        args = ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(ps1)]
        if game.get('console') == 'series-s':
            args.append('-SeriesS')
        if game.get('intro'):
            args.append('-Intro')
        return subprocess.Popen(args, cwd=str(larp), creationflags=flags), None
    cmd, env, cwd, log = build(larp, game)
    out = open(log, 'wb')
    try:
        p = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
    finally:
        out.close()                                       # the child keeps its own handle
    return p, summary(cmd, env)


# exit codes worth naming, by their 32-bit value (Windows reports them unsigned, PowerShell and Larp's docs signed)
EXIT_HINTS = {
    0x887A0005: 'GPU device removed (0x887A0005 / -2005270523). Try Series S, a lower resolution, or delete cache\\.',
    0x80000003: 'Breakpoint (0x80000003 / -2147483645): often the NVIDIA shader heap. Run the NVIDIA fix in Settings.',
    0xC0000005: 'Access violation (0xC0000005 / -1073741819): a crash. Check logs\\play.log.',
}


def exit_hint(code):
    return EXIT_HINTS.get((code or 0) & 0xFFFFFFFF, '')


def nv_profile(larp, mb):
    """Larp's NVIDIA shader-heap fix (larp.exe nv-profile --mb N), run elevated (Windows asks first)."""
    exe = Path(larp) / 'bin' / 'larp.exe'
    if not exe.is_file():
        raise LaunchError('bin\\larp.exe is missing.')
    ps = ("Start-Process -FilePath '%s' -ArgumentList 'nv-profile','--mb','%d' -Verb RunAs -Wait"
          % (str(exe).replace("'", "''"), int(mb)))
    subprocess.run(['powershell', '-NoProfile', '-Command', ps], creationflags=0x08000000 if os.name == 'nt' else 0)