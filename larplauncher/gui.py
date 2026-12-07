# Larp Launcher - GNU GPL v3; see LICENSE.
"""The launcher window: Play (pull -> start Larp -> wait -> push), game settings, and saves/backups."""
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from . import config, launcher
from .sync import NeedsConfirm, TestingMode, backups_dir, list_backups, pull, push, restore

TITLE = 'Larp Launcher'
DEFAULT = 'Game default'
# setting -> (label, choices shown, {shown: value} when they differ); DEFAULT always maps to ''
CHOICES = {
    'frame_rate': ('Frame rate cap', [DEFAULT, '30', '40', '60'], None),
    'resolution': ('Resolution', [DEFAULT, '4k', '1440p', '1080p', '936p', '720p', '3440x1440', '5120x1440'], None),
    'display_mode': ('Window', [DEFAULT, 'windowed', 'borderless'], None),
    'upscaler': ('Upscaler', [DEFAULT, 'dlss', 'fsr', 'dittosr', 'off'], None),
    'upscaler_scale': ('Upscaler quality', [DEFAULT, 'native', 'ultra quality', 'quality', 'balanced', 'performance',
                                            'ultra performance'], None),
    'frame_generation': ('Frame generation', [DEFAULT, 'off', '2x', '3x', '4x'], None),
    'hdr': ('HDR (Windows HDR must be on)', [DEFAULT, 'On', 'Off'], {'On': '1', 'Off': '0'}),
    'controls': ('Controls', [DEFAULT, 'auto', 'mnk', 'pad'], None),
    'prompts': ('Button icons', [DEFAULT, 'auto', 'xbox', 'playstation', 'keys'], None),
    'perf_overlay': ('Performance panel at start', [DEFAULT, 'small', 'medium', 'off'], None),
    'texture_detail': ('Texture detail', [DEFAULT, 'Full', '1 level down', '2 levels down'],
                       {'Full': '0', '1 level down': '1', '2 levels down': '2'}),
    'mfg_unlocker': ('MFG unlocker (RTX 40/50)', [DEFAULT, 'On', 'Off'], {'On': '1', 'Off': '0'}),
}
NUMBERS = {'stream_budget': 'Stream budget (MB, blank = options.ini)', 'hdr_paper_white': 'HDR UI brightness (80-500 nits)',
           'hdr_max_nits': 'HDR peak brightness (200-10000 nits)'}


