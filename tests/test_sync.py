"""End-to-end tests against an in-memory fake of Xbox Connected Storage and the broker pipe (no network)."""
import base64
import json
import struct
import zipfile
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from larplauncher import cloud as C, larp as L, sync as S  # noqa: E402

XUID = '2535400000000001'
SCID = '00000000-0000-0000-0000-00007952987a'
PFN = 'TakeTwoInteractive.GTAVI_abc123'


def asav(t, title='Mission', slot='SARC0015', pct=12.5, body=b''):
    """A story save with a real ASAV header layout (saveinfo offsets) and an arbitrary body."""
    b = bytearray(0x170)
    b[:4] = b'ASAV'
    struct.pack_into('<I', b, 4, 2)
    struct.pack_into('<Q', b, 0x20, t)
    enc = title.encode('utf-16-le')
    b[0x28:0x28 + len(enc)] = enc
    b[0x128:0x128 + len(slot)] = slot.encode()
    struct.pack_into('<f', b, 0x158, pct)
    return bytes(b) + body


T0 = 1765000000          # 2025-12-06


class FakeCloud:
    def __init__(self):
        self.atoms, self.blocks, self.containers, self.n, self.lock = {}, {}, {}, 0, None
        self.requests = []

    def put(self, name, blobs, display=None):
        ids = {}
        for bn, data in blobs.items():
            i = os.urandom(16).hex().upper()
            i = '%s-%s-%s-%s-%s' % (i[:8], i[8:12], i[12:16], i[16:20], i[20:])
            self.atoms[i] = data
            ids[bn] = i + ',binary'
        self.n += 1
        self.containers[name + ',savedGame'] = {'displayName': display or name, 'etag': '"%d"' % self.n, 'atoms': ids}

    def blobs(self, name):
        c = self.containers[name + ',savedGame']
        return {bn: self.atoms[a.split(',')[0]] for bn, a in c['atoms'].items()}


