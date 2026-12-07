# Larp Launcher - GNU GPL v3; see LICENSE.
"""Vice City look: night-purple background, neon pink and teal, a sunset header with palms."""
import tkinter as tk
from pathlib import Path
from tkinter import ttk

ASSETS = Path(__file__).resolve().parent / 'assets'      # bundled into the exe by --add-data

BG = '#1b0b2e'          # night purple
PANEL = '#241040'       # tab body
FIELD = '#120720'       # inputs, log
LINE = '#4a2a6e'
TEXT = '#f3e9ff'
MUTED = '#b9a3d6'
PINK = '#ff2e88'
PINK_HI = '#ff6fb0'
TEAL = '#21e6d8'
ORANGE = '#ffa53d'
GOOD = '#3df2c2'
BAD = '#ff5c7a'
WARN = ORANGE

UI = ('Segoe UI', 10)
UI_BOLD = ('Segoe UI', 10, 'bold')
MONO = ('Consolas', 9)
SCRIPT_FONTS = ('Segoe Script', 'Brush Script MT', 'Lucida Handwriting', 'Freestyle Script')


def script_font(size=30):
    """The Vice City logo look: the first brush-script font Windows has, else bold italic."""
    from tkinter import font
    have = {f.lower() for f in font.families()}
    for f in SCRIPT_FONTS:
        if f.lower() in have:
            return (f, size, 'bold')
    return ('Segoe UI', size, 'bold italic')


def apply(root):
    root.configure(bg=BG)
    s = ttk.Style(root)
    s.theme_use('clam')
    s.configure('.', background=BG, foreground=TEXT, fieldbackground=FIELD, bordercolor=LINE, darkcolor=BG,
                lightcolor=BG, troughcolor=FIELD, focuscolor=PINK, selectbackground=PINK, selectforeground='white',
                insertcolor=TEXT, font=UI)
    for w in ('TFrame', 'TLabel', 'TCheckbutton', 'TRadiobutton'):
        s.configure(w, background=PANEL)
    s.configure('Top.TFrame', background=BG)
    s.configure('Top.TLabel', background=BG, foreground=MUTED)
    s.configure('Muted.TLabel', foreground=MUTED)
    s.configure('Head.TLabel', foreground=TEAL, font=UI_BOLD)
    for w in ('TCheckbutton', 'TRadiobutton'):
        s.configure(w, foreground=TEXT, indicatorbackground=FIELD, indicatorforeground=PINK, upperbordercolor=LINE,
                    lowerbordercolor=LINE)
        s.map(w, background=[('active', PANEL)], foreground=[('disabled', '#6d5a86')],
              indicatorbackground=[('selected', PINK), ('active', '#3a1d5c')],
              indicatorforeground=[('selected', 'white')])
    s.configure('TButton', background='#33175a', foreground=TEXT, bordercolor=LINE, padding=(12, 5),
                focusthickness=0, relief='flat')
    s.map('TButton', background=[('disabled', '#2a1445'), ('pressed', PINK), ('active', '#4a2380')],
          foreground=[('disabled', '#6d5a86')], bordercolor=[('active', PINK)])
    s.configure('Accent.TButton', background=PINK, foreground='white', bordercolor=PINK)
    s.map('Accent.TButton', background=[('disabled', '#5a2a4a'), ('pressed', ORANGE), ('active', PINK_HI)])
    s.configure('TEntry', fieldbackground=FIELD, foreground=TEXT, bordercolor=LINE, padding=(4, 2))
    s.map('TEntry', bordercolor=[('focus', TEAL)])
    s.configure('TCombobox', fieldbackground=FIELD, background='#33175a', foreground=TEXT, arrowcolor=TEAL,
                bordercolor=LINE, padding=3)
    s.map('TCombobox', fieldbackground=[('readonly', FIELD)], foreground=[('readonly', TEXT)],
          selectbackground=[('readonly', FIELD)], selectforeground=[('readonly', TEXT)], bordercolor=[('focus', TEAL)])
    root.option_add('*TCombobox*Listbox.background', FIELD)
    root.option_add('*TCombobox*Listbox.foreground', TEXT)
    root.option_add('*TCombobox*Listbox.selectBackground', PINK)
    root.option_add('*TCombobox*Listbox.selectForeground', 'white')
    s.configure('TNotebook', background=BG, borderwidth=0, tabmargins=(0, 4, 0, 0))
    s.configure('TNotebook.Tab', background='#170826', foreground=MUTED, bordercolor=BG, padding=(16, 7),
                font=UI_BOLD)
    s.map('TNotebook.Tab', background=[('selected', PANEL), ('active', '#2c1250')],
          foreground=[('selected', PINK), ('active', TEXT)], expand=[('selected', (0, 2, 0, 0))])
    s.configure('TSeparator', background=LINE)
    s.configure('Vertical.TScrollbar', background='#33175a', troughcolor=FIELD, arrowcolor=TEAL, bordercolor=FIELD)


