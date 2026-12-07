"""Opens the launcher window with a stand-in Larp install and saves a PNG of each tab.
Usage: python tools/gui_screenshots.py <out-dir>   (Windows, or Linux with DISPLAY set and Pillow installed)
CI runs it on Windows so the real fonts and colours can be checked."""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
tmp = Path(tempfile.mkdtemp())
os.environ['LOCALAPPDATA'] = str(tmp / 'appdata')
larp = tmp / 'Larp'
(larp / 'bin').mkdir(parents=True)
shutil.copy(ROOT / 'tests' / 'fixtures' / 'launch-v1.2.2.ps1', larp / 'bin' / 'launch.ps1')
(larp / 'bin' / 'larp.exe').write_bytes(b'MZ')
(larp / 'BUILD.txt').write_text('LARP v1.2.2 (UPDATE - Windows NVIDIA (main))\n')
game = tmp / 'Game'
game.mkdir()
(game / 'game_scarlett_master.exe').write_bytes(b'MZ')
(larp / 'game-dir.txt').write_text(str(game) + '\n')

from larplauncher import config  # noqa: E402
c = config.load()
c['larp'] = str(larp)
config.save(c)

import tkinter as tk  # noqa: E402
from PIL import ImageGrab  # noqa: E402
from larplauncher import gui  # noqa: E402
gui.messagebox.askyesno = lambda title, msg, **kw: (print('ASKED:', msg[:120].replace('\n', ' | ')), False)[1]

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
root = tk.Tk()
app = gui.App(root)
nb = [w for w in root.winfo_children() if w.winfo_class() == 'TNotebook'][0]


def shot(name):
    root.lift()
    root.attributes('-topmost', True)
    root.update()
    x, y, w, h = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
    kw = {'xdisplay': os.environ['DISPLAY']} if sys.platform != 'win32' else {}
    ImageGrab.grab(bbox=(x, y, x + w, y + h), **kw).save(out / name)
    print('saved', name)


steps = [
    lambda: shot('1-play.png'),
    lambda: nb.select(1), lambda: shot('2-settings.png'),
    lambda: nb.select(2), lambda: shot('3-saves.png'),
    lambda: nb.select(3), lambda: shot('4-updates.png'),
    lambda: (app.testing.set(False), app.cfg.update(testing_mode=False), app.refresh(), nb.select(0)),
    lambda: shot('5-sync-on.png'),
    lambda: root.destroy(),
]


def run(i=0):
    if i < len(steps):
        steps[i]()
        root.after(500, run, i + 1)


root.after(6000, run)
root.mainloop()
