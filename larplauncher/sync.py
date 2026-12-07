# Larp Launcher - GNU GPL v3; see LICENSE.
"""Pull: Xbox cloud -> Larp. Push: Larp -> Xbox cloud. Restore: put a backup back on either side.

Both sides keep the same containers and the same blob bytes (Larp runs the Xbox Series build, whose XGameSave
containers are what Connected Storage holds), so nothing is decrypted or converted: files are copied by container
and blob name.

Two checks run before anything is overwritten; either one stops the operation until the user confirms:
- Newer copy: for every story save that differs, the save time the game wrote into each copy's header is compared,
  and replacing a newer copy with an older one stops it.
- Sync state: what the last pull/push left on each side is remembered, so changes made since then on the side that
  would be overwritten (PC saves not pushed, or Xbox progress since the pull) stop it too, including containers
  that carry no save time (the Player profile).
Then a backup of the side about to be overwritten is written and checked by reading it back. If the backup can't be
made or doesn't check out, nothing is changed. Restore puts any backup back (backing up the current state first)."""
import json
import os
import subprocess
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from . import cloud as C
from . import saveinfo
from .larp import LarpSaves, find_data_dir, parse_manifest, sha, version_number

SETTINGS = 'SettingsProfileSettings'
SUFFIX = ',savedGame'
PREFERRED = ('Save Game Data', 'Save Game Header')
DEFAULT_SCID = '00000000-0000-0000-0000-00007952987a'


def app_dir():
    base = os.environ.get('LOCALAPPDATA') or str(Path.home() / '.local' / 'share')
    p = Path(base) / 'LarpLauncher'
    p.mkdir(parents=True, exist_ok=True)
    return p


def backups_dir():
    p = app_dir() / 'backups'
    p.mkdir(parents=True, exist_ok=True)
    return p


def stamp():
    return datetime.now().strftime('%Y%m%d-%H%M%S-%f')[:-3]


class SyncError(RuntimeError):
    pass


class NeedsConfirm(SyncError):
    """Something would be overwritten; run again with force=True if that is wanted."""


class TestingMode(SyncError):
    """Testing mode is on: nothing is written to the Xbox cloud."""


TESTING_MESSAGE = ('Testing mode is on, so nothing is sent to the Xbox. Your PC progress stays in Larp. '
                   'Turn testing mode off to push.')


def larp_running():
    if os.name != 'nt':
        return False
    try:
        out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq larp.exe', '/NH'], capture_output=True, text=True,
                             timeout=15, creationflags=0x08000000).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return 'larp.exe' in out.lower()


def wanted(name, include_settings):
    return include_settings or name != SETTINGS


def base_name(file_name):
    return file_name[:-len(SUFFIX)] if file_name.lower().endswith(SUFFIX.lower()) else None


def hashes(blobs):
    return {n: sha(b) for n, b in blobs.items()}


class State:
    def __init__(self, path):
        self.path = Path(path)
        self.data = json.loads(self.path.read_text(encoding='utf-8')) if self.path.is_file() else {}

    def save(self):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.data, indent=2), encoding='utf-8')
        os.replace(tmp, self.path)


# ------------------------------------------------------------------ backups, each read back before it counts
def backup_larp(larp, label, log):
    """Zip Larp's whole 7952987A/saves folder, then check every file in the zip against the folder."""
    try:
        path = larp.backup(backups_dir(), label)
    except OSError as e:
        raise SyncError('Could not back up the Larp saves (%s); nothing was changed.' % e) from None
    if path is None:
        log('No Larp saves to back up yet.')
        return None
    saves = larp.data_dir / '7952987A' / 'saves'
    try:
        with zipfile.ZipFile(path) as z:
            if z.testzip() is not None:
                raise SyncError('The Larp backup zip is damaged; nothing was changed.')
            names = set(z.namelist())
            for p in saves.rglob('*'):
                if p.is_file():
                    arc = (Path('7952987A') / 'saves' / p.relative_to(saves)).as_posix()
                    if arc not in names or z.read(arc) != p.read_bytes():
                        raise SyncError('The Larp backup does not match the saves (%s); nothing was changed.' % arc)
    except (OSError, zipfile.BadZipFile) as e:
        raise SyncError('Could not check the Larp backup (%s); nothing was changed.' % e) from None
    log('Larp saves backed up and checked: ' + str(path))
    return path


