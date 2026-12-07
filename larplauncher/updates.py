# Larp Launcher - GNU GPL v3; see LICENSE.
"""Larp updates from https://github.com/larpcity/larp/releases.

Check: the installed version comes from Larp\\BUILD.txt ("LARP v1.2.3 (UPDATE - Windows NVIDIA (main))"), or from
the record this module writes after an install. The newest release that has an UPDATE zip for the chosen GPU is the
candidate: NVIDIA takes `larp-vX-windows-UPDATE.zip` (or the older `-windows-nvidia-UPDATE.zip`), AMD only
`-windows-amd-UPDATE.zip` (AMD builds come out separately and later; a release without one is not for AMD).

Install: the download is checked against the SHA-256 GitHub publishes for the asset; every entry of the zip must sit
under Larp/ and stay inside the Larp folder; your data\\, cache\\, logs\\, mods\\, options.ini, controls.ini and
game-dir.txt are never written. Before anything is replaced, every file the update touches is zipped into a
rollback backup (and the zip checked); files are written to a temp name and swapped in, then read back."""
import hashlib
import json
import os
import re
import shutil
import ssl
import tempfile
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

REPO = 'larpcity/larp'
API = 'https://api.github.com/repos/%s/releases?per_page=40' % REPO
RECORD = '.larplauncher-larp.json'
PROTECTED_DIRS = ('data', 'cache', 'logs', 'mods', 'mfg')
PROTECTED_FILES = ('options.ini', 'controls.ini', 'game-dir.txt', RECORD)
ASSETS = {
    'nvidia': re.compile(r'-windows-(?:nvidia-)?UPDATE\.zip$', re.I),
    'amd': re.compile(r'-windows-amd-UPDATE\.zip$', re.I),
}


class UpdateError(RuntimeError):
    pass


def version_of(text):
    """(1, 2, 3) from 'v1.2.3', 'LARP v1.2.3 (...)', 'v1.1.12-amd.2' (the numbers before any suffix); None if none."""
    m = re.search(r'v?(\d+(?:\.\d+){1,3})', text or '')
    return tuple(int(x) for x in m.group(1).split('.')) if m else None


def show(v):
    return 'v' + '.'.join(map(str, v)) if v else 'unknown'


def fetch_json(url, timeout=20):
    req = urllib.request.Request(url, headers={'Accept': 'application/vnd.github+json',
                                               'User-Agent': 'LarpLauncher (+https://github.com/%s)' % REPO})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
            return json.loads(r.read())
    except Exception as e:
        raise UpdateError('Could not reach GitHub to check for Larp updates (%s).' % e) from None


def installed(larp):
    """{'version': tuple|None, 'label': str, 'source': 'BUILD.txt'|'record'|None}"""
    larp = Path(larp)
    b = larp / 'BUILD.txt'
    if b.is_file():
        first = b.read_text(encoding='utf-8-sig', errors='replace').strip().splitlines()[:1]
        v = version_of(first[0]) if first else None
        if v:
            return {'version': v, 'label': first[0].strip(), 'source': 'BUILD.txt'}
    r = larp / RECORD
    if r.is_file():
        try:
            rec = json.loads(r.read_text(encoding='utf-8'))
            return {'version': version_of(rec.get('tag')), 'label': rec.get('tag', ''), 'source': 'record'}
        except ValueError:
            pass
    return {'version': None, 'label': 'unknown (no BUILD.txt)', 'source': None}


def candidates(releases, gpu='nvidia', prerelease=False):
    """Releases with an UPDATE zip for gpu, newest version first."""
    pat = ASSETS[gpu]
    out = []
    for r in releases:
        if r.get('draft') or (r.get('prerelease') and not prerelease):
            continue
        v = version_of(r.get('tag_name'))
        asset = next((a for a in r.get('assets') or [] if pat.search(a.get('name', ''))
                      and not (gpu == 'nvidia' and '-amd-' in a['name'].lower())), None)
        if not v or not asset:
            continue
        digest = asset.get('digest') or ''
        out.append({'tag': r['tag_name'], 'version': v, 'name': r.get('name') or r['tag_name'],
                    'notes': r.get('body') or '', 'url': r.get('html_url'), 'published': r.get('published_at'),
                    'prerelease': bool(r.get('prerelease')), 'asset': asset['name'],
                    'download': asset['browser_download_url'], 'size': asset.get('size') or 0,
                    'sha256': digest[7:].lower() if digest.startswith('sha256:') else None})
    return sorted(out, key=lambda c: c['version'], reverse=True)