class FakeBroker:
    def __init__(self, cloud):
        self.cloud, self.xuid, self.gamertag, self.closed = cloud, XUID, 'Vultrize', False

    def close(self):
        self.closed = True

    def exchange(self, p):
        c = self.cloud
        method, url = p['method'], p['url']
        body = base64.b64decode(p['body_base64'])
        h = p['headers']
        c.requests.append((method, url))
        u = urlsplit(url)
        q = parse_qs(u.query)
        root = '/connectedstorage/users/xuid(%s)/scids/%s' % (XUID, SCID)

        def ok(obj=None, status=200, headers=None):
            raw = json.dumps(obj).encode() if obj is not None else b''
            return {'status': status, 'headers': headers or {}, 'body_base64': base64.b64encode(raw).decode()}
        if u.hostname == 'titlehub.xboxlive.com':
            return ok({'titles': [{'titleId': '1', 'name': 'Other'},
                                  {'titleId': C.GTA6_TITLE_ID, 'name': 'Grand Theft Auto VI', 'pfn': PFN,
                                   'serviceConfigId': SCID}]})
        assert u.path.startswith(root), u.path
        assert h['x-xbl-pfn'] == PFN and h['x-xbl-contract-version'] == '107'
        rest = unquote(u.path[len(root):])
        if c.lock and method != 'GET' and h.get('x-xbl-lock-ext') != c.lock and not rest.startswith('/lock'):
            return ok({'code': 'locked'}, 409)
        if rest == '' and method == 'GET':
            return ok({'blobs': [{'fileName': n, 'displayName': v['displayName'], 'etag': v['etag']}
                                 for n, v in c.containers.items()], 'pagingInfo': {}})
        if rest == '/lock':
            if method == 'PUT':
                c.lock = h['x-xbl-lock-ext']
                return ok({}, 200)
            c.lock = None
            return ok(None, 204)
        m = re.fullmatch(r'/atoms/([0-9A-F-]{36})', rest)
        if m and method == 'POST':
            if q.get('commit'):
                ids = json.loads(body)['blockIds']
                c.atoms[m.group(1)] = b''.join(c.blocks.pop((m.group(1), i)) for i in ids)
                return ok(None, 204)
            return ok({'blobUri': 'https://fakeacct01.blob.core.windows.net/c/%s?sv=1&sig=x' % m.group(1)}, 201)
        m = re.fullmatch(r'/savedgames/([^/]+)', rest)
        if m and method == 'PUT':
            name = m.group(1) + ',savedGame'
            cont = c.containers[name]
            if h.get('if-match') != cont['etag']:
                return ok({'code': 'precondition'}, 412)
            new = {a['name']: a['atom'] + ',binary' for a in json.loads(body)['atoms']}
            assert all(a.split(',')[0] in c.atoms for a in new.values())
            c.n += 1
            cont.update(atoms=new, etag='"%d"' % c.n, displayName=q['displayName'][0])
            return ok(None, 200)
        if method == 'GET' and rest[1:] in c.containers:
            cont = c.containers[rest[1:]]
            return ok({'atoms': cont['atoms']}, headers={'etag': cont['etag']})
        m = re.fullmatch(r'/([0-9A-Fa-f-]{36}),binary', rest)
        if m and method == 'GET':
            return {'status': 200, 'headers': {}, 'body_base64': base64.b64encode(c.atoms[m.group(1).upper()]).decode()}
        return ok({'code': 'notfound'}, 404)

    def direct(self, method, url, headers, body, timeout=60):
        C._check_blob_url(url)
        u = urlsplit(url)
        q = parse_qs(u.query)
        self.cloud.blocks[(u.path.rsplit('/', 1)[1], q['blockid'][0])] = body
        return C.Response(201, {}, b'')


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ['LOCALAPPDATA'] = str(self.tmp / 'appdata')
        self.larp = self.tmp / 'Larp'
        (self.larp / 'data' / '7952987A' / 'storage').mkdir(parents=True)
        self.cloud = FakeCloud()
        self.cloud.put('SARC0015', {'Save Game Data': b'AUTO' * 5000, 'Save Game Header': b'H' * 296}, 'Autosave')
        self.cloud.put('SARC0002', {'Save Game Data': b'MAN2' * 3000, 'Save Game Header': b'h' * 296})
        self.cloud.put('Player', {'data': b'profile'})
        self.cloud.put('SettingsProfileSettings', {'data': b'console settings'})
        self.logs = []
        self.writable = True

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def connect(self):
        b = FakeBroker(self.cloud)
        target = C.discover(b)
        return b, C.Storage(b, target['scid'], target['pfn'], send_direct=b.direct, writable=self.writable), {
            'xuid': XUID, 'scid': target['scid'], 'pfn': target['pfn']}

    def log(self, s):
        self.logs.append(s)

    def larp_saves(self):
        return L.LarpSaves(self.larp / 'data', SCID)


