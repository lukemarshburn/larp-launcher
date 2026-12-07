# Larp Launcher - GNU GPL v3; see LICENSE.
"""The launcher window: Play (pull -> start Larp -> wait -> push), game settings, and saves/backups."""
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from . import config, launcher, theme, updates
from .theme import BAD, GOOD, MUTED, WARN
from .sync import (NeedsConfirm, TestingMode, app_dir, backups_dir, larp_running, list_backups, pull, push,
                   restore)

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
        sh = root.winfo_screenheight()
        root.geometry('900x%d' % max(min(780, sh - 90), 600))     # leave room for the taskbar on 768p screens
        root.minsize(800, 600)
        theme.apply(root)
        theme.set_icon(root)
        theme.Header(root, TITLE, 'GTA VI  \u00b7  VICE CITY\nXBOX SAVE SYNC').pack(fill='x')

        top = ttk.Frame(root, padding=(10, 10, 10, 0), style='Top.TFrame')
        top.pack(fill='x')
        ttk.Label(top, text='Larp folder:', style='Top.TLabel').pack(side='left')
        self.folder = tk.StringVar(value=self.cfg['larp'])
        e = ttk.Entry(top, textvariable=self.folder)
        e.pack(side='left', fill='x', expand=True, padx=6)
        e.bind('<FocusOut>', lambda _: self.refresh())
        ttk.Button(top, text='Browse...', command=self.browse).pack(side='left')
        self.status = ttk.Label(root, padding=(10, 4), style='Top.TLabel')
        self.status.pack(fill='x')

        self.testing = tk.BooleanVar(value=self.cfg['testing_mode'])
        self.banner = tk.Label(root, anchor='w', padx=12, pady=5, font=('Segoe UI', 9, 'bold'))
        self.banner.pack(fill='x', padx=10)

        # the log is packed first (at the bottom) so it always keeps its space; the tabs get the rest
        self.log = scrolledtext.ScrolledText(root, height=6 if sh > 860 else 4, state='disabled', font=theme.MONO)
        theme.text_widget(self.log)
        self.log.pack(side='bottom', fill='x', padx=10, pady=10)
        nb = ttk.Notebook(root)
        nb.pack(fill='both', expand=True, padx=10, pady=(6, 0))
        self.build_play(nb)
        self.build_settings(nb)
        self.build_saves(nb)
        self.build_updates(nb)

        self.refresh()
        self.say('Ready. Play starts Larp and, when the game closes, pushes your PC progress back (not in testing mode). '
                 'Pulling from the Xbox first is optional and never replaces a newer PC save.')
        root.after(100, self.drain)
        root.after(1500, self.startup_check)

    # ---------------------------------------------------------------- tabs
    def build_play(self, nb):
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text='  Play  ')
        left = ttk.Frame(f)
        left.pack(side='left', fill='y')
        self.play_btn = theme.play_button(left, self.play)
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
        ttk.Label(right, text='XBOX SAVE SYNC', style='Head.TLabel').pack(anchor='w', pady=(0, 4))
        ttk.Checkbutton(right, text='Pull my save from the Xbox before playing (skipped if the PC save is newer)',
                        variable=self.auto_pull,
                        command=self.store).pack(anchor='w')
        self.push_chk = ttk.Checkbutton(right, text='Push my save to the Xbox after the game closes',
                                        variable=self.auto_push, command=self.store)
        self.push_chk.pack(anchor='w')
        ttk.Separator(right).pack(fill='x', pady=8)
        ttk.Checkbutton(right, text='Testing mode (never send anything to the Xbox)', variable=self.testing,
                        command=self.toggle_testing).pack(anchor='w')
        ttk.Label(right, text='LAUNCH', style='Head.TLabel').pack(anchor='w', pady=(12, 4))
        self.scripts = tk.BooleanVar(value=self.cfg['use_larp_scripts'])
        ttk.Checkbutton(right, text="Use Larp's own series-x/s.cmd instead (Game settings are then ignored)",
                        variable=self.scripts, command=self.store).pack(anchor='w')
        nv = ttk.Frame(right)
        nv.pack(anchor='w', pady=(6, 0))
        ttk.Label(nv, text='NVIDIA shader heap fix (once, asks for admin):').pack(side='left', padx=(0, 6))
        ttk.Button(nv, text='12 GB+ cards', command=lambda: self.nv(2048)).pack(side='left')
        ttk.Button(nv, text='8-10 GB cards', command=lambda: self.nv(1024)).pack(side='left', padx=6)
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
            ttk.Label(nums, text=label.replace(' (', '\n(') + ':', justify='left').grid(
                row=0, column=2 * j, sticky='w', padx=(0 if j == 0 else 18, 6))
            v = tk.StringVar(value=g.get(key) or '')
            ttk.Entry(nums, textvariable=v, width=7).grid(row=0, column=2 * j + 1, sticky='w')
            self.vars[key] = v
        self.intro = tk.BooleanVar(value=bool(g.get('intro')))
        opts = ttk.Frame(f)
        opts.pack(fill='x', pady=(8, 0))
        ttk.Checkbutton(opts, text='Play the intro video', variable=self.intro).pack(side='left')
        ttk.Button(opts, text='Save settings', style='Accent.TButton', command=lambda: self.store(say=True)).pack(
            side='right')
        ttk.Label(f, text='More settings, one LARP_NAME=value per line (Larp docs/environment-variables.md). A value '
                  'set on this tab wins over the F10 menu; "Game default" leaves it to F10.', style='Muted.TLabel',
                  wraplength=840, justify='left').pack(anchor='w', pady=(6, 2))
        self.extra = tk.Text(f, height=2, font=theme.MONO)
        theme.text_widget(self.extra)
        self.extra.insert('1.0', g.get('extra_env') or '')
        self.extra.pack(fill='x')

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
        ttk.Label(f, foreground=MUTED, wraplength=780, justify='left', text=(
            'Before pulling: save on the Xbox, quit GTA VI to the Home screen, and wait about a minute for it to sync. '
            'Before anything is overwritten, the newer copy is checked and the side being changed is backed up (and '
            'the backup checked). Pushing closes GTA VI on the Xbox if it is running there.')).pack(anchor='w', pady=(10, 0))

    def build_updates(self, nb):
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text='  Larp updates  ')
        info = ttk.Frame(f)
        info.pack(fill='x')
        self.upd_installed = ttk.Label(info, text='Installed Larp: -')
        self.upd_installed.grid(row=0, column=0, sticky='w')
        self.upd_latest = ttk.Label(info, text='Latest for your GPU: not checked yet')
        self.upd_latest.grid(row=1, column=0, sticky='w')
        row = ttk.Frame(f)
        row.pack(anchor='w', pady=(8, 0))
        self.upd_buttons = [ttk.Button(row, text='Check now', command=lambda: self.check_updates(interactive=True)),
                            ttk.Button(row, text='Update Larp now', command=self.install_update),
                            ttk.Button(row, text='Undo the last Larp update', command=self.rollback_update)]
        for b in self.upd_buttons:
            b.pack(side='left', padx=(0, 6))
        ttk.Button(row, text='Open releases page', command=lambda: os.startfile(
            'https://github.com/%s/releases' % updates.REPO)).pack(side='left')
        opts = ttk.Frame(f)
        opts.pack(anchor='w', pady=(10, 0))
        self.upd_mode = tk.StringVar(value=self.cfg['larp_updates'])
        self.gpu = tk.StringVar(value=self.cfg['larp_gpu'])
        self.prerel = tk.BooleanVar(value=self.cfg['larp_prerelease'])
        rows = (('When a new Larp is out:', self.upd_mode,
                 (('notify', 'Ask me'), ('auto', 'Install it automatically (before playing)'), ('off', "Don't check"))),
                ('Graphics card:', self.gpu, (('nvidia', 'NVIDIA'), ('amd', 'AMD (gets AMD builds only)'))))
        for r, (label, var, options) in enumerate(rows):
            ttk.Label(opts, text=label).grid(row=r, column=0, sticky='w', pady=2)
            line = ttk.Frame(opts)
            line.grid(row=r, column=1, sticky='w', padx=(8, 0), pady=2)
            for v, t in options:
                ttk.Radiobutton(line, text=t, value=v, variable=var, command=self.store).pack(side='left', padx=(0, 18))
        ttk.Checkbutton(opts, text='Include test (pre-release) builds', variable=self.prerel, command=self.store).grid(
            row=2, column=1, sticky='w', padx=(8, 0), pady=2)
        ttk.Label(f, text='Release notes:').pack(anchor='w', pady=(10, 2))
        self.notes = scrolledtext.ScrolledText(f, height=7, wrap='word', font=('Segoe UI', 9), state='disabled')
        theme.text_widget(self.notes)
        self.notes.pack(fill='x')
        ttk.Label(f, foreground=MUTED, wraplength=780, justify='left', text=(
            'Updates come from github.com/larpcity/larp/releases (the UPDATE zip for your card). The download is '
            'checked against GitHub\'s SHA-256; your data, cache, options.ini, controls.ini and game-dir.txt are never '
            'touched; every replaced file is backed up first, and a failed update is undone by itself.')
                  ).pack(anchor='w', pady=(8, 0))
        self.last_check = None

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
        c['larp_updates'], c['larp_gpu'], c['larp_prerelease'] = self.upd_mode.get(), self.gpu.get(), self.prerel.get()
        config.save(c)
        if say:
            self.say('Settings saved.')
        self.refresh()

    def refresh(self):
        t = self.testing.get()
        self.banner.configure(
            text=('TESTING MODE: nothing is sent to the Xbox. PC progress stays in Larp.' if t else
                  'Xbox sync ON: after you play, your PC save is pushed to the Xbox cloud (backed up first).'),
            bg=theme.ORANGE if t else theme.TEAL, fg='#1b0b2e')
        self.push_chk.configure(state='disabled' if t else 'normal')
        self.sync_buttons[1].configure(state='disabled' if t or self.busy else 'normal')
        larp = self.folder.get().strip().strip('"')
        self.status.unbind('<Button-1>')
        if not larp:
            self.status.configure(text='Choose your Larp folder (the one with series-x.cmd).', foreground=BAD)
            return
        problems = launcher.check_install(larp)
        if not problems:
            self.status.configure(text='Ready. Game: %s' % launcher.game_dir(larp), foreground=GOOD)
        elif (Path(larp) / 'bin' / 'larp.exe').is_file():      # only the game folder is missing
            self.status.configure(text=problems[0] + '  -> click here to choose it', foreground=BAD)
            self.status.bind('<Button-1>', lambda _: self.choose_game())
        else:
            self.status.configure(text=' '.join(problems), foreground=BAD)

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
        self.play_btn.configure(state='disabled' if busy else 'normal', text='PLAYING...' if busy else '\u25B6  PLAY',
                                bg='#8a2a5c' if busy else theme.PINK)
        self.sync_buttons[0].configure(state='disabled' if busy else 'normal')
        for b in self.upd_buttons:
            b.configure(state='disabled' if busy else 'normal')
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

    # ---------------------------------------------------------------- Larp updates
    def show_check(self, res):
        self.last_check = res
        inst = res['installed']
        self.upd_installed.configure(text='Installed Larp: %s%s' % (
            inst['label'], '  (a build for another graphics card)' if inst.get('wrong_gpu') else ''))
        lt = res['latest']
        if not lt:
            self.upd_latest.configure(text='Latest for your GPU: no release with a matching UPDATE zip', foreground=BAD)
            notes = ''
        else:
            self.upd_latest.configure(text='Latest for your GPU: %s (%s, %s)%s' % (
                lt['tag'], lt['asset'], (lt['published'] or '')[:10], '  -> UPDATE AVAILABLE' if res['available'] else
                '  (up to date)'), foreground=WARN if res['available'] else GOOD)
            notes = updates.short_notes(lt['notes'])
        self.upd_buttons[1].configure(style='Accent.TButton' if res['available'] else 'TButton')
        self.notes.configure(state='normal')
        self.notes.delete('1.0', 'end')
        self.notes.insert('1.0', notes)
        self.notes.configure(state='disabled')

    def check_updates(self, interactive=False, then=None):
        """Check in the background; then(res) runs in the window's thread."""
        self.store()
        larp = self.cfg['larp']
        if not larp or not (Path(larp) / 'bin' / 'larp.exe').is_file():
            if interactive:
                messagebox.showerror(TITLE, 'Choose your Larp folder first.')
            return
        if interactive:
            self.say('Checking github.com/%s for Larp updates...' % updates.REPO)

        def body():
            try:
                res = updates.check(larp, self.cfg['larp_gpu'], self.cfg['larp_prerelease'])
            except updates.UpdateError as e:
                self.say(str(e))
                return
            self.q.put(lambda: self.show_check(res))
            if interactive or res['available']:
                self.say('Larp: installed %s, latest for %s %s%s.' % (
                    updates.show(res['installed']['version']), self.cfg['larp_gpu'].upper(),
                    res['latest']['tag'] if res['latest'] else 'none',
                    ' - update available' if res['available'] else ' - up to date'))
            if then:
                self.q.put(lambda: then(res))
        threading.Thread(target=body, daemon=True).start()

    def startup_check(self):
        if self.cfg['larp_updates'] == 'off':
            return

        def after(res):
            if not res['available'] or self.busy:
                return
            lt = res['latest']
            if self.cfg['larp_updates'] == 'auto':
                self.install_update(res, confirm=False)
            elif messagebox.askyesno(TITLE, 'Larp %s is out (you have %s).\n\n%s\n\nUpdate Larp now? Your saves, '
                                     'settings and shader cache are kept, and the update can be undone.' % (
                                         lt['tag'], updates.show(res['installed']['version']),
                                         updates.short_notes(lt['notes'], 600))):
                self.install_update(res, confirm=False)
        self.check_updates(then=after)

    def install_update(self, res=None, confirm=True):
        res = res or self.last_check
        if res is None:
            self.check_updates(interactive=True, then=lambda r: self.install_update(r, confirm))
            return
        if not res['available']:
            messagebox.showinfo(TITLE, 'Larp is up to date.')
            return
        if confirm and not messagebox.askyesno(TITLE, 'Update Larp to %s now?' % res['latest']['tag']):
            return

        def go():
            self.say('\n=== LARP UPDATE to %s ===' % res['latest']['tag'])
            updates.update_now(self.cfg['larp'], self.cfg['larp_gpu'], self.cfg['larp_prerelease'],
                               app_dir() / 'downloads', backups_dir(), log=self.say, running=larp_running, result=res)
            self.q.put(lambda: self.check_updates())
        self.worker(go)

    def rollback_update(self):
        rb = updates.rollbacks(backups_dir())
        if not rb:
            messagebox.showinfo(TITLE, 'No Larp update has been installed by the launcher yet.')
            return
        if not messagebox.askyesno(TITLE, 'Undo the last Larp update?\n\n%s' % rb[0].name):
            return

        def go():
            self.say('\n=== UNDO LARP UPDATE ===')
            updates.rollback(self.cfg['larp'], rb[0], log=self.say, running=larp_running)
            rb[0].rename(rb[0].with_name('undone-' + rb[0].name))
            self.q.put(lambda: self.check_updates())
        self.worker(go)

    # ---------------------------------------------------------------- actions
    def play(self):
        def go():
            c = self.cfg
            larp, inc = c['larp'], c['include_settings']
            problems = launcher.check_install(larp)
            if problems:
                raise launcher.LaunchError(' '.join(problems))
            if c['larp_updates'] == 'auto':
                try:
                    updates.update_now(larp, c['larp_gpu'], c['larp_prerelease'], app_dir() / 'downloads', backups_dir(),
                                       log=self.say, running=larp_running)
                except updates.UpdateError as e:          # an update problem must not stop playing
                    self.say('Larp update skipped: %s' % e)
            if c['auto_pull']:
                self.say('\n=== PULL before playing ===')
                try:
                    pull(larp, force=False, include_settings=inc, log=self.say, skip_if_pc_newer=True)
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