def check(larp, gpu='nvidia', prerelease=False, fetch=fetch_json):
    """{'installed', 'latest' (candidate or None), 'available' (bool)}"""
    inst = installed(larp)
    cands = candidates(fetch(API), gpu, prerelease)
    latest = cands[0] if cands else None
    available = bool(latest and (inst['version'] is None or latest['version'] > inst['version']))
    # an NVIDIA build installed while AMD is chosen (or the other way round): offer the right build even if older
    label = inst['label'].lower()
    other = 'amd' if gpu == 'nvidia' else 'nvidia'
    inst['wrong_gpu'] = bool(inst['source'] == 'BUILD.txt' and other in label and gpu not in label)
    if latest and inst['wrong_gpu'] and latest['version'] != inst['version']:
        available = True
    return {'installed': inst, 'latest': latest, 'available': available}


def download(cand, dest_dir, progress=None, opener=urllib.request.urlopen):
    """Download the release's UPDATE zip and check its SHA-256. Returns the path."""
    if not cand.get('sha256'):
        raise UpdateError('GitHub gives no SHA-256 for %s, so it cannot be checked; not installing it.' % cand['asset'])
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / cand['asset']
    part = path.with_suffix('.part')
    h, got = hashlib.sha256(), 0
    req = urllib.request.Request(cand['download'], headers={'User-Agent': 'LarpLauncher'})
    try:
        with opener(req, timeout=60) as r, open(part, 'wb') as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, cand['size'])
    except UpdateError:
        raise
    except Exception as e:
        part.unlink(missing_ok=True)
        raise UpdateError('Downloading %s failed (%s).' % (cand['asset'], e)) from None
    if h.hexdigest() != cand['sha256']:
        part.unlink(missing_ok=True)
        raise UpdateError('The download of %s does not match GitHub\'s SHA-256; it was deleted, nothing installed.'
                          % cand['asset'])
    os.replace(part, path)
    return path


def _plan(zf, larp):
    """(target path, zip member) for each file the update writes, after the safety checks."""
    larp = Path(larp).resolve()
    plan = []
    for info in zf.infolist():
        name = info.filename.replace('\\', '/')
        if info.is_dir() or name in ('INSTALL-UPDATE.txt',):
            continue
        if not name.startswith('Larp/'):
            raise UpdateError('Unexpected file in the update zip: %s' % name)
        rel = name[len('Larp/'):]
        parts = rel.split('/')
        if not rel or any(p in ('', '.', '..') for p in parts) or ':' in rel:
            raise UpdateError('Unsafe path in the update zip: %s' % name)
        if parts[0].lower() in PROTECTED_DIRS or (len(parts) == 1 and parts[0].lower() in PROTECTED_FILES):
            continue                                       # never touch the player's own files
        target = (larp / Path(*parts)).resolve()
        if larp not in target.parents:
            raise UpdateError('Unsafe path in the update zip: %s' % name)
        plan.append((target, info))
    if not any(t.name.lower() == 'larp.exe' for t, _ in plan):
        raise UpdateError('The update zip has no bin\\larp.exe; not a Larp update.')
    return plan


def install(larp, zip_path, cand, backups_dir, log=print, running=lambda: False):
    """Install an UPDATE zip over the Larp folder. Returns the rollback backup's path."""
    larp = Path(larp)
    if running():
        raise UpdateError('Larp is running. Quit the game before updating Larp.')
    if not (larp / 'bin' / 'larp.exe').is_file():
        raise UpdateError('%s is not a Larp folder (no bin\\larp.exe).' % larp)
    before = installed(larp)
    with zipfile.ZipFile(zip_path) as zf:
        if zf.testzip() is not None:
            raise UpdateError('The update zip is damaged.')
        plan = _plan(zf, larp)
        # rollback backup: every file the update replaces, plus the list of files it adds
        Path(backups_dir).mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        bpath = Path(backups_dir) / ('larp-update-%s-to-%s-%s.zip' % (show(before['version']), cand['tag'], stamp))
        added = []
        with zipfile.ZipFile(bpath, 'w', zipfile.ZIP_DEFLATED) as bz:
            for target, _ in plan:
                rel = target.relative_to(larp.resolve()).as_posix()
                if target.is_file():
                    bz.write(target, 'files/' + rel)
                else:
                    added.append(rel)
            bz.writestr('rollback.json', json.dumps({'kind': 'larp-update-rollback', 'from': show(before['version']),
                                                     'to': cand['tag'], 'added': added}, indent=2))
        with zipfile.ZipFile(bpath) as bz:
            if bz.testzip() is not None:
                raise UpdateError('The rollback backup could not be checked; nothing was changed.')
            for target, _ in plan:
                rel = target.relative_to(larp.resolve()).as_posix()
                if target.is_file() and bz.read('files/' + rel) != target.read_bytes():
                    raise UpdateError('The rollback backup does not match %s; nothing was changed.' % rel)
        log('Rollback backup made and checked: %s' % bpath)
        # write each file under a temp name, then swap it in; any failure puts the old files back
        done = 0
        try:
            for target, info in plan:
                target.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp = tempfile.mkstemp(dir=target.parent, prefix='.larpupd-')
                with os.fdopen(fd, 'wb') as out, zf.open(info) as src:
                    shutil.copyfileobj(src, out)
                os.replace(tmp, target)
                if target.read_bytes() != zf.read(info):
                    raise UpdateError('%s did not read back correctly.' % target)
                done += 1
            exe_sum = _build_txt_exe_sha(larp)
            if exe_sum and hashlib.sha256((larp / 'bin' / 'larp.exe').read_bytes()).hexdigest().upper() != exe_sum:
                raise UpdateError('bin\\larp.exe does not match the SHA-256 in BUILD.txt.')
        except Exception as e:
            log('Update failed (%s); putting the old files back...' % e)
            rollback(larp, bpath, log=log)
            raise UpdateError('The Larp update failed and was rolled back: %s' % e) from None
    (larp / RECORD).write_text(json.dumps({'tag': cand['tag'], 'asset': cand['asset'], 'sha256': cand['sha256'],
                                           'installed': datetime.now().isoformat(timespec='seconds'),
                                           'rollback': str(bpath)}, indent=2), encoding='utf-8')
    log('Larp updated %s -> %s (%d files). Your saves, settings and shader cache were not touched.'
        % (show(before['version']), cand['tag'], done))
    return bpath