def save_cloud_copy(snap, label, meta, log):
    """Write every cloud container's files and an index to a new backup folder, then read them back."""
    dest = backups_dir() / ('cloud-%s-%s' % (label, stamp()))
    try:
        index = {}
        for name, c in snap.items():
            d = dest / name
            d.mkdir(parents=True, exist_ok=True)
            files = {}
            for i, (n, b) in enumerate(c['data'].items()):
                fn = '%02d.bin' % i
                (d / fn).write_bytes(b)
                files[n] = {'file': '%s/%s' % (name, fn), 'sha256': sha(b), 'size': len(b)}
            index[name] = {'fileName': c['fileName'], 'displayName': c['displayName'], 'etag': c['etag'],
                           'atoms': c['atoms'], 'files': files}
        (dest / 'index.json').write_text(json.dumps({'kind': 'larplauncher-cloud-backup', 'meta': meta,
                                                     'containers': index}, indent=2), encoding='utf-8')
        read_cloud_backup(dest)
    except (OSError, SyncError) as e:
        raise SyncError('Could not write the cloud backup (%s); nothing was changed.' % e) from None
    log('Cloud saves backed up and checked: ' + str(dest))
    return dest


def read_cloud_backup(folder):
    """{container: {blob: bytes}} from a cloud backup folder, every file checked against its recorded hash."""
    folder = Path(folder)
    idx = json.loads((folder / 'index.json').read_text(encoding='utf-8'))
    if idx.get('kind') != 'larplauncher-cloud-backup':
        raise SyncError('That folder is not a cloud backup made by this program.')
    out = {}
    for name, rec in idx['containers'].items():
        data = {}
        for n, f in rec['files'].items():
            b = (folder / f['file']).read_bytes()
            if sha(b) != f['sha256']:
                raise SyncError('The backup file %s is damaged.' % f['file'])
            data[n] = b
        out[name] = data
    return out


# ------------------------------------------------------------------ reading the cloud
def snapshot_live(storage, include_settings):
    """Every savedGame container in the cloud: {name: {'fileName', 'displayName', 'etag', 'atoms', 'data'}}."""
    out = {}
    for c in storage.list_containers():
        name = base_name(c['fileName'])
        if not name or not wanted(name, include_settings):
            continue
        _, atoms, etag = storage.manifest(c['fileName'])
        data = {n: storage.download(a) for n, a in atoms.items()}
        _, again, etag2 = storage.manifest(c['fileName'])
        if again != atoms or (etag and etag2 and etag != etag2):
            raise SyncError('%s changed in the cloud while downloading. Is GTA VI running on the Xbox? Close it and retry.' % name)
        out[name] = {'fileName': c['fileName'], 'displayName': c.get('displayName') or name,
                     'etag': etag or c.get('etag'), 'atoms': atoms, 'data': data}
    return out


def snapshot_harvest(folder, include_settings):
    """The same, from an export folder of ardax12's xbox-cloud-save-downloader (xbox-save-harvest.exe export)."""
    folder = Path(folder)
    m = json.loads((folder / 'export_manifest.json').read_text(encoding='utf-8'))
    if str(m.get('title_id')) != C.GTA6_TITLE_ID:
        raise SyncError('That export is not GTA VI (title id %s).' % m.get('title_id'))
    out = {}
    for b in m['blobs']:
        name = base_name(b['file_name'])
        if not name or not wanted(name, include_settings):
            continue
        data, atoms = {}, {}
        for a in b['atoms']:
            raw = (folder / a['raw_relative_path']).read_bytes()
            if sha(raw) != a['sha256']:
                raise SyncError('A file in the export is damaged: ' + a['raw_relative_path'])
            data[a['atom_name']], atoms[a['atom_name']] = raw, a['atom_id']
        out[name] = {'fileName': b['file_name'], 'displayName': b.get('display_name') or name, 'etag': b.get('etag'),
                     'atoms': atoms, 'data': data}
    return out, {'xuid': str(m.get('xuid') or ''), 'scid': str(m.get('scid') or '').lower(), 'pfn': m.get('pfn')}


def ordered(blob_names, existing):
    if existing and set(existing.blobs) == set(blob_names):
        return list(existing.blobs)
    first = [n for n in PREFERRED if n in blob_names]
    return first + sorted(n for n in blob_names if n not in first)


