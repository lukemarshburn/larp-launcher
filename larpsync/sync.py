# Larp Xbox Sync - GNU GPL v3; see LICENSE.
"""Pull: Xbox cloud -> Larp. Push: Larp -> Xbox cloud.

Both sides keep the same containers and the same blob bytes (Larp runs the Xbox Series build, whose XGameSave
containers are what Connected Storage holds), so nothing is decrypted or converted: files are copied by container
and blob name. A state file remembers what the last pull or push left on each side, so:
- a pull refuses to overwrite Larp saves that were changed since and not pushed, and
- a push refuses to overwrite cloud saves the Xbox changed since (its version tag moved),
unless forced. Every pull zips Larp's saves first; every push downloads a full copy of the cloud saves first."""
import json
import os
import subprocess
import uuid
from datetime import datetime
from pathlib import Path

from . import cloud as C
from .larp import LarpSaves, find_data_dir, sha

SETTINGS = 'SettingsProfileSettings'
SUFFIX = ',savedGame'
PREFERRED = ('Save Game Data', 'Save Game Header')


def app_dir():
    base = os.environ.get('LOCALAPPDATA') or str(Path.home() / '.local' / 'share')
    p = Path(base) / 'LarpXboxSync'
    p.mkdir(parents=True, exist_ok=True)
    return p


def stamp():
    return datetime.now().strftime('%Y%m%d-%H%M%S')


class SyncError(RuntimeError):
    pass


class NeedsConfirm(SyncError):
    """Something would be overwritten; run again with force=True if that is wanted."""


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


class State:
    def __init__(self, path):
        self.path = Path(path)
        self.data = json.loads(self.path.read_text(encoding='utf-8')) if self.path.is_file() else {}

    def save(self):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.data, indent=2), encoding='utf-8')
        os.replace(tmp, self.path)


# ------------------------------------------------------------------ reading the cloud
def snapshot_live(storage, include_settings, log):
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
        log('  cloud: %s (%s)' % (name, ', '.join('%s %d B' % (n, len(b)) for n, b in data.items())))
    return out


def snapshot_harvest(folder, include_settings, log):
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
        log('  export: %s (%s)' % (name, ', '.join('%s %d B' % (n, len(x)) for n, x in data.items())))
    return out, {'xuid': str(m.get('xuid') or ''), 'scid': str(m.get('scid') or '').lower(), 'pfn': m.get('pfn')}


def save_cloud_copy(snap, dest, meta):
    dest = Path(dest)
    for name, c in snap.items():
        d = dest / name
        d.mkdir(parents=True, exist_ok=True)
        for n, b in c['data'].items():
            (d / (n.replace('/', '_') + '.bin')).write_bytes(b)
    (dest / 'index.json').write_text(json.dumps({
        'meta': meta, 'containers': {k: {kk: v for kk, v in c.items() if kk != 'data'} for k, c in snap.items()}},
        indent=2), encoding='utf-8')
    return dest


def ordered(blob_names, existing):
    if existing and set(existing.blobs) == set(blob_names):
        return list(existing.blobs)
    first = [n for n in PREFERRED if n in blob_names]
    return first + sorted(n for n in blob_names if n not in first)


