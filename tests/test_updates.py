"""Larp updates: picking the right release, verifying the download, installing it safely, rolling it back."""
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from larplauncher import updates as U  # noqa: E402

FIX = Path(__file__).resolve().parent / 'fixtures'
RELEASES = json.loads((FIX / 'larp-releases-2026-12-07.json').read_text())
REAL_ZIP = Path.home() / '.hermes/cache/scratch/larp-upd-123.zip'      # the real v1.2.3 UPDATE zip, if downloaded


def make_update_zip(version, exe=b'NEW-EXE', extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('INSTALL-UPDATE.txt', 'read me')
        z.writestr('Larp/bin/larp.exe', exe)
        z.writestr('Larp/bin/launch.ps1', '# launch ' + version)
        z.writestr('Larp/bin/shader-replace/abc.views', 'v')
        z.writestr('Larp/BUILD.txt', 'LARP %s (UPDATE - Windows NVIDIA (main))\nlarp.exe SHA-256: %s\n'
                   % (version, hashlib.sha256(exe).hexdigest().upper()))
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.larp = self.tmp / 'Larp'
        (self.larp / 'bin').mkdir(parents=True)
        (self.larp / 'bin' / 'larp.exe').write_bytes(b'OLD-EXE')
        (self.larp / 'bin' / 'launch.ps1').write_text('# launch old')
        (self.larp / 'BUILD.txt').write_text('LARP v1.2.2 (UPDATE - Windows NVIDIA (main))\n')
        for p, data in {'data/7952987A/saves/x': b'SAVE', 'cache/pipelines/p': b'CACHE', 'options.ini': b'frame_rate=40',
                        'controls.ini': b'mine', 'game-dir.txt': b'D:\\Game'}.items():
            (self.larp / p).parent.mkdir(parents=True, exist_ok=True)
            (self.larp / p).write_bytes(data)
        self.backups, self.downloads = self.tmp / 'backups', self.tmp / 'downloads'

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cand(self, data, tag='v1.2.3', sha=True):
        return {'tag': tag, 'version': U.version_of(tag), 'asset': 'larp-%s-windows-UPDATE.zip' % tag,
                'download': 'https://example/x.zip', 'size': len(data),
                'sha256': hashlib.sha256(data).hexdigest() if sha else None}

    def test_versions(self):
        self.assertEqual(U.version_of('LARP v1.2.3 (UPDATE - Windows NVIDIA (main))'), (1, 2, 3))
        self.assertEqual(U.version_of('v1.1.12-amd.2'), (1, 1, 12))
        self.assertGreater(U.version_of('v1.1.12'), U.version_of('v1.1.9'))       # numeric, not text order
        self.assertEqual(U.installed(self.larp)['version'], (1, 2, 2))

    def test_picks_the_right_release_per_gpu(self):
        nv = U.candidates(RELEASES, 'nvidia')
        self.assertEqual((nv[0]['tag'], nv[0]['asset']), ('v1.2.3', 'larp-v1.2.3-windows-UPDATE.zip'))
        self.assertTrue(nv[0]['sha256'] and len(nv[0]['sha256']) == 64)
        self.assertFalse(any('-amd-' in c['asset'] for c in nv))
        amd = U.candidates(RELEASES, 'amd')
        # v1.2.2/v1.2.3 have no AMD build (their notes say AMD stays on v1.2.1): AMD gets v1.2.1's amd zip
        self.assertEqual((amd[0]['tag'], amd[0]['asset']), ('v1.2.1', 'larp-v1.2.1-windows-amd-UPDATE.zip'))
        self.assertFalse(any(c['prerelease'] for c in amd))
        self.assertTrue(any(c['prerelease'] for c in U.candidates(RELEASES, 'amd', prerelease=True)))

    def test_check(self):
        r = U.check(self.larp, 'nvidia', fetch=lambda url: RELEASES)
        self.assertTrue(r['available'])
        self.assertEqual(r['latest']['tag'], 'v1.2.3')
        (self.larp / 'BUILD.txt').write_text('LARP v1.2.3 (UPDATE)\n')
        self.assertFalse(U.check(self.larp, 'nvidia', fetch=lambda url: RELEASES)['available'])
        (self.larp / 'BUILD.txt').unlink()
        self.assertTrue(U.check(self.larp, 'nvidia', fetch=lambda url: RELEASES)['available'])  # unknown -> offer
        # NVIDIA v1.2.2 installed but AMD chosen: AMD's newest build (v1.2.1) is offered even though it is older
        (self.larp / 'BUILD.txt').write_text('LARP v1.2.2 (UPDATE - Windows NVIDIA (main))\n')
        r = U.check(self.larp, 'amd', fetch=lambda url: RELEASES)
        self.assertTrue(r['available'] and r['installed']['wrong_gpu'])
        self.assertEqual(r['latest']['asset'], 'larp-v1.2.1-windows-amd-UPDATE.zip')

    def test_install_update_and_rollback(self):
        data = make_update_zip('v1.2.3')
        c = self.cand(data)
        got = U.update_now(self.larp, 'nvidia', False, self.downloads, self.backups, log=lambda *_: None,
                           result={'available': True, 'latest': c, 'installed': U.installed(self.larp)},
                           opener=lambda req, timeout: FakeResponse(data))
        self.assertEqual(got['tag'], 'v1.2.3')
        self.assertEqual((self.larp / 'bin' / 'larp.exe').read_bytes(), b'NEW-EXE')
        self.assertEqual(U.installed(self.larp)['version'], (1, 2, 3))
        self.assertTrue((self.larp / 'bin' / 'shader-replace' / 'abc.views').is_file())
        self.assertFalse((self.larp / 'INSTALL-UPDATE.txt').exists())
        for p, data_ in {'data/7952987A/saves/x': b'SAVE', 'cache/pipelines/p': b'CACHE', 'options.ini': b'frame_rate=40',
                         'controls.ini': b'mine', 'game-dir.txt': b'D:\\Game'}.items():
            self.assertEqual((self.larp / p).read_bytes(), data_, p)
        self.assertFalse(list(self.downloads.glob('*.zip')), 'the download is removed after installing')
        rb = U.rollbacks(self.backups)
        self.assertEqual(len(rb), 1)
        U.rollback(self.larp, rb[0], log=lambda *_: None)
        self.assertEqual((self.larp / 'bin' / 'larp.exe').read_bytes(), b'OLD-EXE')
        self.assertEqual((self.larp / 'bin' / 'launch.ps1').read_text(), '# launch old')
        self.assertFalse((self.larp / 'bin' / 'shader-replace' / 'abc.views').exists(), 'files it added are removed')
        self.assertEqual(U.installed(self.larp)['version'], (1, 2, 2))

    def test_bad_download_is_refused(self):
        data = make_update_zip('v1.2.3')
        c = self.cand(data)
        c['sha256'] = '0' * 64
        with self.assertRaises(U.UpdateError):
            U.download(c, self.downloads, opener=lambda req, timeout: FakeResponse(data))
        self.assertFalse(list(self.downloads.iterdir()))
        with self.assertRaises(U.UpdateError):                                   # no published SHA-256: refused
            U.download(self.cand(data, sha=False), self.downloads, opener=lambda req, timeout: FakeResponse(data))
        self.assertEqual((self.larp / 'bin' / 'larp.exe').read_bytes(), b'OLD-EXE')

    def test_unsafe_zips_are_refused(self):
        for extra in ({'Larp/../../evil.txt': 'x'}, {'Windows/System32/x.dll': 'x'}):
            z = self.tmp / 'bad.zip'
            z.write_bytes(make_update_zip('v1.2.3', extra=extra))
            with self.assertRaises(U.UpdateError):
                U.install(self.larp, z, self.cand(z.read_bytes()), self.backups, log=lambda *_: None)
            self.assertEqual((self.larp / 'bin' / 'larp.exe').read_bytes(), b'OLD-EXE')

    def test_protected_files_in_a_zip_are_skipped(self):
        z = self.tmp / 'u.zip'
        z.write_bytes(make_update_zip('v1.2.3', extra={'Larp/options.ini': 'frame_rate=60', 'Larp/data/x': 'no'}))
        U.install(self.larp, z, self.cand(z.read_bytes()), self.backups, log=lambda *_: None)
        self.assertEqual((self.larp / 'options.ini').read_bytes(), b'frame_rate=40')
        self.assertFalse((self.larp / 'data' / 'x').exists())

    def test_exe_hash_mismatch_rolls_back(self):
        data = make_update_zip('v1.2.3')
        z = self.tmp / 'u.zip'
        with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(z, 'w') as dst:     # BUILD.txt names another exe
            for i in src.infolist():
                dst.writestr(i, src.read(i) if i.filename != 'Larp/bin/larp.exe' else b'TAMPERED')
        with self.assertRaises(U.UpdateError):
            U.install(self.larp, z, self.cand(z.read_bytes()), self.backups, log=lambda *_: None)
        self.assertEqual((self.larp / 'bin' / 'larp.exe').read_bytes(), b'OLD-EXE')
        self.assertEqual(U.installed(self.larp)['version'], (1, 2, 2))

    def test_refused_while_running(self):
        z = self.tmp / 'u.zip'
        z.write_bytes(make_update_zip('v1.2.3'))
        with self.assertRaises(U.UpdateError):
            U.install(self.larp, z, self.cand(z.read_bytes()), self.backups, log=lambda *_: None, running=lambda: True)

    @unittest.skipUnless(REAL_ZIP.is_file(), 'real v1.2.3 UPDATE zip not downloaded')
    def test_real_larp_v123_update_zip(self):
        c = U.candidates(RELEASES, 'nvidia')[0]
        self.assertEqual(hashlib.sha256(REAL_ZIP.read_bytes()).hexdigest(), c['sha256'])
        U.install(self.larp, REAL_ZIP, c, self.backups, log=lambda *_: None)     # includes the BUILD.txt exe check
        self.assertEqual(U.installed(self.larp)['version'], (1, 2, 3))
        self.assertEqual((self.larp / 'options.ini').read_bytes(), b'frame_rate=40')
        U.rollback(self.larp, U.rollbacks(self.backups)[0], log=lambda *_: None)
        self.assertEqual((self.larp / 'bin' / 'larp.exe').read_bytes(), b'OLD-EXE')
        self.assertFalse((self.larp / 'bin' / 'shader-replace').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