def compare(names, a_side, b_side, log, a_label='PC', b_label='Xbox'):
    """Log both copies of every container in names that differs; return (a_newer, b_newer): story slots where that
    side's copy has the later save time."""
    a_newer, b_newer = [], []
    w = max(len(a_label), len(b_label)) + 1
    for name in sorted(names):
        a, b = a_side.get(name), b_side.get(name)
        if a is not None and b is not None and hashes(a) == hashes(b):
            continue
        ia, ib = saveinfo.read(a or {}), saveinfo.read(b or {})
        if ia or ib:
            log('  %-9s %-*s %s' % (name, w, a_label + ':', ia.describe() if ia else 'none' if a is None else 'no save time'))
            log('  %-9s %-*s %s' % ('', w, b_label + ':', ib.describe() if ib else 'none' if b is None else 'no save time'))
        else:
            log('  %-9s differs (%s)' % (name, 'only on the %s side' % a_label if b is None else
                                         'only on the %s side' % b_label if a is None else 'no save time in it'))
        if saveinfo.newer(ia, ib):
            a_newer.append(name)
            log('  %-9s -> %s copy is newer' % ('', a_label))
        elif saveinfo.newer(ib, ia):
            b_newer.append(name)
            log('  %-9s -> %s copy is newer' % ('', b_label))
    return a_newer, b_newer


def open_cloud(log, xuid='', writable=False):
    from .broker import NativeBroker
    log('Signing in through the Xbox app...')
    with NativeBroker() as signin:
        target = C.discover(signin)
        xuid = signin.xuid
        log('Signed in as %s. Found %s.' % (signin.gamertag or xuid, target['name']))
    broker = NativeBroker(scid=target['scid'], xuid=xuid)
    meta = {'xuid': xuid, 'scid': target['scid'], 'pfn': target['pfn']}
    return broker, C.Storage(broker, target['scid'], target['pfn'], writable=writable), meta


# ------------------------------------------------------------------ pull
def pull(larp_folder, *, harvest=None, force=False, include_settings=False, log=print, connect=None,
         skip_if_pc_newer=False):
    """Cloud (or an ardax12 export folder) -> Larp. Returns a summary string.
    skip_if_pc_newer: when any PC save is newer than the Xbox copy, pull nothing at all (not even with force) and
    return a message saying so; Play uses this so the PC save is never replaced by an older Xbox one."""
    if larp_running():
        raise SyncError('Larp is running. Quit GTA VI on the PC first.')
    data_dir = find_data_dir(larp_folder)
    if harvest:
        log('Reading the export folder...')
        snap, meta = snapshot_harvest(harvest, include_settings)
    else:
        broker, storage, meta = connect() if connect else open_cloud(log)
        try:
            log('Downloading your GTA VI cloud saves...')
            snap = snapshot_live(storage, include_settings)
        finally:
            broker.close()
    if not snap:
        raise SyncError('No GTA VI saves were found in the Xbox cloud for this account.')

    larp = LarpSaves(data_dir, meta['scid'] or DEFAULT_SCID)
    state = State(app_dir() / 'state.json')
    have = larp.containers()
    local = {n: c.read() for n, c in have.items()}
    cloud = {n: c['data'] for n, c in snap.items()}
    known = state.data.get('containers', {}) if state.data.get('larpRoot') == str(larp.root) else {}
    to_write = [n for n in cloud if n not in local or hashes(local[n]) != hashes(cloud[n])]
    if not to_write:
        msg = 'Larp already has the same saves as the Xbox.'
        log(msg)
        _remember_pull(state, larp, meta, snap, known)
        return msg

    log('Comparing (PC = Larp now, Xbox = cloud):')
    pc_newer, _ = compare(to_write, local, cloud, log)
    unsynced = [n for n in to_write if n in local and hashes(local[n]) != (known.get(n) or {}).get('larp')
                and n not in pc_newer]
    if pc_newer and skip_if_pc_newer:
        msg = 'Not pulling: the PC save is newer than the Xbox one (%s). Playing with the PC save.' % ', '.join(pc_newer)
        log(msg)
        return msg
    stop = []
    if pc_newer:
        stop.append('the PC copy is NEWER for: %s' % ', '.join(pc_newer))
    if unsynced:
        stop.append('these PC saves changed since the last sync and were not pushed: %s' % ', '.join(unsynced))
    if stop and not force:
        raise NeedsConfirm('Pulling would overwrite PC progress (%s). Push first to keep it, or pull anyway; '
                           'a checked backup of the Larp saves is made first.' % '; '.join(stop))
    backup_larp(larp, 'before-pull', log)
    save_cloud_copy(snap, 'pulled', meta, log)
    written = []
    for name in to_write:
        c, ex = snap[name], have.get(name)
        names = ordered(list(c['data']), ex)
        v = larp.write(name, ex.display if ex else c['displayName'], {n: c['data'][n] for n in names})
        if hashes(larp.containers()[name].read()) != hashes(c['data']):
            raise SyncError('%s did not read back correctly from Larp. Restore the backup made just now.' % name)
        written.append('%s (v%d)' % (name, v))
    _remember_pull(state, larp, meta, snap, known)
    msg = 'Pulled into Larp and checked: ' + ', '.join(written)
    log(msg)
    return msg