def image(root, name):
    """A bundled PNG as a Tk image, or None if it can't be loaded."""
    try:
        return tk.PhotoImage(master=root, file=str(ASSETS / name))
    except (tk.TclError, OSError):
        return None


def set_icon(root):
    try:
        if (ASSETS / 'icon.ico').is_file() and root.tk.call('tk', 'windowingsystem') == 'win32':
            root.iconbitmap(default=str(ASSETS / 'icon.ico'))
        else:
            root._icon = image(root, 'icon.png')
            if root._icon:
                root.iconphoto(True, root._icon)
    except tk.TclError:
        pass


def text_widget(w):
    """Colours for tk.Text / ScrolledText."""
    w.configure(bg=FIELD, fg=TEXT, insertbackground=TEAL, selectbackground=PINK, selectforeground='white',
                relief='flat', highlightthickness=1, highlightbackground=LINE, highlightcolor=TEAL, padx=8, pady=6)


def play_button(parent, command):
    b = tk.Button(parent, text='\u25B6  PLAY', command=command, font=('Segoe UI', 20, 'bold'), bg=PINK, fg='white',
                  activebackground=ORANGE, activeforeground='white', disabledforeground='#ffd0e4', relief='flat',
                  bd=0, padx=42, pady=14, cursor='hand2', highlightthickness=0)
    b.bind('<Enter>', lambda _: b['state'] != 'disabled' and b.configure(bg=PINK_HI))
    b.bind('<Leave>', lambda _: b.configure(bg=PINK if b['state'] != 'disabled' else '#8a2a5c'))
    return b


def _mix(a, b, t):
    a, b = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return '#%02x%02x%02x' % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


SKY = ['#14082a', '#3b0f5c', '#8a1a7a', '#e0306f', '#ff7a45', '#ffb347']