class App:
    def __init__(self, root):
        self.root, self.cfg, self.q, self.busy = root, config.load(), queue.Queue(), False
        root.title(TITLE + ' - GTA VI')
        root.geometry('860x680')
        root.minsize(760, 560)

        top = ttk.Frame(root, padding=(10, 8, 10, 0))
        top.pack(fill='x')
        ttk.Label(top, text='Larp folder:').pack(side='left')
        self.folder = tk.StringVar(value=self.cfg['larp'])
        e = ttk.Entry(top, textvariable=self.folder)
        e.pack(side='left', fill='x', expand=True, padx=6)
        e.bind('<FocusOut>', lambda _: self.refresh())
        ttk.Button(top, text='Browse...', command=self.browse).pack(side='left')
        self.status = ttk.Label(root, padding=(10, 4), foreground='#555')
        self.status.pack(fill='x')

        self.testing = tk.BooleanVar(value=self.cfg['testing_mode'])
        self.banner = tk.Label(root, anchor='w', padx=10, pady=4, font=('Segoe UI', 9, 'bold'))
        self.banner.pack(fill='x', padx=10)

        nb = ttk.Notebook(root)
        nb.pack(fill='both', expand=False, padx=10, pady=(6, 0))
        self.build_play(nb)
        self.build_settings(nb)
        self.build_saves(nb)

        self.log = scrolledtext.ScrolledText(root, height=12, state='disabled', font=('Consolas', 9))
        self.log.pack(fill='both', expand=True, padx=10, pady=10)
        self.refresh()
        self.say('Ready. Play pulls your Xbox save, starts Larp, and when the game closes pushes your PC progress back '
                 '(not in testing mode).')
        root.after(100, self.drain)

    # ---------------------------------------------------------------- tabs
    def build_play(self, nb):
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text='  Play  ')
        left = ttk.Frame(f)
        left.pack(side='left', fill='y')
        ttk.Style().configure('Play.TButton', font=('Segoe UI', 16, 'bold'), padding=(30, 14))
        self.play_btn = ttk.Button(left, text='PLAY', style='Play.TButton', command=self.play)
        self.play_btn.pack(anchor='w')
        self.console = tk.StringVar(value=self.cfg['game']['console'])
        cf = ttk.Frame(left)
        cf.pack(anchor='w', pady=(10, 0))
        ttk.Radiobutton(cf, text='Xbox Series X (16 GB+ VRAM)', value='series-x', variable=self.console,
                        command=self.store).pack(anchor='w')
        ttk.Radiobutton(cf, text='Xbox Series S (8-12 GB VRAM)', value='series-s', variable=self.console,
                        command=self.store).pack(anchor='w')

        right = ttk.Frame(f)
        right.pack(side='left', fill='both', expand=True, padx=(30, 0))
        self.auto_pull = tk.BooleanVar(value=self.cfg['auto_pull'])
        self.auto_push = tk.BooleanVar(value=self.cfg['auto_push'])
        ttk.Checkbutton(right, text='Pull my save from the Xbox before playing', variable=self.auto_pull,
                        command=self.store).pack(anchor='w')
        self.push_chk = ttk.Checkbutton(right, text='Push my save to the Xbox after the game closes',
                                        variable=self.auto_push, command=self.store)
        self.push_chk.pack(anchor='w')
        ttk.Separator(right).pack(fill='x', pady=8)
        ttk.Checkbutton(right, text='Testing mode (never send anything to the Xbox)', variable=self.testing,
                        command=self.toggle_testing).pack(anchor='w')
        row = ttk.Frame(right)
        row.pack(anchor='w', pady=(10, 0))
        ttk.Button(row, text='Open Larp folder', command=lambda: self.open(self.folder.get())).pack(side='left')
        ttk.Button(row, text='Open play.log', command=lambda: self.open(Path(self.folder.get()) / 'logs' / 'play.log')
                   ).pack(side='left', padx=6)

    def build_settings(self, nb):
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text='  Game settings  ')
        g = self.cfg['game']
        self.vars = {}
        grid = ttk.Frame(f)
        grid.pack(fill='x')
        for i, (key, (label, shown, mapping)) in enumerate(CHOICES.items()):
            r, c = i % 6, (i // 6) * 2
            ttk.Label(grid, text=label + ':').grid(row=r, column=c, sticky='w', padx=(0 if c == 0 else 18, 6), pady=2)
            back = {v: k for k, v in (mapping or {}).items()}
            cur = g.get(key) or ''
            v = tk.StringVar(value=back.get(cur, cur) if cur else DEFAULT)
            ttk.Combobox(grid, textvariable=v, values=shown, state='readonly', width=18).grid(row=r, column=c + 1, sticky='w')
            self.vars[key] = v
        nums = ttk.Frame(f)
        nums.pack(fill='x', pady=(6, 0))
        for j, (key, label) in enumerate(NUMBERS.items()):
            ttk.Label(nums, text=label + ':').grid(row=j, column=0, sticky='w', pady=2)
            v = tk.StringVar(value=g.get(key) or '')
            ttk.Entry(nums, textvariable=v, width=10).grid(row=j, column=1, sticky='w', padx=(8, 0))
            self.vars[key] = v
        self.intro = tk.BooleanVar(value=bool(g.get('intro')))
        self.scripts = tk.BooleanVar(value=self.cfg['use_larp_scripts'])
        opts = ttk.Frame(f)
        opts.pack(fill='x', pady=(8, 0))
        ttk.Checkbutton(opts, text='Play the intro video', variable=self.intro).pack(side='left')
        ttk.Checkbutton(opts, text="Use Larp's own series-x/s.cmd instead (the settings here are then ignored)",
                        variable=self.scripts).pack(side='left', padx=14)
        ttk.Label(f, text='More settings, one LARP_NAME=value per line (see docs/environment-variables.md in the Larp '
                  'repo):').pack(anchor='w', pady=(8, 2))
        self.extra = tk.Text(f, height=3, font=('Consolas', 9))
        self.extra.insert('1.0', g.get('extra_env') or '')
        self.extra.pack(fill='x')
        bottom = ttk.Frame(f)
        bottom.pack(fill='x', pady=(8, 0))
        ttk.Button(bottom, text='Save settings', command=lambda: self.store(say=True)).pack(side='left')
        ttk.Label(bottom, text='A value set here wins over the same row in the F10 menu; "Game default" leaves it to '
                  'F10.', foreground='#555').pack(side='left', padx=10)
        nv = ttk.Frame(f)
        nv.pack(fill='x', pady=(8, 0))
        ttk.Label(nv, text='NVIDIA shader heap fix (once, asks for admin):').pack(side='left')
        ttk.Button(nv, text='12 GB+ cards (2048)', command=lambda: self.nv(2048)).pack(side='left', padx=6)
        ttk.Button(nv, text='8-10 GB cards (1024)', command=lambda: self.nv(1024)).pack(side='left')

    def build_saves(self, nb):
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text='  Saves & backups  ')
        row = ttk.Frame(f)
        row.pack(anchor='w')
        self.sync_buttons = [ttk.Button(row, text='Pull from Xbox now', command=lambda: self.run('pull')),
                             ttk.Button(row, text='Push to Xbox now', command=lambda: self.run('push'))]
        for b in self.sync_buttons:
            b.pack(side='left', padx=(0, 6))
        ttk.Button(row, text='Pull from an export folder...', command=self.pull_export).pack(side='left', padx=(0, 6))
        row2 = ttk.Frame(f)
        row2.pack(anchor='w', pady=(8, 0))
        ttk.Button(row2, text='Restore a backup...', command=self.choose_backup).pack(side='left', padx=(0, 6))
        ttk.Button(row2, text='Open backups folder', command=lambda: self.open(backups_dir())).pack(side='left')
        self.inc = tk.BooleanVar(value=self.cfg['include_settings'])
        ttk.Checkbutton(f, text="Also copy the game's settings container (console and PC settings differ; usually off)",
                        variable=self.inc, command=self.store).pack(anchor='w', pady=(10, 0))
        ttk.Label(f, foreground='#555', wraplength=780, justify='left', text=(
            'Before pulling: save on the Xbox, quit GTA VI to the Home screen, and wait about a minute for it to sync. '
            'Before anything is overwritten, the newer copy is checked and the side being changed is backed up (and '
            'the backup checked). Pushing closes GTA VI on the Xbox if it is running there.')).pack(anchor='w', pady=(10, 0))

    # ---------------------------------------------------------------- state
    def store(self, say=False):
        """Copy the widgets into the config and save it."""
        c = self.cfg
        c['larp'] = self.folder.get().strip().strip('"')
        c['auto_pull'], c['auto_push'] = self.auto_pull.get(), self.auto_push.get()
        c['include_settings'], c['use_larp_scripts'] = self.inc.get(), self.scripts.get()
        g = c['game']
        g['console'], g['intro'] = self.console.get(), self.intro.get()
        for key, v in self.vars.items():
            val = v.get().strip()
            mapping = CHOICES[key][2] if key in CHOICES else None
            g[key] = '' if val == DEFAULT else (mapping or {}).get(val, val)
        g['extra_env'] = self.extra.get('1.0', 'end').strip()
        config.save(c)
        if say:
            self.say('Settings saved.')
        self.refresh()

    def refresh(self):
        t = self.testing.get()
        self.banner.configure(
            text=('TESTING MODE: nothing is sent to the Xbox. PC progress stays in Larp.' if t else
                  'Xbox sync ON: after you play, your PC save is pushed to the Xbox cloud (backed up first).'),
            bg='#f5a623' if t else '#2e7d32', fg='black' if t else 'white')
        self.push_chk.configure(state='disabled' if t else 'normal')
        self.sync_buttons[1].configure(state='disabled' if t or self.busy else 'normal')
        larp = self.folder.get().strip().strip('"')
        self.status.unbind('<Button-1>')
        if not larp:
            self.status.configure(text='Choose your Larp folder (the one with series-x.cmd).', foreground='#b00')
            return
        problems = launcher.check_install(larp)
        if not problems:
            self.status.configure(text='Ready. Game: %s' % launcher.game_dir(larp), foreground='#2e7d32')
        elif (Path(larp) / 'bin' / 'larp.exe').is_file():      # only the game folder is missing
            self.status.configure(text=problems[0] + '  -> click here to choose it', foreground='#b00')
            self.status.bind('<Button-1>', lambda _: self.choose_game())
        else:
            self.status.configure(text=' '.join(problems), foreground='#b00')

    def toggle_testing(self):
        if not self.testing.get():
            if not messagebox.askyesno(TITLE, 'Turn testing mode off?\n\nPushes will then write your PC saves to the Xbox '
                                       'cloud (after checking which copy is newer and backing up the cloud saves).',
                                       icon='warning'):
                self.testing.set(True)
        self.cfg['testing_mode'] = self.testing.get()
        config.save(self.cfg)
        self.say('Testing mode %s.' % ('ON: nothing will be sent to the Xbox' if self.cfg['testing_mode'] else 'OFF'))
        self.refresh()

    def browse(self):
        d = filedialog.askdirectory(title='Your Larp folder (the one with series-x.cmd)')
        if d:
            self.folder.set(d)
            self.store()

    def choose_game(self):
        d = filedialog.askdirectory(title='The game folder (the one with game_scarlett_master.exe)')
        if d:
            try:
                launcher.set_game_dir(self.folder.get(), d)
                self.say('Game folder set: ' + d)
            except launcher.LaunchError as e:
                messagebox.showerror(TITLE, str(e))
            self.refresh()

    def open(self, p):
        p = Path(p)
        if p.exists():
            os.startfile(p)
        else:
            messagebox.showinfo(TITLE, '%s does not exist yet.' % p)

    # ---------------------------------------------------------------- plumbing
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

    def ask(self, kind, text):
        """A message box shown by the window's thread, from a worker thread; returns its answer."""
        done, box = threading.Event(), {}

        def show():
            box['r'] = getattr(messagebox, kind)(TITLE, text, icon='warning')
            done.set()
        self.q.put(show)
        done.wait()
        return box['r']

    def set_busy(self, busy):
        self.busy = busy
        self.play_btn.configure(state='disabled' if busy else 'normal', text='PLAYING...' if busy else 'PLAY')
        self.sync_buttons[0].configure(state='disabled' if busy else 'normal')
        self.refresh()

    def worker(self, fn):
        if self.busy:
            return
        self.store()
        if not self.cfg['larp']:
            messagebox.showerror(TITLE, 'Choose your Larp folder first.')
            return
        self.set_busy(True)

        def body():
            try:
                fn()
            except TestingMode as e:
                self.say('TESTING MODE: %s' % e)
            except Exception as e:
                self.say('ERROR: %s' % e)
                self.q.put(lambda: messagebox.showerror(TITLE, str(e)))
            finally:
                self.q.put(lambda: self.set_busy(False))
        threading.Thread(target=body, daemon=True).start()

    def guarded(self, label, fn, question):
        """Run fn(force); on a safety stop, show why and ask whether to go ahead."""
        try:
            return fn(False)
        except NeedsConfirm as e:
            self.say('STOPPED: %s' % e)
            if self.ask('askyesno', '%s\n\n%s' % (e, question)):
                self.say('=== %s (confirmed) ===' % label)
                return fn(True)
            self.say('%s cancelled.' % label)
            return None

    # ---------------------------------------------------------------- actions
    def play(self):
        def go():
            c = self.cfg
            larp, inc = c['larp'], c['include_settings']
            problems = launcher.check_install(larp)
            if problems:
                raise launcher.LaunchError(' '.join(problems))
            if c['auto_pull']:
                self.say('\n=== PULL before playing ===')
                try:
                    pull(larp, force=False, include_settings=inc, log=self.say)
                except NeedsConfirm as e:
                    self.say('STOPPED: %s' % e)
                    a = self.ask('askyesnocancel', '%s\n\nYes: pull anyway (PC saves are backed up first)\n'
                                 'No: play without pulling\nCancel: don\'t play' % e)
                    if a is None:
                        self.say('Not started.')
                        return
                    if a:
                        pull(larp, force=True, include_settings=inc, log=self.say)
                    else:
                        self.say('Playing without pulling.')
                except Exception as e:       # sign-in or network trouble must not block playing
                    self.say('Pull failed: %s' % e)
                    if not self.ask('askyesno', 'Pulling from the Xbox failed:\n%s\n\nPlay with the saves already in '
                                    'Larp?' % e):
                        return
            self.say('\n=== PLAY (%s) ===' % ('Series S' if c['game']['console'] == 'series-s' else 'Series X'))
            p, used = launcher.start(larp, c['game'], c['use_larp_scripts'])
            self.say('Larp started%s. Waiting for the game to close...' % (' with: ' + used if used else ''))
            code = p.wait()
            hint = launcher.exit_hint(code)
            self.say('Game closed (exit code %d). %s' % (code, hint))
            if not c['auto_push']:
                return
            if c['testing_mode']:
                self.say('Testing mode: not pushing. Your PC progress stays in Larp.')
                return
            if code != 0 and not self.ask('askyesno', 'The game did not exit cleanly (code %d).\n%s\n\nPush the save '
                                          'to the Xbox anyway?' % (code, hint)):
                self.say('Not pushed.')
                return
            self.say('\n=== PUSH after playing ===')
            self.guarded('PUSH', lambda f: push(larp, testing=c['testing_mode'], force=f, include_settings=inc,
                                                log=self.say), 'Push anyway? (the cloud saves are backed up first)')
        self.worker(go)

    def run(self, what, harvest=None):
        def go():
            c = self.cfg
            larp, inc = c['larp'], c['include_settings']
            self.say('\n=== %s ===' % what.upper())
            if what == 'pull':
                self.guarded('PULL', lambda f: pull(larp, harvest=harvest, force=f, include_settings=inc, log=self.say),
                             'Pull anyway? (the PC saves are backed up first)')
            else:
                self.guarded('PUSH', lambda f: push(larp, testing=c['testing_mode'], force=f, include_settings=inc,
                                                    log=self.say),
                             'Push anyway? (the cloud saves are backed up first)')
        self.worker(go)

    def pull_export(self):
        d = filedialog.askdirectory(title='The GTA VI folder of an xbox-save-harvest export (has export_manifest.json)')
        if d:
            self.run('pull', harvest=d)

    def choose_backup(self):
        items = list_backups()
        if not items:
            messagebox.showinfo(TITLE, 'There are no backups yet.')
            return
        win = tk.Toplevel(self.root)
        win.title('Restore a backup')
        win.geometry('640x380')
        ttk.Label(win, padding=8, wraplength=620, text=(
            'Newest first. PC backups go back into Larp; Xbox backups go back into the Xbox cloud (not in testing mode). '
            'What it would change is shown before anything is restored, and the current saves are backed up first.')
                  ).pack(fill='x')
        lb = tk.Listbox(win, font=('Consolas', 9))
        lb.pack(fill='both', expand=True, padx=8)
        for p, kind, label in items:
            lb.insert('end', '%-5s %s' % ('PC' if kind == 'larp' else 'Xbox', label))

        def go():
            sel = lb.curselection()
            if not sel:
                return
            win.destroy()
            path = str(items[sel[0]][0])

            def body():
                c = self.cfg
                self.say('\n=== RESTORE %s ===' % Path(path).name)
                self.guarded('RESTORE', lambda f: restore(c['larp'], path, testing=c['testing_mode'], force=f,
                                                          log=self.say), 'Restore it?')
            self.worker(body)
        ttk.Button(win, text='Restore selected', command=go).pack(pady=8)

    def nv(self, mb):
        try:
            launcher.nv_profile(self.folder.get(), mb)
            self.say('Ran larp.exe nv-profile --mb %d (as admin).' % mb)
        except Exception as e:
            messagebox.showerror(TITLE, str(e))


def run():
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0