def _remember_pull(state, larp, meta, snap, known):
    new = dict(known)
    for name, c in snap.items():
        new[name] = {'fileName': c['fileName'], 'etag': c['etag'], 'atoms': c['atoms'], 'larp': hashes(c['data'])}
    state.data = {'larpRoot': str(larp.root), 'xuid': meta.get('xuid'), 'scid': meta.get('scid'), 'pfn': meta.get('pfn'),
                  'lastPull': stamp(), 'lastPush': state.data.get('lastPush'), 'containers': new}
    state.save()


# ------------------------------------------------------------------ push
def _upload(storage, before, desired, log, on_done):
    """Replace the files of existing cloud containers with desired ({name: {blob: bytes}}). Each container is updated
    all-or-nothing (If-Match on its version), read back, then on_done(name, etag, atoms) records it."""
    count = 0
    for name, blobs in sorted(desired.items()):
        cur = before.get(name)
        if not cur:
            log('  skipped %s: the Xbox cloud has no such save to replace.' % name)
            continue
        if set(cur['atoms']) != set(blobs):
            log('  skipped %s: its files differ from the cloud\'s (%s vs %s).' % (name, sorted(blobs), sorted(cur['atoms'])))
            continue
        if hashes(blobs) == hashes(cur['data']):
            continue
        atoms = dict(cur['atoms'])
        for bn, data in blobs.items():
            if sha(data) == sha(cur['data'][bn]):
                continue
            new = str(uuid.uuid4()).upper()
            log('  uploading %s / %s (%d bytes)...' % (name, bn, len(data)))
            storage.upload_atom(new, data)
            atoms[bn] = new + ',binary'
        _, latest, etag = storage.manifest(cur['fileName'])
        if latest != cur['atoms']:
            raise SyncError('%s changed in the cloud during the upload; stopped before replacing it.' % name)
        storage.update({'fileName': cur['fileName'], 'displayName': cur['displayName']}, atoms, etag or cur['etag'])
        _, back, new_etag = storage.manifest(cur['fileName'])
        bare = {k: v.split(',')[0].lower() for k, v in atoms.items()}
        if {k: v.split(',')[0].lower() for k, v in back.items()} != bare:
            raise SyncError('%s: the cloud did not take the new files.' % name)
        for bn, a in back.items():
            if sha(storage.download(a)) != sha(blobs[bn]):
                raise SyncError('%s: reading %s back from the cloud gave different bytes.' % (name, bn))
        on_done(name, new_etag, back)
        count += 1
        log('  %s: uploaded and checked.' % name)
    return count


