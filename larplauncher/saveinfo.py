# Larp Launcher - GNU GPL v3; see LICENSE.
# The ASAV header offsets follow Save Garage's engine/xboxsave.py (NotHGM, GPL-3.0; ported from a PS5-to-Xbox
# save converter by Noamb15, MIT). Only the unencrypted header is read: no keys are needed.
"""When a story save was made, and what it shows in the load menu, from its unencrypted ASAV header:

  0x000 "ASAV"   0x004 u32 version (2 on Xbox)   0x020 u64 save time (Unix seconds)
  0x028 title (UTF-16, the mission name)        0x128 slot (ASCII, e.g. SARC0015)   0x158 f32 completion %"""
import struct
from datetime import datetime, timezone

DATA_BLOB = 'Save Game Data'
OFF_TIME, OFF_TITLE, OFF_SLOT, OFF_PERCENT = 0x20, 0x28, 0x128, 0x158
HDR = 0x170
# a time outside this range is not a save time (a damaged or foreign file): it is ignored, never trusted
EARLIEST, LATEST = 1735689600, 4102444800      # 2025-01-01 .. 2100-01-01


class SaveInfo:
    def __init__(self, time, title, slot, percent):
        self.time, self.title, self.slot, self.percent = time, title, slot, percent

    def when(self):
        if self.time is None:
            return 'unknown time'
        return datetime.fromtimestamp(self.time, timezone.utc).astimezone().strftime('%Y-%m-%d %H:%M')

    def describe(self):
        bits = [self.when()]
        if self.title:
            bits.append(self.title)
        if self.percent is not None:
            bits.append('%.1f%%' % self.percent)
        return ', '.join(bits)


def read(blobs):
    """SaveInfo of a container's blobs ({name: bytes}), or None when it isn't a story save."""
    raw = blobs.get(DATA_BLOB)
    if not raw or len(raw) < HDR or raw[:4] != b'ASAV':
        return None
    t = struct.unpack_from('<Q', raw, OFF_TIME)[0]
    title = raw[OFF_TITLE:OFF_SLOT].decode('utf-16-le', 'replace').split('\0', 1)[0].strip()
    slot = raw[OFF_SLOT:OFF_SLOT + 0x28].split(b'\0', 1)[0].decode('ascii', 'replace')
    pct = struct.unpack_from('<f', raw, OFF_PERCENT)[0]
    return SaveInfo(t if EARLIEST <= t <= LATEST else None, title, slot,
                    pct if pct == pct and 0 <= pct <= 100 else None)


def newer(a, b):
    """True when save a is known to be newer than save b (both have a readable time)."""
    return bool(a and b and a.time is not None and b.time is not None and a.time > b.time)