def _build_txt_exe_sha(larp):
    b = Path(larp) / 'BUILD.txt'
    if b.is_file():
        m = re.search(r'larp\.exe SHA-256:\s*([0-9A-Fa-f]{64})', b.read_text(encoding='utf-8-sig', errors='replace'))
        return m.group(1).upper() if m else None
    return None


def rollback(larp, backup_zip, log=print, running=lambda: False):
    """Put back the files a Larp update replaced, and remove the files it added."""
    larp = Path(larp).resolve()
    if running():
        raise UpdateError('Larp is running. Quit the game first.')
    with zipfile.ZipFile(backup_zip) as bz:
        info = json.loads(bz.read('rollback.json'))
        if info.get('kind') != 'larp-update-rollback':
            raise UpdateError('That is not a Larp update rollback backup.')
        for name in bz.namelist():
            if not name.startswith('files/') or name.endswith('/'):
                continue
            target = (larp / name[len('files/'):]).resolve()
            if larp not in target.parents:
                raise UpdateError('Unsafe path in the backup: %s' % name)
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=target.parent, prefix='.larpupd-')
            with os.fdopen(fd, 'wb') as out:
                out.write(bz.read(name))
            os.replace(tmp, target)
        for rel in info.get('added', []):
            p = (larp / rel).resolve()
            if larp in p.parents and p.is_file():
                p.unlink()
                for d in p.parents:                     # folders the update made, now empty again
                    if d == larp or larp not in d.parents:
                        break
                    try:
                        d.rmdir()
                    except OSError:
                        break
    (larp / RECORD).unlink(missing_ok=True)
    log('Rolled back Larp %s -> %s.' % (info['to'], info['from']))
    return info['from']


def update_now(larp, gpu, prerelease, downloads_dir, backups_dir, log=print, running=lambda: False,
               fetch=fetch_json, opener=urllib.request.urlopen, result=None):
    """Check, download, verify and install the newest Larp UPDATE for gpu. Returns the installed candidate, or None
    when Larp is already up to date. result: a check() result to reuse."""
    res = result or check(larp, gpu, prerelease, fetch)
    if not res['available']:
        log('Larp is up to date (%s).' % show(res['installed']['version']))
        return None
    cand = res['latest']
    if running():
        raise UpdateError('Larp is running. Quit the game before updating Larp.')
    log('Downloading Larp %s (%s, %.1f MB)...' % (cand['tag'], cand['asset'], cand['size'] / 1e6))
    last = [0]

    def progress(got, total):
        if total and got - last[0] >= total / 5:
            last[0] = got
            log('  %d%%' % (100 * got // total))
    path = download(cand, downloads_dir, progress, opener)
    log('Download checked against GitHub\'s SHA-256.')
    install(larp, path, cand, backups_dir, log, running)
    path.unlink(missing_ok=True)
    return cand


def rollbacks(backups_dir):
    d = Path(backups_dir)
    return sorted(d.glob('larp-update-*.zip'), key=lambda p: p.stat().st_mtime, reverse=True) if d.is_dir() else []


def short_notes(text, limit=1800):
    t = re.sub(r'\n{3,}', '\n\n', (text or '').replace('\r', ''))
    return t if len(t) <= limit else t[:limit].rsplit('\n', 1)[0] + '\n...'