def push(larp_folder, *, testing=True, force=False, include_settings=False, log=print, connect=None):
    """Larp -> cloud, for the containers that differ. testing=True (the default) refuses before connecting."""
    if testing:
        raise TestingMode(TESTING_MESSAGE)
    if larp_running():
        raise SyncError('Larp is running. Quit GTA VI on the PC first.')
    state = State(app_dir() / 'state.json')
    first = not state.data.get('containers')
    larp = LarpSaves(find_data_dir(larp_folder), state.data.get('scid') or DEFAULT_SCID)
    if not first and str(larp.root) != state.data.get('larpRoot'):
        raise SyncError('This is not the Larp folder the last pull went to (%s).' % state.data.get('larpRoot'))
    local = {n: c.read() for n, c in larp.containers().items() if wanted(n, include_settings)}
    if not local:
        raise SyncError('No GTA VI saves were found in Larp under ' + str(larp.root))
    known = state.data.get('containers', {})
    if not first and all(n in known and hashes(b) == known[n]['larp'] for n, b in local.items()):
        msg = 'Nothing to push: the Larp saves are the same as at the last sync.'
        log(msg)
        return msg

    broker, storage, meta = connect() if connect else open_cloud(log, state.data.get('xuid') or '', writable=True)
    if state.data.get('xuid') and meta['xuid'] != state.data['xuid']:
        broker.close()
        raise SyncError('The Xbox app is signed in to a different account than the one you pulled from.')
    count = 0
    try:
        storage.acquire_lock()
        try:
            log('Reading the cloud saves...')
            before = snapshot_live(storage, True)
            cloud = {n: c['data'] for n, c in before.items()}
            for n in local:
                if n not in cloud:
                    log('  skipped %s: it exists only on the PC; the Xbox cloud has no such save to replace.' % n)
            changed = {n: b for n, b in local.items() if n in cloud and hashes(b) != hashes(cloud[n])}
            if not changed:
                msg = 'Nothing to push: the Xbox cloud already has the same saves as Larp.'
                log(msg)
                return msg
            log('Comparing (PC = Larp, Xbox = cloud now):')
            _, xbox_newer = compare(changed, local, cloud, log)
            moved = [n for n in changed if n not in xbox_newer and before[n]['etag'] != (known.get(n) or {}).get('etag')]
            stop = []
            if xbox_newer:
                stop.append('the Xbox copy is NEWER for: %s' % ', '.join(xbox_newer))
            if moved and not first:
                stop.append('the Xbox saved these since your last pull: %s' % ', '.join(moved))
            if first:
                stop.append('there has been no pull yet, so every Xbox save that differs from the PC one is replaced')
            if stop and not force:
                raise NeedsConfirm('Pushing would overwrite Xbox progress (%s). Pull first to keep it, or push '
                                   'anyway; a checked backup of the cloud saves is made first.' % '; '.join(stop))
            save_cloud_copy(before, 'before-push', meta, log)
            if first:   # the cloud as it is now is the base
                known = {n: {'fileName': c['fileName'], 'etag': c['etag'], 'atoms': c['atoms'],
                             'larp': hashes(c['data'])} for n, c in before.items()}
                state.data.update(larpRoot=str(larp.root), xuid=meta['xuid'], scid=meta['scid'], pfn=meta['pfn'],
                                  containers=known)
                state.save()

            def done(n, etag, atoms):
                known[n] = {'fileName': before[n]['fileName'], 'etag': etag, 'atoms': atoms, 'larp': hashes(local[n])}
                state.data['containers'] = known
                state.data['lastPush'] = stamp()
                state.save()
            count = _upload(storage, before, changed, log, done)
        finally:
            try:
                storage.release_lock(count > 0)
            except Exception as e:      # the lock expires by itself; say so but keep the real outcome
                log('  (releasing the cloud lock failed: %s)' % e)
    finally:
        broker.close()
    msg = 'Pushed to the Xbox cloud. Start GTA VI on the Xbox and let it sync.' if count else 'Nothing was pushed.'
    log(msg)
    return msg


# ------------------------------------------------------------------ restore
def list_backups():
    """Newest first: (path, kind 'larp'|'cloud', label)."""
    out = []
    for p in backups_dir().iterdir():
        if p.is_file() and p.name.startswith('larp-saves-') and p.suffix == '.zip':
            out.append((p, 'larp', p.stem[len('larp-saves-'):]))
        elif p.is_dir() and (p / 'index.json').is_file():
            out.append((p, 'cloud', p.name[len('cloud-'):]))
    return sorted(out, key=lambda x: x[0].stat().st_mtime, reverse=True)