class SyncTests(Base):
    def test_pull_layout_matches_larp(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        root = self.larp / 'data' / '7952987A' / 'saves' / '0009000000000001' / SCID
        self.assertTrue(root.is_dir())
        names = sorted(p.name for p in root.iterdir())
        # folder = name ~ 64-bit FNV-1a of the exact name, as xgamesave.rs container_dir
        self.assertEqual(names, sorted(L.container_dir_name(n) for n in ('SARC0015', 'SARC0002', 'Player')))
        self.assertIn('SARC0015~%016x' % L.fnv1a64('SARC0015'), names)
        v1 = root / L.container_dir_name('SARC0015') / 'v1'
        self.assertEqual((v1 / '0').read_bytes(), b'AUTO' * 5000)
        self.assertEqual((v1 / '1').read_bytes(), b'H' * 296)
        self.assertEqual(L.parse_manifest((v1 / 'manifest').read_bytes()),
                         ['SARC0015', 'Autosave', 'Save Game Data', 'Save Game Header'])
        self.assertNotIn(L.container_dir_name('SettingsProfileSettings'), names)    # left out by default
        self.assertFalse(any(m != 'GET' for m, _ in self.cloud.requests), 'a pull must only read the cloud')

    def test_push_round_trip_and_verify(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        ls = self.larp_saves()
        c = ls.containers()['SARC0015']
        # the game on the PC saves: Larp writes a new version, as xgamesave.rs commit() does
        ls.write('SARC0015', c.display, {'Save Game Data': b'PC-PROGRESS' * 999, 'Save Game Header': b'P' * 296})
        untouched = dict(self.cloud.containers['SARC0002,savedGame'])
        S.push(self.larp, testing=False, connect=self.connect, log=self.log)
        self.assertEqual(self.cloud.blobs('SARC0015'), {'Save Game Data': b'PC-PROGRESS' * 999,
                                                         'Save Game Header': b'P' * 296})
        self.assertEqual(self.cloud.containers['SARC0002,savedGame'], untouched)
        self.assertIsNone(self.cloud.lock, 'lock released')
        self.assertIn('Nothing to push', S.push(self.larp, testing=False, connect=self.connect, log=self.log))
        # and pulling again changes nothing
        self.assertIn('already has', S.pull(self.larp, connect=self.connect, log=self.log))

    def test_pull_refuses_to_clobber_unpushed_pc_progress(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        ls = self.larp_saves()
        ls.write('SARC0015', 'Autosave', {'Save Game Data': b'PC' * 10, 'Save Game Header': b'p' * 296})
        self.cloud.put('SARC0015', {'Save Game Data': b'XBOX2' * 10, 'Save Game Header': b'x' * 296}, 'Autosave')
        with self.assertRaises(S.NeedsConfirm):
            S.pull(self.larp, connect=self.connect, log=self.log)
        self.assertEqual(ls.containers()['SARC0015'].read()['Save Game Data'], b'PC' * 10)
        S.pull(self.larp, connect=self.connect, log=self.log, force=True)
        c = ls.containers()['SARC0015']
        self.assertEqual(c.read()['Save Game Data'], b'XBOX2' * 10)
        self.assertEqual(c.version, 3)
        zips = list((self.tmp / 'appdata' / 'LarpLauncher' / 'backups').glob('larp-saves-before-pull-*.zip'))
        self.assertTrue(zips)

    def test_push_refuses_when_xbox_moved_on(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        ls = self.larp_saves()
        ls.write('SARC0015', 'Autosave', {'Save Game Data': b'PC' * 10, 'Save Game Header': b'p' * 296})
        # the Xbox saved again after the pull (new atoms + etag)
        self.cloud.put('SARC0015', {'Save Game Data': b'XBOX2' * 10, 'Save Game Header': b'x' * 296}, 'Autosave')
        with self.assertRaises(S.NeedsConfirm):
            S.push(self.larp, testing=False, connect=self.connect, log=self.log)
        self.assertEqual(self.cloud.blobs('SARC0015')['Save Game Data'], b'XBOX2' * 10)
        self.assertIsNone(self.cloud.lock)
        S.push(self.larp, testing=False, connect=self.connect, log=self.log, force=True)
        self.assertEqual(self.cloud.blobs('SARC0015')['Save Game Data'], b'PC' * 10)

    def test_push_needs_a_pull_first(self):
        self.larp_saves().write('SARC0015', 'Autosave', {'Save Game Data': b'PC', 'Save Game Header': b'p'})
        with self.assertRaises(S.NeedsConfirm):
            S.push(self.larp, testing=False, connect=self.connect, log=self.log)

    def test_first_push_forced_sends_only_what_differs(self):
        # the save came in through Save Garage, then the PC played on: no pull has happened
        ls = self.larp_saves()
        ls.write('SARC0015', 'Autosave', {'Save Game Data': b'PLAYED-ON-PC', 'Save Game Header': b'q' * 296})
        ls.write('SARC0002', 'SARC0002', self.cloud.blobs('SARC0002'))          # same as the cloud
        untouched = dict(self.cloud.containers['SARC0002,savedGame'])
        S.push(self.larp, testing=False, connect=self.connect, log=self.log, force=True)
        self.assertEqual(self.cloud.blobs('SARC0015')['Save Game Data'], b'PLAYED-ON-PC')
        self.assertEqual(self.cloud.containers['SARC0002,savedGame'], untouched)
        # from here on the normal cycle works without --force
        msg = S.pull(self.larp, connect=self.connect, log=self.log)
        self.assertNotIn('SARC0015', msg)
        self.assertNotIn('SARC0002', msg)

    def test_first_pull_over_existing_different_larp_save_asks(self):
        self.larp_saves().write('SARC0015', 'Autosave', {'Save Game Data': b'OLD', 'Save Game Header': b'o'})
        with self.assertRaises(S.NeedsConfirm):
            S.pull(self.larp, connect=self.connect, log=self.log)

    def test_harvest_export(self):
        # an export folder as xbox-save-harvest.exe writes it (export/archive.py)
        exp = self.tmp / 'export' / 'Grand Theft Auto VI__2035456122'
        (exp / 'raw_atoms').mkdir(parents=True)
        blobs = []
        for fname, c in self.cloud.containers.items():
            atoms = []
            for an, aid in c['atoms'].items():
                data = self.cloud.atoms[aid.split(',')[0]]
                rel = 'raw_atoms/%s.bin' % aid.split(',')[0]
                (exp / rel).write_bytes(data)
                atoms.append({'atom_name': an, 'atom_id': aid, 'raw_relative_path': rel, 'size_bytes': len(data),
                              'sha256': L.sha(data)})
            blobs.append({'file_name': fname, 'display_name': c['displayName'], 'etag': c['etag'], 'atoms': atoms})
        (exp / 'export_manifest.json').write_text(json.dumps({'title_id': C.GTA6_TITLE_ID, 'xuid': XUID,
                                                              'scid': SCID, 'pfn': PFN, 'blobs': blobs}))
        S.pull(self.larp, harvest=exp, log=self.log)
        self.assertEqual(self.larp_saves().containers()['SARC0002'].read()['Save Game Data'], b'MAN2' * 3000)
        # a push after an export pull still works (the etags from the export match the cloud)
        ls = self.larp_saves()
        ls.write('SARC0002', 'SARC0002', {'Save Game Data': b'NEW', 'Save Game Header': b'n'})
        S.push(self.larp, testing=False, connect=self.connect, log=self.log)
        self.assertEqual(self.cloud.blobs('SARC0002')['Save Game Data'], b'NEW')


class NewerAndBackupTests(Base):
    def setUp(self):
        super().setUp()
        self.cloud = FakeCloud()
        self.cloud.put('SARC0015', {'Save Game Data': asav(T0, 'Hush Money', body=b'x1'), 'Save Game Header': b'H1'},
                       'Autosave')
        self.cloud.put('Player', {'data': b'profile'})

    def autosave(self):
        return self.larp_saves().containers()['SARC0015'].read()['Save Game Data']

    def test_saveinfo_reads_header(self):
        from larplauncher import saveinfo
        i = saveinfo.read({'Save Game Data': asav(T0, 'Hush Money', 'SARC0003', 41.25)})
        self.assertEqual((i.time, i.title, i.slot, round(i.percent, 2)), (T0, 'Hush Money', 'SARC0003', 41.25))
        self.assertIsNone(saveinfo.read({'Save Game Data': b'not a save'}))
        self.assertIsNone(saveinfo.read({'Save Game Data': asav(5)}).time)      # implausible time is ignored

    def test_pull_stops_when_pc_copy_is_newer(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        # the cloud gets an OLDER autosave (e.g. restored on the Xbox) while the PC copy is untouched since the sync
        self.cloud.put('SARC0015', {'Save Game Data': asav(T0 - 3600, 'Older', body=b'x0'), 'Save Game Header': b'H0'})
        with self.assertRaises(S.NeedsConfirm) as e:
            S.pull(self.larp, connect=self.connect, log=self.log)
        self.assertIn('PC copy is NEWER', str(e.exception))
        self.assertIn('Hush Money', '\n'.join(self.logs))

    def test_play_never_pulls_over_a_newer_pc_save(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        self.cloud.put('SARC0015', {'Save Game Data': asav(T0 - 3600, 'Older', body=b'x0'), 'Save Game Header': b'H0'})
        def snap():
            return {p: p.read_bytes() for p in Path(self.larp).rglob('*') if p.is_file()}
        before = snap()
        for force in (False, True):
            msg = S.pull(self.larp, connect=self.connect, log=self.log, force=force, skip_if_pc_newer=True)
            self.assertIn('PC save is newer', msg)
            self.assertEqual(snap(), before)

    def test_pull_goes_ahead_when_xbox_copy_is_newer(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        self.cloud.put('SARC0015', {'Save Game Data': asav(T0 + 3600, 'Next', body=b'x2'), 'Save Game Header': b'H2'})
        self.assertIn('SARC0015', S.pull(self.larp, connect=self.connect, log=self.log))
        self.assertIn(b'x2', self.autosave())

    def test_push_stops_when_xbox_copy_is_newer(self):
        ls = self.larp_saves()
        ls.write('SARC0015', 'Autosave', {'Save Game Data': asav(T0 - 60, 'Old PC', body=b'pc'), 'Save Game Header': b'P'})
        with self.assertRaises(S.NeedsConfirm) as e:
            S.push(self.larp, testing=False, connect=self.connect, log=self.log)
        self.assertIn('Xbox copy is NEWER', str(e.exception))
        self.assertIn(b'x1', self.cloud.blobs('SARC0015')['Save Game Data'])

    def test_failed_backup_changes_nothing(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        self.cloud.put('SARC0015', {'Save Game Data': asav(T0 + 60, body=b'x3'), 'Save Game Header': b'H3'})
        real = L.LarpSaves.backup

        def broken(this, dest_dir, label):
            path = real(this, dest_dir, label)
            path.write_bytes(path.read_bytes()[:40])        # a truncated, unreadable zip
            return path
        L.LarpSaves.backup = broken
        try:
            with self.assertRaises(S.SyncError):
                S.pull(self.larp, connect=self.connect, log=self.log)
        finally:
            L.LarpSaves.backup = real
        self.assertIn(b'x1', self.autosave())

    def test_restore_larp_backup_after_forced_pull(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        ls = self.larp_saves()
        ls.write('SARC0015', 'Autosave', {'Save Game Data': asav(T0 + 99, 'PC progress', body=b'pc'),
                                          'Save Game Header': b'P'})
        self.cloud.put('SARC0015', {'Save Game Data': asav(T0 + 5, body=b'x4'), 'Save Game Header': b'H4'})
        S.pull(self.larp, connect=self.connect, log=self.log, force=True)        # overwrote the PC progress
        self.assertIn(b'x4', self.autosave())
        zips = [p for p, kind, label in S.list_backups() if kind == 'larp' and 'before-pull' in label]
        with self.assertRaises(S.NeedsConfirm):                                   # shows the change, then asks
            S.restore(self.larp, zips[0], log=self.log)
        S.restore(self.larp, zips[0], log=self.log, force=True)
        self.assertIn(b'pc', self.autosave())
        self.assertTrue(any('before-restore' in label for p, kind, label in S.list_backups() if kind == 'larp'))

    def test_restore_cloud_backup_after_push(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        self.larp_saves().write('SARC0015', 'Autosave', {'Save Game Data': asav(T0 + 50, body=b'pushed'),
                                                         'Save Game Header': b'P'})
        S.push(self.larp, testing=False, connect=self.connect, log=self.log)
        self.assertIn(b'pushed', self.cloud.blobs('SARC0015')['Save Game Data'])
        folder = [p for p, kind, label in S.list_backups() if kind == 'cloud' and 'before-push' in label][0]
        S.restore(self.larp, folder, testing=False, log=self.log, force=True, connect=self.connect)
        self.assertIn(b'x1', self.cloud.blobs('SARC0015')['Save Game Data'])
        self.assertIsNone(self.cloud.lock)

    def test_backups_are_readable(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        self.larp_saves().write('SARC0015', 'Autosave', {'Save Game Data': asav(T0 + 1, body=b'p'), 'Save Game Header': b'p'})
        self.cloud.put('SARC0015', {'Save Game Data': asav(T0 + 2, body=b'c'), 'Save Game Header': b'c'})
        S.pull(self.larp, connect=self.connect, log=self.log, force=True)
        for p, kind, _ in S.list_backups():
            if kind == 'larp':
                with zipfile.ZipFile(p) as z:
                    self.assertIsNone(z.testzip())
            else:
                self.assertTrue(S.read_cloud_backup(p))


class TestingModeTests(Base):
    def test_push_is_refused_by_default_without_touching_the_cloud(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        self.larp_saves().write('SARC0015', 'Autosave', {'Save Game Data': b'PC', 'Save Game Header': b'p'})
        before = len(self.cloud.requests)
        snapshot = json.dumps(self.cloud.containers, sort_keys=True)
        with self.assertRaises(S.TestingMode):
            S.push(self.larp, connect=self.connect, log=self.log)                       # testing defaults to True
        with self.assertRaises(S.TestingMode):
            S.push(self.larp, connect=self.connect, log=self.log, force=True)           # force does not get past it
        self.assertEqual(len(self.cloud.requests), before, 'no request may reach the cloud')
        self.assertEqual(json.dumps(self.cloud.containers, sort_keys=True), snapshot)

    def test_cloud_restore_is_refused_by_default(self):
        S.pull(self.larp, connect=self.connect, log=self.log)
        folder = [p for p, kind, _ in S.list_backups() if kind == 'cloud'][0]
        with self.assertRaises(S.TestingMode):
            S.restore(self.larp, folder, connect=self.connect, log=self.log, force=True)

    def test_read_only_connection_refuses_writes(self):
        self.writable = False
        b, st, _ = self.connect()
        for call in (lambda: st.acquire_lock(), lambda: st.upload_atom('A' * 8 + '-AAAA-AAAA-AAAA-' + 'A' * 12, b'x'),
                     lambda: st.update({'fileName': 'SARC0015,savedGame'}, {}, '"1"'),
                     lambda: st.release_lock(True)):
            with self.assertRaises(C.ReadOnlyError):
                call()
        self.assertFalse(any(m != 'GET' for m, _ in self.cloud.requests))

    def test_pull_works_on_a_read_only_connection(self):
        self.writable = False
        self.assertIn('Pulled', S.pull(self.larp, connect=self.connect, log=self.log))


class MatchesReferenceImplementations(unittest.TestCase):
    def test_against_save_garage(self):
        sg = Path('/home/hermes/git/save-garage/engine')
        if not sg.is_dir():
            self.skipTest('Save Garage checkout not present')
        sys.path.insert(0, str(sg))
        import platforms as P
        for name in ('SARC0000', 'SARC0015', 'Player', 'SettingsProfileSettings', 'a/b c.d'):
            self.assertEqual(L.container_dir_name(name), P.container_folder(name))
            self.assertEqual(L.manifest(name, 'x', ['Save Game Data']), P.manifest(name, 'x', ['Save Game Data']))
        self.assertEqual(L.file_name(SCID), SCID)
        self.assertEqual(P.SAVES, 'saves/%s/%s/' % (L.USER, SCID))


if __name__ == '__main__':
    unittest.main(verbosity=2)