# ------------------------------------------------------------------ pull
def pull(larp_folder, *, harvest=None, force=False, include_settings=False, log=print, connect=None):
    """Cloud (or an ardax12 export folder) -> Larp. Returns a summary string."""
    if larp_running():
        raise SyncError('Larp is running. Quit GTA VI on the PC first.')
    data_dir = find_data_dir(larp_folder)
    home = app_dir()
    if harvest:
        log('Reading the export folder...')
        snap, meta = snapshot_harvest(harvest, include_settings, log)
    else:
        broker, storage, meta = connect() if connect else open_cloud(log)
        try:
            log('Downloading your GTA VI cloud saves...')
            snap = snapshot_live(storage, include_settings, log)
        finally:
            broker.close()
    if not snap:
        raise SyncError('No GTA VI saves were found in the Xbox cloud for this account.')
    copy = save_cloud_copy(snap, home / 'backups' / ('cloud-%s' % stamp()), meta)
    log('Cloud copy kept in ' + str(copy))

    larp = LarpSaves(data_dir, meta['scid'] or ('00000000-0000-0000-0000-00007952987a'))
    state = State(home / 'state.json')
    have = larp.containers()
    known = state.data.get('containers', {}) if state.data.get('larpRoot') == str(larp.root) else {}
    # PC progress that a pull would overwrite: changed since the last sync, or (first time) different from the cloud
    risky = []
    for name, c in snap.items():
        ex = have.get(name)
        if not ex:
            continue
        local = ex.hashes()
        if local == {n: sha(b) for n, b in c['data'].items()}:
            continue
        base = known.get(name, {}).get('larp')
        if base is None or local != base:
            risky.append(name)
    if risky and not force:
        raise NeedsConfirm('These Larp saves have PC progress that is not on the Xbox: %s. Pulling replaces them '
                           'with the Xbox versions (a backup is kept). Push first to keep them.' % ', '.join(risky))
    zipped = larp.backup(home / 'backups', 'before-pull')
    if zipped:
        log('Larp saves backed up to ' + str(zipped))

    written = []
    new_state = {}
    for name, c in snap.items():
        ex = have.get(name)
        hashes = {n: sha(b) for n, b in c['data'].items()}
        if not ex or ex.hashes() != hashes:
            names = ordered(list(c['data']), ex)
            v = larp.write(name, ex.display if ex else c['displayName'], {n: c['data'][n] for n in names}, ex)
            written.append('%s (v%d)' % (name, v))
        new_state[name] = {'fileName': c['fileName'], 'etag': c['etag'], 'atoms': c['atoms'], 'larp': hashes}
    # keep the record of containers this pull didn't see (e.g. settings when they are left out)
    for name, rec in known.items():
        new_state.setdefault(name, rec)
    state.data = {'larpRoot': str(larp.root), 'xuid': meta.get('xuid'), 'scid': meta.get('scid'), 'pfn': meta.get('pfn'),
                  'lastPull': stamp(), 'lastPush': state.data.get('lastPush'), 'containers': new_state}
    state.save()
    msg = ('Pulled into Larp: ' + ', '.join(written)) if written else 'Larp already had the same saves as the Xbox.'
    log(msg)
    log('Larp save folder: ' + str(larp.root))
    return msg


# ------------------------------------------------------------------ push
def open_cloud(log, xuid=''):
    from .broker import NativeBroker
    log('Signing in through the Xbox app...')
    with NativeBroker() as signin:
        target = C.discover(signin)
        xuid = signin.xuid
        log('Signed in as %s. Found %s.' % (signin.gamertag or xuid, target['name']))
    broker = NativeBroker(scid=target['scid'], xuid=xuid)
    meta = {'xuid': xuid, 'scid': target['scid'], 'pfn': target['pfn']}
    return broker, C.Storage(broker, target['scid'], target['pfn']), meta