def restore(larp_folder, backup, *, testing=True, force=False, log=print, connect=None):
    """Put a backup back: a larp-saves-*.zip into Larp, or a cloud-* folder into the Xbox cloud. The side being
    restored is backed up and checked first, so a restore can be undone the same way. Asks (NeedsConfirm) first."""
    backup = Path(backup)
    if larp_running():
        raise SyncError('Larp is running. Quit GTA VI on the PC first.')
    state = State(app_dir() / 'state.json')
    show = lambda s: log(s)    # noqa: E731
    if backup.is_file() and backup.suffix.lower() == '.zip':
        larp = LarpSaves(find_data_dir(larp_folder), state.data.get('scid') or DEFAULT_SCID)
        saved = _read_larp_zip(backup)
        have = {n: c for n, c in larp.containers().items()}
        todo = {n: v for n, v in saved.items() if n not in have or hashes(have[n].read()) != hashes(v[1])}
        if not todo:
            msg = 'Larp already has the saves in that backup.'
            log(msg)
            return msg
        log('Restoring into Larp (backup vs Larp now):')
        compare(todo, {n: b for n, (_, b) in todo.items()}, {n: c.read() for n, c in have.items()}, show,
                'backup', 'now')
        if not force:
            raise NeedsConfirm('Restore %d Larp save(s) from %s? The current Larp saves are backed up first.'
                               % (len(todo), backup.name))
        backup_larp(larp, 'before-restore', log)
        for n, (display, blobs) in sorted(todo.items()):
            v = larp.write(n, display, blobs)
            log('  %s restored (v%d)' % (n, v))
        msg = 'Restored %d Larp save(s) from %s.' % (len(todo), backup.name)
        log(msg)
        return msg
    if not (backup / 'index.json').is_file():
        raise SyncError('Choose a larp-saves-*.zip (Larp backup) or a cloud-* folder (Xbox backup).')
    if testing:
        raise TestingMode('Testing mode is on, so an Xbox backup cannot be restored to the cloud. '
                          'PC backups (larp-saves-*.zip) can still be restored.')
    desired = read_cloud_backup(backup)
    broker, storage, meta = connect() if connect else open_cloud(log, state.data.get('xuid') or '', writable=True)
    count = 0
    try:
        storage.acquire_lock()
        try:
            before = snapshot_live(storage, True)
            now = {n: c['data'] for n, c in before.items()}
            todo = {n: b for n, b in desired.items() if n in now and hashes(b) != hashes(now[n])}
            if not todo:
                msg = 'The Xbox cloud already has the saves in that backup.'
                log(msg)
                return msg
            log('Restoring into the Xbox cloud (backup vs cloud now):')
            compare(todo, todo, now, show, 'backup', 'now')
            if not force:
                raise NeedsConfirm('Restore %d Xbox cloud save(s) from %s? The current cloud saves are backed up '
                                   'first.' % (len(todo), backup.name))
            save_cloud_copy(before, 'before-restore', meta, log)
            known = state.data.get('containers', {})

            def done(n, etag, atoms):
                if n in known:      # the PC side is unchanged: a later pull brings the restored save down
                    known[n].update(etag=etag, atoms=atoms)
                    state.save()
            count = _upload(storage, before, todo, log, done)
        finally:
            try:
                storage.release_lock(count > 0)
            except Exception as e:
                log('  (releasing the cloud lock failed: %s)' % e)
    finally:
        broker.close()
    msg = 'Restored %d Xbox cloud save(s) from %s.' % (count, backup.name)
    log(msg)
    return msg


def _read_larp_zip(path):
    """{container: (display, {blob: bytes})} from a larp-saves zip: each container's newest complete version."""
    best = {}
    try:
        with zipfile.ZipFile(path) as z:
            if z.testzip() is not None:
                raise SyncError('That backup zip is damaged.')
            versions = {}
            for n in z.namelist():
                parts = n.split('/')
                if len(parts) >= 3 and parts[-1] and '~' in parts[-3] and version_number(parts[-2]) is not None:
                    versions.setdefault(('/'.join(parts[:-1])), {})[parts[-1]] = n
            for folder, fs in versions.items():
                names = parse_manifest(z.read(fs['manifest'])) if 'manifest' in fs else None
                if not names or not all(str(i) in fs for i in range(len(names) - 2)):
                    continue
                num = version_number(folder.rsplit('/', 1)[1])
                if names[0] not in best or num > best[names[0]][0]:
                    best[names[0]] = (num, names[1], {b: z.read(fs[str(i)]) for i, b in enumerate(names[2:])})
    except zipfile.BadZipFile:
        raise SyncError('That file is not a backup zip.') from None
    if not best:
        raise SyncError('No saves were found in that zip.')
    return {n: (d, b) for n, (_, d, b) in best.items()}