class Header(tk.Canvas):
    """Sunset over the ocean, palms on both sides, and the title in neon."""

    def __init__(self, parent, title, subtitle, height=132):
        super().__init__(parent, height=height, bg=BG, highlightthickness=0, bd=0)
        self.title, self.subtitle, self.font = title, subtitle, script_font(30)
        self.logo = image(self, 'logo-larp.png')             # 'LARP' from Luke's pixel-art logo, 2x (382x118)
        self.bind('<Configure>', lambda e: self.draw(e.width, e.height))

    def draw(self, w, h):
        self.delete('all')
        horizon = int(h * 0.72)
        # sky: banded gradient
        n = len(SKY) - 1
        for y in range(horizon):
            t = y / max(horizon - 1, 1) * n
            i = min(int(t), n - 1)
            self.create_line(0, y, w, y, fill=_mix(SKY[i], SKY[i + 1], t - i))
        # sun with retro stripes, right of the title
        cx, r = int(w * 0.80), int(h * 0.42)
        self.create_oval(cx - r, horizon - r, cx + r, horizon + r, fill='#ffcf5a', outline='')
        self.create_oval(cx - r + 6, horizon - r + 6, cx + r - 6, horizon + r - 6, fill='#ff9a4a', outline='')
        for k, y in enumerate(range(horizon - r // 2, horizon, 7)):
            self.create_rectangle(cx - r, y, cx + r, y + 1 + k // 2, fill=_mix('#e0306f', '#ff7a45', 0.6), outline='')
        # ocean with glints
        for y in range(horizon, h):
            t = (y - horizon) / max(h - horizon, 1)
            self.create_line(0, y, w, y, fill=_mix('#2a0f55', '#0c0418', t))
        for k in range(6):
            y = horizon + 3 + k * 5
            half = max(r - k * 14, 10)
            self.create_line(cx - half, y, cx + half, y, fill=_mix('#ff9a4a', '#2a0f55', k / 6), width=2)
        self.create_line(0, h - 2, w, h - 2, fill=PINK, width=2)
        self.create_line(0, h - 4, w, h - 4, fill=TEAL)
        # palms
        self.palm(int(w * 0.06), h, 1.0, -1)
        self.palm(int(w * 0.13), h, 0.75, 1)
        self.palm(int(w * 0.93), h, 1.05, 1)
        self.palm(int(w * 0.86), h, 0.7, -1)
        if self.logo:
            lx = int(w * 0.15)
            self.create_image(lx, (h - 3) // 2, image=self.logo, anchor='w')
            sx = lx + self.logo.width() + 14
            for i, line in enumerate(self.subtitle.split('\n')):
                self.create_text(sx + 1, int(h * 0.5) + i * 17 + 1, text=line, font=('Segoe UI', 9, 'bold'),
                                 fill='#2a0f55', anchor='w')
                self.create_text(sx, int(h * 0.5) + i * 17, text=line, font=('Segoe UI', 9, 'bold'), fill='#ffe8f4',
                                 anchor='w')
            return
        # no logo file: the title in neon (teal glow under pink), subtitle under it
        from tkinter import font
        f = font.Font(self, font=self.font)
        fh = f.metrics('linespace')
        tx, ty = int(w * 0.19), max(int(h * 0.42) - fh // 2, 4)
        for dx, dy in ((3, 3), (2, 2)):
            self.create_text(tx + dx, ty + dy, text=self.title, font=self.font, fill='#0b6f78', anchor='nw')
        self.create_text(tx + 1, ty + 1, text=self.title, font=self.font, fill=TEAL, anchor='nw')
        self.create_text(tx, ty, text=self.title, font=self.font, fill=PINK, anchor='nw')
        self.create_text(tx + 4, ty + fh + 2, text=self.subtitle.replace('\n', '  \u00b7  '), font=('Segoe UI', 9, 'bold'), fill='#ffe8f4',
                         anchor='nw')

    def palm(self, x, base, s, lean):
        top_x, top_y = x + lean * 18 * s, base - 100 * s
        pts = []
        for i in range(9):                     # gently curved trunk
            t = i / 8
            pts += [x + lean * 18 * s * t ** 2, base - 100 * s * t]
        self.create_line(*pts, fill='#0a0414', width=max(int(6 * s), 3), smooth=True, capstyle='round')
        fronds = [(-1, -0.15), (-0.8, 0.35), (-0.35, 0.6), (0.35, 0.6), (0.8, 0.35), (1, -0.15), (0.1, -0.5)]
        for dx, dy in fronds:
            ex, ey = top_x + dx * 46 * s, top_y + dy * 30 * s + 8 * s
            mx, my = top_x + dx * 26 * s, top_y - 12 * s + dy * 6 * s
            self.create_polygon(top_x, top_y, mx, my - 5 * s, ex, ey, mx, my + 4 * s, fill='#0a0414', outline='',
                                smooth=True)