def push(larp_folder, *, force=False, include_settings=False, log=print, connect=None):
    """Larp -> cloud, for the containers that changed on the PC since the last pull or push."""
    if larp_running():
        raise SyncError('Larp is running. Quit GTA VI on the PC first.')
    home = app_dir()
    state = State(home / 'state.json')
    first = not state.data.get('containers')
    if first and not force:
        raise NeedsConfirm('There has been no pull yet, so the program cannot tell whether the Xbox has newer '
                           'progress. Pushing now replaces every Xbox cloud save that differs from the PC one '
                           '(a cloud copy is kept first).')
    larp = LarpSaves(find_data_dir(larp_folder), state.data.get('scid') or '00000000-0000-0000-0000-00007952987a')
    if not first and str(larp.root) != state.data.get('larpRoot'):
        raise SyncError('This is not the Larp folder the last pull went to (%s).' % state.data.get('larpRoot'))
    known = state.data.get('containers', {})
    local = {n: c for n, c in larp.containers().items() if wanted(n, include_settings)}
    if not local:
        raise SyncError('No GTA VI saves were found in Larp under ' + str(larp.root))

    def find_changed():
        out = {}
        for name, c in local.items():
            if name not in known:
                log('  skipped %s: it is new on the PC and the Xbox cloud has no such save to replace.' % name)
            elif c.hashes() != known[name]['larp']:
                out[name] = c
        return out
    if not first:
        changed = find_changed()
        if not changed:
            msg = 'Nothing to push: the Larp saves are the same as at the last sync.'
            log(msg)
            return msg
        log('Changed on the PC: ' + ', '.join(sorted(changed)))

    broker, storage, meta = connect() if connect else open_cloud(log, state.data.get('xuid') or '')
    if state.data.get('xuid') and meta['xuid'] != state.data['xuid']:
        broker.close()
        raise SyncError('The Xbox app is signed in to a different account than the one you pulled from.')
    uploaded = False
    try:
        storage.acquire_lock()
        try:
            log('Keeping a copy of the cloud saves before replacing them...')
            before = snapshot_live(storage, True, lambda *_: None)
            copy = save_cloud_copy(before, home / 'backups' / ('cloud-before-push-%s' % stamp()), meta)
            log('Cloud copy kept in ' + str(copy))
            if first:   # the cloud as it is now is the base: every PC save that differs from it is pushed
                known = {n: {'fileName': c['fileName'], 'etag': c['etag'], 'atoms': c['atoms'],
                             'larp': {b: sha(x) for b, x in c['data'].items()}} for n, c in before.items()}
                state.data.update(larpRoot=str(larp.root), xuid=meta['xuid'], scid=meta['scid'], pfn=meta['pfn'])
                changed = find_changed()
                state.data['containers'] = known
                state.save()
                log('Different on the PC: ' + (', '.join(sorted(changed)) or 'nothing'))
            conflicts = [n for n in changed if n in before and before[n]['etag'] != known[n]['etag']]
            if conflicts and not force:
                raise NeedsConfirm('The Xbox saved newer progress since your last pull: %s. Pushing replaces it with '
                                   'the PC version (a cloud copy was just kept).' % ', '.join(conflicts))
            for name, c in sorted(changed.items()):
                cur = before.get(name)
                blobs = c.read()
                if not cur:
                    log('  skipped %s: not in the Xbox cloud.' % name)
                    continue
                if set(cur['atoms']) != set(blobs):
                    log('  skipped %s: its files differ from the cloud\'s (%s vs %s).' % (
                        name, sorted(blobs), sorted(cur['atoms'])))
                    continue
                atoms = dict(cur['atoms'])
                for bn, data in blobs.items():
                    if sha(data) == sha(cur['data'][bn]):
                        continue
                    new = str(uuid.uuid4()).upper()
                    log('  uploading %s / %s (%d bytes)...' % (name, bn, len(data)))
                    storage.upload_atom(new, data)
                    atoms[bn] = new + ',binary'
                container = {'fileName': cur['fileName'], 'displayName': cur['displayName']}
                _, latest, etag = storage.manifest(cur['fileName'])
                if latest != cur['atoms']:
                    raise SyncError('%s changed in the cloud during the push; stopped before replacing it.' % name)
                storage.update(container, atoms, etag or cur['etag'])
                uploaded = True
                _, back, new_etag = storage.manifest(cur['fileName'])
                if {k: v.split(',')[0].lower() for k, v in back.items()} != {k: v.split(',')[0].lower() for k, v in atoms.items()}:
                    raise SyncError('%s: the cloud did not take the new files.' % name)
                for bn, a in back.items():
                    if sha(storage.download(a)) != sha(blobs[bn]):
                        raise SyncError('%s: reading %s back from the cloud gave different bytes.' % (name, bn))
                known[name] = {'fileName': cur['fileName'], 'etag': new_etag, 'atoms': back,
                               'larp': {n: sha(b) for n, b in blobs.items()}}
                state.data['containers'] = known
                state.data['lastPush'] = stamp()
                state.save()
                log('  %s: pushed and verified.' % name)
        finally:
            try:
                storage.release_lock(uploaded)
            except Exception as e:      # the lock expires by itself; say so but keep the real outcome
                log('  (releasing the cloud lock failed: %s)' % e)
    finally:
        broker.close()
    msg = 'Pushed to the Xbox cloud. Start GTA VI on the Xbox and let it sync.' if uploaded else 'Nothing was pushed.'
    log(msg)
    return msg