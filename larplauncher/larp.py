# Larp Launcher - GNU GPL v3; see LICENSE.
"""Larp's game saves (crates/larp-hle/src/modules/xgamesave.rs in gamingwithhomie/larp):

  <data>/7952987A/saves/0009000000000001/<scid>/<name>~<fnv1a64 of name>/v<N>/{0, 1, ..., manifest}

Blob i is the file "i"; "manifest" is u32-LE length-prefixed UTF-8 strings: container name, display name, then the
blob names. The highest version whose manifest reads and whose blobs are all there is the container. A new version is
written to v<N>.new and renamed, as Larp itself does, so the game never sees half of one."""
import hashlib
import os
import shutil
import struct
import zipfile
from datetime import datetime
from pathlib import Path

TITLE = '7952987A'
USER = '0009000000000001'
READABLE = 100


def fnv1a64(name):
    h = 0xcbf29ce484222325
    for b in name.encode('utf-8'):
        h = ((h ^ b) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h


def file_name(name):
    return ''.join(chr(b) if (48 <= b <= 57 or 65 <= b <= 90 or 97 <= b <= 122 or b in (45, 95)) else '%%%02X' % b
                   for b in name.encode('utf-8'))


def container_dir_name(name):
    return '%s~%016x' % (file_name(name)[:READABLE], fnv1a64(name))


def manifest(name, display, blobs):
    return b''.join(struct.pack('<I', len(s.encode('utf-8'))) + s.encode('utf-8') for s in [name, display, *blobs])


def parse_manifest(b):
    out, at = [], 0
    try:
        while at < len(b):
            n = struct.unpack_from('<I', b, at)[0]
            at += 4
            if at + n > len(b):
                return None
            out.append(b[at:at + n].decode('utf-8'))
            at += n
    except (struct.error, UnicodeDecodeError):
        return None
    return out if len(out) >= 2 else None


def version_number(s):
    d = s[1:] if s.startswith('v') else ''
    return int(d) if d.isdigit() and not d.startswith('0') else None


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Container:
    def __init__(self, folder, version, highest, name, display, blobs):
        self.folder, self.version, self.highest = folder, version, highest
        self.name, self.display, self.blobs = name, display, blobs      # blobs: [names] in file order

    def read(self):
        """{blob name: bytes}"""
        d = self.folder / ('v%d' % self.version)
        return {n: (d / str(i)).read_bytes() for i, n in enumerate(self.blobs)}

    def hashes(self):
        return {n: sha(b) for n, b in self.read().items()}


def current(folder):
    """The container in folder, as Larp reads it, or None."""
    committed, highest = [], 0
    for e in folder.iterdir():
        n = version_number(e.name)
        if n is not None:
            highest = max(highest, n)
            if e.is_dir():
                committed.append(n)
    for n in sorted(committed, reverse=True):
        d = folder / ('v%d' % n)
        try:
            names = parse_manifest((d / 'manifest').read_bytes())
        except FileNotFoundError:
            continue
        if not names:
            continue
        name, display, blobs = names[0], names[1], names[2:]
        if container_dir_name(name).lower() != folder.name.lower():
            continue
        if all((d / str(i)).is_file() for i in range(len(blobs))):
            return Container(folder, n, highest, name, display, blobs)
    return None


class LarpSaves:
    def __init__(self, data_dir, scid):
        """data_dir: Larp's data folder (the one holding 7952987A). scid: the game's SCID, used when Larp has no
        save folder yet; an existing folder for the game is used as it is."""
        self.data_dir = Path(data_dir)
        user = self.data_dir / TITLE / 'saves' / USER
        found = [p for p in user.iterdir() if p.is_dir() and p.name.lower().endswith('7952987a')] if user.is_dir() else []
        self.root = found[0] if len(found) == 1 else user / file_name(scid.lower())

    def containers(self):
        out = {}
        if self.root.is_dir():
            for d in sorted(self.root.iterdir()):
                if d.is_dir() and '~' in d.name and not d.name.endswith('.gone'):
                    c = current(d)
                    if c:
                        out[c.name] = c
        return out

    def write(self, name, display, blobs, existing=None):
        """Commit a new version of container name with blobs ({name: bytes}, in the order to write). Returns N."""
        folder = self.root / container_dir_name(name)
        folder.mkdir(parents=True, exist_ok=True)
        highest = 0
        for e in folder.iterdir():
            n = version_number(e.name.removesuffix('.new'))
            if n is not None:
                highest = max(highest, n)
        number = highest + 1
        staged = folder / ('v%d.new' % number)
        if staged.exists():
            shutil.rmtree(staged)
        staged.mkdir()
        names = list(blobs)
        for i, n in enumerate(names):
            with open(staged / str(i), 'wb') as f:
                f.write(blobs[n])
                f.flush()
                os.fsync(f.fileno())
        with open(staged / 'manifest', 'wb') as f:
            f.write(manifest(name, display, names))
            f.flush()
            os.fsync(f.fileno())
        staged.rename(folder / ('v%d' % number))
        return number

    def backup(self, dest_dir, label):
        """A zip of Larp's whole 7952987A/saves folder. Returns its path, or None when there is nothing to keep."""
        saves = self.data_dir / TITLE / 'saves'
        if not saves.is_dir() or not any(saves.rglob('*')):
            return None
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        path = dest_dir / ('larp-saves-%s-%s.zip' % (label, datetime.now().strftime('%Y%m%d-%H%M%S-%f')[:-3]))
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
            for p in sorted(saves.rglob('*')):
                if p.is_file():
                    z.write(p, Path(TITLE) / 'saves' / p.relative_to(saves))
        return path


def find_data_dir(larp_folder):
    """Larp's data folder from the Larp install folder (the one with series-x.cmd), else Larp's default."""
    larp_folder = Path(larp_folder)
    for cand in (larp_folder / 'data', larp_folder):
        if (cand / TITLE).is_dir():
            return cand
    local = os.environ.get('LOCALAPPDATA')
    if local and (Path(local) / 'larp' / 'data' / TITLE).is_dir():
        return Path(local) / 'larp' / 'data'
    return larp_folder / 'data'
