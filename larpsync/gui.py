# Larp Xbox Sync - GNU GPL v3; see LICENSE.
"""A small window: pick the Larp folder once, then Pull, Play, Push."""
import os
import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from .cli import load_config, save_config
from .sync import NeedsConfirm, app_dir, pull, push


class App:
    def __init__(self, root):
        self.root, self.cfg, self.q, self.busy = root, load_config(), queue.Queue(), False
        root.title('Larp Xbox Sync - GTA VI')
        root.geometry('760x520')
        top = ttk.Frame(root, padding=10)
        top.pack(fill='x')
        ttk.Label(top, text='Larp folder:').pack(side='left')
        self.folder = tk.StringVar(value=self.cfg.get('larp', ''))
        ttk.Entry(top, textvariable=self.folder).pack(side='left', fill='x', expand=True, padx=6)
        ttk.Button(top, text='Browse...', command=self.browse).pack(side='left')

        row = ttk.Frame(root, padding=(10, 0))
        row.pack(fill='x')
        self.buttons = [
            ttk.Button(row, text='1. Pull from Xbox', command=lambda: self.run('pull')),
            ttk.Button(row, text='2. Play (Series X)', command=lambda: self.play('series-x.cmd')),
            ttk.Button(row, text='Play (Series S)', command=lambda: self.play('series-s.cmd')),
            ttk.Button(row, text='3. Push to Xbox', command=lambda: self.run('push')),
        ]
        for b in self.buttons:
            b.pack(side='left', padx=(0, 6), pady=8)
        more = ttk.Frame(root, padding=(10, 0))
        more.pack(fill='x')
        self.settings = tk.BooleanVar(value=False)
        ttk.Checkbutton(more, text='Also copy game settings', variable=self.settings).pack(side='left')
        ttk.Button(more, text='Pull from an export folder...', command=self.pull_export).pack(side='left', padx=8)
        ttk.Button(more, text='Open backups', command=lambda: os.startfile(app_dir() / 'backups')
                   if (app_dir() / 'backups').is_dir() else None).pack(side='left')

        self.log = scrolledtext.ScrolledText(root, height=20, state='disabled', font=('Consolas', 9))
        self.log.pack(fill='both', expand=True, padx=10, pady=10)
        self.say('Before pulling: save on the Xbox, quit GTA VI to the Home screen, and give it a minute to sync.\n'
                 'Before pushing: quit GTA VI on the PC. Pushing closes GTA VI on the Xbox if it is running.\n'
                 'Sign in to the Xbox app on this PC with the account you play on.')
        root.after(100, self.drain)

    def browse(self):
        d = filedialog.askdirectory(title='Your Larp folder (the one with series-x.cmd)')
        if d:
            self.folder.set(d)

    def say(self, text):
        self.q.put(text)

    def drain(self):
        while not self.q.empty():
            item = self.q.get()
            if callable(item):
                item()
                continue
            self.log.configure(state='normal')
            self.log.insert('end', item + '\n')
            self.log.see('end')
            self.log.configure(state='disabled')
        self.root.after(100, self.drain)

    def larp(self):
        f = self.folder.get().strip().strip('"')
        if not f or not Path(f).is_dir():
            messagebox.showerror('Larp Xbox Sync', 'Choose your Larp folder first.')
            return None
        self.cfg['larp'] = f
        save_config(self.cfg)
        return f

    def set_busy(self, busy):
        self.busy = busy
        for b in self.buttons:
            b.configure(state='disabled' if busy else 'normal')

    def run(self, what, force=False, harvest=None):
        f = self.larp()
        if not f or self.busy:
            return
        self.set_busy(True)
        self.say('\n=== %s%s ===' % (what.upper(), ' (forced)' if force else ''))

        def work():
            try:
                if what == 'pull':
                    pull(f, harvest=harvest, force=force, include_settings=self.settings.get(), log=self.say)
                else:
                    push(f, force=force, include_settings=self.settings.get(), log=self.say)
            except NeedsConfirm as e:
                self.q.put(lambda: self.confirm(what, str(e), harvest))
            except Exception as e:
                self.say('ERROR: %s' % e)
                self.q.put(lambda: messagebox.showerror('Larp Xbox Sync', str(e)))
            finally:
                self.q.put(lambda: self.set_busy(False))
        threading.Thread(target=work, daemon=True).start()

    def confirm(self, what, text, harvest):
        self.say('STOPPED: ' + text)
        if messagebox.askyesno('Larp Xbox Sync', text + '\n\nDo it anyway?', icon='warning'):
            self.root.after(200, lambda: self.run(what, force=True, harvest=harvest))

    def pull_export(self):
        d = filedialog.askdirectory(title='The GTA VI folder of an xbox-save-harvest export (has export_manifest.json)')
        if d:
            self.run('pull', harvest=d)

    def play(self, launcher):
        f = self.larp()
        if not f:
            return
        cmd = Path(f) / launcher
        if not cmd.is_file():
            messagebox.showerror('Larp Xbox Sync', '%s is not in %s' % (launcher, f))
            return
        subprocess.Popen(['cmd', '/c', 'start', '', str(cmd)], cwd=f)
        self.say('Started %s. Quit the game before pushing.' % launcher)


def run():
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0
