"""Mock Mode in the main window (folder profiles only, e.g. vanilla Diablo II 1.14d; Median XL looks as before).

A small "Mock Mode" toggle at the very right of the top bar switches the mode (kept in the settings as
'mock_mode'). While it is on, a "Mock" tab offers three sub tabs:
- Generator: preset + name + a big Generate button; every user-changeable stat as a prefilled field (spin boxes,
  check boxes, combo boxes) in groups (tabs on the left, each a scroll area): Mana / TK, Life / regen, Auras (with
  the source count next to each aura), Damage, Stun / Delirium, Defenses, Speeds, NV / switch. Check (and
  Generate) validates the form, shows problems next to their fields and fills the summary panel on the right.
  Generate writes a NEW .d2s in the profile's save folder without a question (never overwrites: a free name);
- Analyzer: the checks and the same summary panel for the loaded character;
The summary panel (SummaryPanel) shows ONE weapon switch (A / B, weapon slots I / II): the other switch's items
count nothing. The engine is mxl_mock (no GUI there)."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import mxl_mock as M
import mxl_scroll
from mxl_lang import T

TAB = 'Mock'
SETTING = 'mock_mode'
COLORS = {M.GOOD: '#3fa34d', M.WARN: '#d9a520', M.BAD: '#e0524a', M.INFO: ''}
_state = {'app': None, 'var': None, 'button': None, 'page': None, 'lvar': None, 'lbutton': None, 'llabel': None}


def sort_labels(labels):
    """Form labels 'crs Crystal Sword' sorted by the displayed name (the words after the code), case-insensitive."""
    def key(label):
        parts = str(label).split(None, 1)
        return ((parts[1] if len(parts) > 1 else parts[0] if parts else '').casefold(), str(label).casefold())
    return sorted(labels, key=key)


def _label_name(label):
    parts = str(label).split(None, 1)
    return parts[1] if len(parts) > 1 else str(label)


def next_match(labels, current, char, whole=False):
    """Index of the next label whose displayed name starts with char, searching after `current` (-1 = none) and
    wrapping round (the current one last); None when no name starts with it."""
    c = str(char or '').casefold()
    n = len(labels)
    if not c or not n:
        return None
    for step in range(1, n + 1):
        i = (current + step) % n
        if (str(labels[i]) if whole else _label_name(labels[i])).casefold().startswith(c):
            return i
    return None


def letter_jump(combo, whole=False):
    """A letter key on a readonly Combobox selects the next entry starting with it; in its open dropdown it moves
    the highlight there (cycling, wrapping). whole: match the whole label, not the words after its code."""
    def values():
        return list(combo.cget('values'))

    def pick(event):
        if not event.char or not event.char.isprintable() or event.char.isspace():
            return None
        labels = values()
        i = next_match(labels, combo.current(), event.char, whole)
        if i is not None:
            combo.current(i)
            combo.event_generate('<<ComboboxSelected>>')
        return 'break'

    def pick_list(lb, char):
        if not char or not char.isprintable() or char.isspace():
            return None
        call = combo.tk.call
        labels = list(call(lb, 'get', 0, 'end'))
        sel = call(lb, 'curselection')
        i = next_match(labels, int(sel[0]) if sel else -1, char, whole)
        if i is not None:
            call(lb, 'selection', 'clear', 0, 'end')
            call(lb, 'selection', 'set', i)
            call(lb, 'activate', i)
            call(lb, 'see', i)
        return 'break'

    def posting():
        try:
            lb = str(combo.tk.call('ttk::combobox::PopdownWindow', str(combo))) + '.f.l'
            if not getattr(combo, '_letter_jump_bound', False):
                combo._letter_jump_bound = True
                cmd = combo.register(lambda char, lb=lb: pick_list(lb, char))
                combo.tk.call('bind', lb, '<KeyPress>', cmd + ' %A')
        except tk.TclError:
            pass

    combo.bind('<KeyPress>', pick, add='+')
    combo.configure(postcommand=posting)


def _setting(default=False):
    try:
        import settings
        v = settings.get(SETTING)
        return bool(v) if v is not None else default
    except Exception:
        return default


def _put(value):
    try:
        import settings
        settings.put(SETTING, bool(value))
    except Exception as e:
        print('mock mode setting not saved:', e)


def holds_saves():
    """Mock Mode is on: item edits of the Character tab stay in memory until SAVE (no autosave)."""
    var = _state.get('var')
    try:
        return var is not None and bool(var.get()) and enabled()
    except tk.TclError:
        return False


_SIZE_WARNED = set()                    # characters warned this session (the 8 KB note comes once each)
SIZE_WARNING_SETTING = 'mock_size_warning'


def size_warning(parent, path):
    """After a manual SAVE in Mock Mode: a character file over 8191 bytes may be refused when joining a game.
    Said once per character and session; 'Don't remind me' switches it off (setting mock_size_warning)."""
    import settings
    try:
        if not holds_saves() or settings.get(SIZE_WARNING_SETTING) is False:
            return None
        size = os.path.getsize(path)
    except (OSError, tk.TclError):
        return None
    key = os.path.normcase(os.path.abspath(path))
    if size < M.FILE_LIMIT or key in _SIZE_WARNED:
        return None
    _SIZE_WARNED.add(key)
    title = T('mock.size.title', 'Character over 8 KB')
    text = T('mock.size.text', '{name} is {size:,} bytes, over the {limit:,} bytes the game accepts. The game may '
             'refuse this character when it joins a game.', name=os.path.splitext(os.path.basename(path))[0],
             size=size, limit=M.FILE_LIMIT - 1)
    result = {'off': False}
    top = tk.Toplevel(parent)
    top.withdraw()
    top.title(title)
    top.transient(parent.winfo_toplevel())
    top.resizable(False, False)
    body = ttk.Frame(top, padding=14)
    body.pack(fill='both', expand=True)
    ttk.Label(body, text=text, wraplength=380, justify='left').pack(anchor='w')
    row = ttk.Frame(body)
    row.pack(anchor='e', pady=(12, 0))

    def close(off=False):
        result['off'] = off
        top.destroy()

    ok = ttk.Button(row, text=T('mock.size.ok', 'OK'), command=close)
    ok.pack(side='right')
    ttk.Button(row, text=T('mock.size.off', "Don't remind me"), command=lambda: close(True)).pack(side='right', padx=(0, 6))
    top.protocol('WM_DELETE_WINDOW', close)
    top.bind('<Return>', lambda e: close())
    top.bind('<Escape>', lambda e: close())
    top.update_idletasks()
    try:
        p = parent.winfo_toplevel()
        top.geometry(f'+{p.winfo_rootx() + max(0, (p.winfo_width() - top.winfo_reqwidth()) // 2)}'
                     f'+{p.winfo_rooty() + max(0, (p.winfo_height() - top.winfo_reqheight()) // 3)}')
    except tk.TclError:
        pass
    top.deiconify()
    ok.focus_set()
    try:
        top.grab_set()
    except tk.TclError:
        pass
    _state['size_dialog'] = top
    top.wait_window()
    _state['size_dialog'] = None
    if result['off']:
        settings.put(SIZE_WARNING_SETTING, False)
    return result['off']


def enabled():
    """Show Mock Mode for a loaded Diablo II folder profile."""
    try:
        import mxl_profile
        return bool((mxl_profile.active() or {}).get('supported'))
    except Exception:
        return False


def install(App):
    """The toggle in the top bar (after mxl_toolbar: it stays at the right end, the bar counts its width)."""
    o_build = App._build

    def _build(self):
        o_build(self)
        if not enabled():
            return
        try:
            _make_toggle(self)
        except Exception as e:
            print('mock mode disabled:', type(e).__name__, e)

    App._build = _build


def _make_toggle(app):
    bar = app.char_combo.master
    var = tk.BooleanVar(value=_setting())
    b = ttk.Checkbutton(bar, text=T('mock.toggle', 'Mock Mode'), variable=var, style='Toolbutton',
                        command=lambda: set_mode(var.get()), takefocus=False)
    first = (bar.pack_slaves() or [None])[0]
    b.pack(side='right', padx=(2, 4), **({'before': first} if first is not None else {}))
    import mxl_legit
    if var.get() and mxl_legit.enabled():                  # both saved on: Mock Mode wins
        mxl_legit.set_enabled(False)
    lvar = tk.BooleanVar(value=mxl_legit.enabled())
    lb = ttk.Checkbutton(bar, text=T('legit.toggle', 'Legit Mode'), variable=lvar, style='Toolbutton',
                         command=lambda: set_legit(lvar.get()), takefocus=False)
    lb.pack(side='right', padx=(2, 2), before=b)
    _Tip(lb, T('legit.label', mxl_legit.LABEL))
    ll = ttk.Label(bar, text=T('legit.label', mxl_legit.LABEL))
    _state.update(app=app, var=var, button=b, lvar=lvar, lbutton=lb, llabel=ll,
                  legit_tables=bool(mxl_legit.enabled()))   # the tables this run loaded (stock-only or not)
    if lvar.get():
        ll.pack(side='right', padx=(2, 4), before=lb)
        mxl_legit.set_enabled(True)
        _warm_legit()
    import mxl_mock_zoom                                   # dragging the window bigger scales the UI (Mock Mode)
    _state['zoom'] = mxl_mock_zoom.Zoom(app.root, lambda: bool(var.get()))
    tb = getattr(app, 'toolbar', None)
    if tb is not None and hasattr(tb, '_needed'):            # the bar's layout leaves room for the toggle
        o_needed = tb._needed
        tb._needed = lambda hidden: (o_needed(hidden) + b.winfo_reqwidth() + lb.winfo_reqwidth() + 12
                                     + (ll.winfo_reqwidth() + 6 if lvar.get() else 0))
        tb.state = None
        try:
            tb.layout()
        except Exception:
            pass
    if var.get():
        app.root.after_idle(lambda: set_mode(True, select=False))


def legit_on():
    """Legit mode is on (checkbox and setting); exclusive with Mock Mode."""
    var = _state.get('lvar')
    try:
        return var is not None and bool(var.get()) and enabled()
    except tk.TclError:
        return False


def _warm_legit():
    """Reads the stock tables in the background (a few seconds) so the first check does not stall."""
    import threading
    import mxl_legit
    threading.Thread(target=mxl_legit.prepare, daemon=True).start()


def set_legit(on):
    """Legit Mode on/off (kept in the settings as 'legit_mode'); turning it on turns Mock Mode off."""
    import mxl_legit
    if not enabled():                                    # Median XL: no Legit mode
        return
    on = bool(on)
    lvar, ll, lb = _state.get('lvar'), _state.get('llabel'), _state.get('lbutton')
    if lvar is None:
        return
    if lvar.get() != on:
        lvar.set(on)
    mxl_legit.set_enabled(on)
    _state.setdefault('legit_tables', on)
    try:
        import mxl_profile
        if on != _state['legit_tables'] and mxl_profile.has_non_stock(mxl_legit.game_dir()):
            from tkinter import messagebox
            messagebox.showinfo('Legit Mode', 'This game folder has other .mpq archives or loose Excel files. '
                                'Legit Mode reads only the stock tables (Patch_D2, d2exp, d2data), like the server: '
                                'restart the editor to load ' + ('them.' if on else 'your folder\'s own tables again.'),
                                parent=_state['app'].root)
    except Exception:
        pass
    if on:
        if _state['var'] is not None and _state['var'].get():
            set_mode(False)
        ll.pack(side='right', padx=(2, 4), before=lb)
        _warm_legit()
    else:
        ll.pack_forget()
    try:
        _state['app'].root.event_generate('<<LegitChanged>>')   # the pages redraw their "not legit" borders
    except Exception:
        pass
    tb = getattr(_state['app'], 'toolbar', None)
    if tb is not None and hasattr(tb, 'layout'):
        tb.state = None
        try:
            tb.layout()
        except Exception:
            pass


def set_mode(on, select=True):
    _set_mode(on, select)
    zoom = _state.get('zoom')
    if zoom is not None:
        zoom.top.after_idle(zoom.apply)


def _set_mode(on, select=True):
    """Switches Mock Mode: the Mock tab appears / goes; the choice is kept in the settings."""
    app = _state['app']
    if app is None or not enabled():                     # Median XL: no Mock Mode at all
        return
    if _state['var'] is not None and _state['var'].get() != bool(on):
        _state['var'].set(bool(on))
    _put(on)
    if on and _state.get('lvar') is not None and _state['lvar'].get():     # Mock Mode on => Legit Mode off
        set_legit(False)
    if app is None:
        return
    import mxl_tabs
    nb = mxl_tabs._state.get('nb')
    if on:
        if _state['page'] is not None:
            return
        prev = None
        try:
            prev = nb.select() if nb is not None else None
        except tk.TclError:
            pass
        host = mxl_tabs.host_window(app, TAB)
        if host is None:
            return
        _state['page'] = MockPage(app, host)
        if not select and prev:
            try:
                nb.select(prev)
            except tk.TclError:
                pass
    else:
        page = _state['page']
        _state['page'] = None
        if page is None:
            return
        _state['snap'] = page.snapshot()                 # the inputs carry over to the next page
        job = getattr(page, '_live_job', None)
        if job:                                        # no re-check of a page that is going away
            try:
                page.host.after_cancel(job)
            except Exception:
                pass
            page._live_job = None
        host = page.host
        try:
            if nb is not None and str(host) in nb.tabs():
                nb.forget(host)
        except tk.TclError:
            pass
        mxl_tabs._state['pages'].pop(TAB, None)
        try:
            host.destroy()
        except tk.TclError:
            pass


_VCACHE = {}                                              # the last few validations: a plan costs ~0.4 s


def _validate(key, fields, pre):
    """M.validate, remembered for the same inputs (a rebuilt page, Reset after Reset, a Check after a Check)."""
    try:
        import mxl_legit
        tables = bool(mxl_legit.enabled())
    except Exception:
        tables = None
    ck = (key, tables, tuple(sorted((k, str(v)) for k, v in fields.items())),
          tuple(sorted((k, str(v)) for k, v in pre.items())))
    hit = _VCACHE.get(ck)
    if hit is not None:
        return hit
    r = M.validate(key, fields, pre)
    if len(_VCACHE) >= 6:
        _VCACHE.pop(next(iter(_VCACHE)))
    _VCACHE[ck] = r
    return r


_PCACHE = {}
PINNED = '\x00loaded'                   # never equal to a parsed field value (M.edited)


def _prefill(key, **over):
    """M.prefill, remembered for the same inputs (the page build, Reset and every Check ask for the same plans)."""
    try:
        import mxl_legit
        tables = bool(mxl_legit.enabled())
    except Exception:
        tables = None
    ck = (key, tables, tuple(sorted((k, str(v)) for k, v in over.items())))
    hit = _PCACHE.get(ck)
    if hit is None:
        hit = M.prefill(key, **over)                   # (raises PlanError: nothing is remembered then)
        if len(_PCACHE) >= 12:
            _PCACHE.pop(next(iter(_PCACHE)))
        _PCACHE[ck] = hit
    return dict(hit)



def _grid_checked(path, raw, data):
    """A new mock character never keeps an item hanging off its grid or lying on another: such an item is moved to
    a free cell (Character.fix_grid) and the file written again; when there is no room the file is removed and
    the plan refused. Returns the bytes on disk."""
    import mxl_char as MC
    try:
        ch = MC.Character(path, data)
        bad = ch.grid_problems()
    except Exception as e:                 # not readable here: the editor's own reader will say so
        print('mock: grid check skipped:', e)
        return raw
    if not bad:
        return raw
    try:
        ch.save(backup=False)
    except Exception as e:
        try:
            MC.set_read_only(path, False)
            os.remove(path)
        except OSError:
            pass
        raise M.PlanError(T('mock.err.grid', 'An item does not fit its grid: {error}', error=e))
    print('mock: items moved inside their grid:', '; '.join(ch.grid_fixes or ()))
    with open(path, 'rb') as f:
        return f.read()

class _Tip:
    """A small hover hint (unit and range of a field)."""

    def __init__(self, w, text):
        self.w, self.text, self.top = w, text, None
        if text:
            w.bind('<Enter>', self.show, add='+')
            w.bind('<Leave>', self.hide, add='+')
            w.bind('<ButtonPress>', self.hide, add='+')
            w.bind('<Destroy>', self.hide, add='+')

    DELAY = 450                                     # ms the pointer rests before the hint comes (no flicker on the way past)

    def show(self, _e=None):
        if self.top is not None or getattr(self, '_job', None):
            return
        try:
            self._job = self.w.after(self.DELAY, self._open)
        except tk.TclError:
            self._job = None

    def _open(self):
        self._job = None
        try:
            if self.top is not None or not self.w.winfo_exists():
                return
            px, py = self.w.winfo_pointerxy()
            wx, wy = self.w.winfo_rootx(), self.w.winfo_rooty()
            if not (wx <= px < wx + self.w.winfo_width() and wy <= py < wy + self.w.winfo_height()):
                return                              # the pointer left meanwhile
            self.top = t = tk.Toplevel(self.w)
            t.wm_overrideredirect(True)
            t.wm_geometry(f'+{wx + 12}+{wy + self.w.winfo_height() + 2}')
            tk.Label(t, text=self.text, background='#ffffe0', foreground='#000000', relief='solid', borderwidth=1,
                     wraplength=260, justify='left').pack()
        except tk.TclError:
            self.top = None

    def hide(self, _e=None):
        job, self._job = getattr(self, '_job', None), None
        if job:
            try:
                self.w.after_cancel(job)
            except tk.TclError:
                pass
        if self.top is not None:
            try:
                self.top.destroy()
            except tk.TclError:
                pass
            self.top = None


def _int(s, what):
    s = str(s).strip().replace(' ', '').replace(',', '')
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        raise M.PlanError(T('mock.err.number', '{what}: a whole number', what=what))


SECTION_ORDER = ('Defense targets', 'Checks', 'Caps', 'Auras', 'Weapon set auras', 'Defenses', 'Speeds', 'Damage', 'Life / mana', 'Skills / states',
                 'Clone profile')
SIDE_LABEL = {'A': 'A (weapon I)', 'B': 'B (weapon II)'}


def _bg(w):
    try:
        return ttk.Style(w).lookup('TFrame', 'background') or None
    except tk.TclError:
        return None


_ROWS = {}


def _model_sig(model):
    """What a summary shows, as a comparable value: the model's content (not its identity)."""
    units = tuple((u.kind, u.name, repr(u.lists), u.side, u.ith, u.set_id, repr(u.set_lists)) for u in model['units'])
    rest = tuple((k, repr(v)) for k, v in sorted(model.items()) if k not in ('units', 'set_data', 'set_tables'))
    st = model.get('set_tables')
    return units, rest, id(model.get('set_data')), id(st) if st and st[0] else None


class SummaryPanel:
    """Total stats of ONE weapon switch (the other switch's items count nothing): caps (mana band / off-screen,
    regen, smite, aura damage, file size, lines per list), every active aura with its level, number of sources
    and the sources themselves, the category totals and the clone-profile check. Used by the Generator (the
    plan, no file) and the Analyzer (the loaded character)."""

    def __init__(self, parent, on_change=None, title=None):
        self.on_change = on_change
        self.model, self.role, self.extra = None, None, None
        self._shown = None                            # signature of what the tree shows (see show)
        f = self.frame = ttk.LabelFrame(parent, text=title or T('mock.sum', 'Summary'), padding=2)
        f.columnconfigure(0, weight=1)
        f.rowconfigure(1, weight=1)
        top = ttk.Frame(f)
        top.grid(row=0, column=0, columnspan=2, sticky='ew')
        ttk.Label(top, text=T('mock.switch', 'Switch')).pack(side='left')
        self.side = tk.StringVar(value='A')
        self.side_btn = {}
        for s in ('A', 'B'):
            b = ttk.Radiobutton(top, text=SIDE_LABEL[s], value=s, variable=self.side, command=self.render)
            b.pack(side='left', padx=(2, 0))
            self.side_btn[s] = b
        # the clones' convention: mana / life are tuned with Battle Orders cast
        self.bo = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text=T('mock.bocast', 'BO cast'), variable=self.bo, command=self.render).pack(
            side='left', padx=(6, 0))
        self.tree = ttk.Treeview(f, columns=('value',), show='tree', height=12, selectmode='browse')
        self.tree.column('#0', width=175, stretch=False)
        self.tree.column('value', width=220, stretch=True)
        self.tree.grid(row=1, column=0, sticky='nsew')
        sb = ttk.Scrollbar(f, orient='vertical', command=self.tree.yview)
        sb.grid(row=1, column=1, sticky='ns')
        self.tree.configure(yscrollcommand=sb.set)
        for st, col in COLORS.items():
            if col:
                self.tree.tag_configure(st, foreground=col)
        self.tree.tag_configure('section', font=('TkDefaultFont', 9, 'bold'))

    def show(self, model, role=None, extra=None, side=None):
        """model: mxl_mock model; extra(side, bo) -> [(section, label, text, status)] shown first (the analyzer's
        checks)."""
        self.model, self.role, self.extra = model, role, extra
        if side:
            self.side.set(side)
        act = 'B' if model and model.get('active_weapon') else 'A'
        for s, b in self.side_btn.items():
            b.configure(text=SIDE_LABEL[s] + (' *' if s == act else ''))
        sig = None
        if extra is None and model is not None:       # the same character again (a new model object, equal content):
            try:                                      # the tree already shows it
                sig = (_model_sig(model), role, self.side.get(), self.bo.get())
            except Exception:
                sig = None
        if sig is not None and sig == self._shown:
            if self.on_change:
                self.on_change(self.side.get(), self.bo.get())
            return
        self.render()
        self._shown = sig

    def rows(self):
        if self.model is None:
            return []
        side, bo = self.side.get(), self.bo.get()
        out = list(self.extra(side, bo)) if self.extra else []
        try:
            key = (_model_sig(self.model), side, bo, self.role, id(getattr(M, "_DATA", None)))
        except Exception:
            return out + M.summary_rows(self.model, side, bo=bo, role=self.role)
        rows = _ROWS.get(key)
        if rows is None:                              # (another page's panel showed this very character a moment ago)
            rows = M.summary_rows(self.model, side, bo=bo, role=self.role)
            if len(_ROWS) >= 6:
                _ROWS.pop(next(iter(_ROWS)))
            _ROWS[key] = rows
        return out + list(rows)

    def render(self):
        self._shown = None
        t = self.tree
        t.delete(*t.get_children())
        rows = self.rows()
        heads = {}
        for sec in SECTION_ORDER + tuple(r[0] for r in rows):
            if sec in heads or not any(r[0] == sec for r in rows):
                continue
            n = sum(1 for r in rows if r[0] == sec)
            heads[sec] = t.insert('', 'end', text=T(f'mock.sec.{sec}', sec), values=(f'{n}',), open=True,
                                  tags=('section',))
        for r in rows:
            sec, label, text, st = r[:4]
            mark = {M.GOOD: '✔ ', M.WARN: '! ', M.BAD: '✖ '}.get(st, '  ')
            i = t.insert(heads[sec], 'end', text=mark + label, values=(text,), tags=(st,))
            for g, names in (r[4] if len(r) > 4 else ()):      # every active source, by item (folded)
                t.insert(i, 'end', text='   ' + g, values=(names,))
        if self.on_change:
            self.on_change(self.side.get(), self.bo.get())
        return rows


def _mlog(msg):
    try:
        import mxl_log
        mxl_log.log.info('%s', msg)
    except Exception:
        pass


def _wheel_scrolls_page(w, scrolled):
    """The wheel over a number field scrolls its page and leaves the number alone (Tk's spinbox stepped the
    value by one per notch while the page scrolled on: a value changed while scrolling past it)."""
    def wheel(e):
        try:
            if e.num in (4, 5):
                scrolled.canvas.yview_scroll(-1 if e.num == 4 else 1, 'units')
            elif e.delta:
                scrolled.canvas.yview_scroll(-1 if e.delta > 0 else 1, 'units')
        except (tk.TclError, AttributeError):
            pass
        return 'break'
    for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
        w.bind(seq, wheel)


class MockPage:
    """The Mock tab: Generator | Analyzer (a notebook of its own: fits 800 x 600)."""

    def __init__(self, app, host):
        self.app, self.host = app, host
        self.last = None
        self.defense_targets = None
        if getattr(app, 'data', None) is not None:
            M.set_data(app.data)                    # the skills tables of the selected game (aura damage)
        try:
            host.title(TAB)
        except Exception:
            pass
        nb = self.nb = ttk.Notebook(host)
        nb.pack(fill='both', expand=True, padx=2, pady=2)
        g, a = (ttk.Frame(nb, padding=2) for _ in range(2))
        nb.add(g, text=T('mock.gen', 'Generator'))
        nb.add(a, text=T('mock.ana', 'Analyzer'))
        self._analyzer(a)
        self._generator(g)
        # an embedded page's frame outlives the MockPage built into it (it is only emptied): a Map or Destroy event
        # of the frame must not reach a page that was replaced or switched off
        host.bind('<Map>', lambda e: self.analyze() if e.widget is host and _state.get('page') is self else None,
                  add='+')

    # ------------------------------------------------------------------ generator
    def _generator(self, f):
        f.columnconfigure(0, weight=1)
        f.rowconfigure(0, weight=1)
        pw = ttk.PanedWindow(f, orient='horizontal')
        pw.grid(row=0, column=0, sticky='nsew')
        left = ttk.Frame(pw)
        right = ttk.Frame(pw)
        pw.add(left, weight=1)
        pw.add(right, weight=1)
        left.columnconfigure(1, weight=1)
        left.rowconfigure(7, weight=1)
        self.labels = {M.PRESETS[k]['label']: k for k in M.PRESET_ORDER}
        self.personal = {}
        self.preset_path = None
        self.preset = tk.StringVar(value=M.PRESETS['mock_high']['label'])
        self.name = tk.StringVar(value='MockHigh')
        ttk.Label(left, text=T('mock.preset', 'Preset')).grid(row=0, column=0, sticky='w')
        cb = self.preset_combo = ttk.Combobox(left, textvariable=self.preset, values=list(self.labels), state='readonly', width=16)
        cb.grid(row=0, column=1, sticky='ew', pady=1)
        cb.bind('<<ComboboxSelected>>', lambda e: self._preset_changed())
        ttk.Label(left, text=T('mock.name', 'Name')).grid(row=1, column=0, sticky='w')
        ttk.Entry(left, textvariable=self.name, width=16).grid(row=1, column=1, sticky='ew', pady=1)
        self.gen_btn = ttk.Button(left, text=T('mock.generate', 'Generate'), command=self.generate)
        self.gen_btn.grid(row=0, column=2, rowspan=2, sticky='nsew', padx=(4, 0), ipadx=10, ipady=4)
        self.calc_btn = ttk.Button(left, text=T('mock.calc_all', 'Calc all'), command=self.calc)
        self.calc_btn.grid(row=2, column=2, sticky='ew', padx=(4, 0))
        # read-only: the game cannot save the clone (gaining xp at level 127 resets it to 99); the editor keeps
        # the flag when it saves
        bar = ttk.Frame(left)
        bar.grid(row=2, column=0, columnspan=2, sticky='ew')
        self.read_only = tk.BooleanVar(value=False)       # off unless asked for: a read-only file also stops the
        ttk.Checkbutton(bar, text=T('mock.readonly2', 'Lock save file (read-only)'),   # game and the server's
                        variable=self.read_only).pack(side='left')                      # tools from writing it
        _Tip(bar.winfo_children()[0], T('mock.h.readonly2', 'Marks the new .d2s file read-only: level 127 is kept, '
                                                            'but the game (and server tools such as .clone) can no '
                                                            'longer write this character. More > "Make saves '
                                                            'writable..." undoes it.'))
        ttk.Button(bar, text=T('mock.check', 'Check'), command=self.check).pack(side='right')
        ttk.Button(bar, text=T('mock.reset2', 'Reset'), command=self.reset_fields).pack(side='right', padx=(0, 2))
        self.note = ttk.Label(left, text='', wraplength=360, justify='left')
        self.note.grid(row=3, column=0, columnspan=3, sticky='w')
        self.status = ttk.Label(left, text='', wraplength=360, justify='left')
        self.status.grid(row=4, column=0, columnspan=3, sticky='w')
        from mxl_char import watch_name

        name_hint = ttk.Label(left, foreground=COLORS[M.BAD], wraplength=280)
        name_hint.grid(row=5, column=0, columnspan=3, sticky='w')
        watch_name(self.name, lambda text: name_hint.configure(text=text))
        # the two text lines wrap at the pane's width (800 x 600: about 280 px)
        left.bind('<Configure>', lambda e: [w.configure(wraplength=max(150, e.width - 8))
                                            for w in (self.note, self.status, name_hint)], add='+')
        presets = ttk.Frame(left)
        presets.grid(row=6, column=0, columnspan=3, sticky='w')
        ttk.Button(presets, text=T('mock.preset.save', 'Save as preset...'),
                   command=self.save_preset).pack(side='left')
        self.delete_btn = ttk.Button(presets, text=T('mock.preset.delete', 'Delete preset'),
                                     command=self.delete_preset)
        self.delete_btn.pack(side='left', padx=4)
        self.load_btn = ttk.Button(presets, text=T('mock.preset.load_char', 'Load current character'),
                                   command=self.load_character, state='disabled')
        self.load_btn.pack(side='left')
        presets.bind('<Map>', lambda e: self._refresh_load_btn())
        self._reload_presets()
        # the fields: one tab per group (tabs on the left side), each a scroll area
        st = ttk.Style(left)
        try:
            st.configure('Mock.TNotebook', tabposition='wn')
        except tk.TclError:
            pass
        gnb = self.groups = ttk.Notebook(left, style='Mock.TNotebook')
        gnb.grid(row=7, column=0, columnspan=3, sticky='nsew', pady=(2, 0))
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):   # Tk 9: the wheel over the tabs switched the
            gnb.bind(seq, lambda _e: 'break')                       # group (tester: DR -> Auras)
        self.ov, self.pre, self.err, self.src = {}, {}, {}, {}
        self.touched, self._filling = set(), False        # the fields the user changed (the rest stay solved)
        self.wanted = {}                  # field -> the typed value a full loadout brought down (tried again at every check)
        self.pinned = set()               # fields Load current character filled: sent to the plan even when equal to the preset
        self.calced = set()               # fields Calc filled in (not typed): Oak Sage follows a life typed later
        self.field_tab, self.dyn_choice = {}, {}
        bg = _bg(left)
        for gi, (group, fields) in enumerate(M.FIELDS):
            sc = mxl_scroll.Scrolled(gnb, bg=bg, horizontal=False)
            gnb.add(sc, text=T(f'mock.g{gi}', group))
            box = ttk.Frame(sc.inner, padding=2)
            box.pack(fill='both', expand=True)
            box.columnconfigure(2, weight=1)
            if group in M.CALC_GROUPS:                          # Calc: this group's solver fills its boxes
                cb = ttk.Button(box, text=T('mock.calc', 'Calc'), width=6,
                                command=lambda g=group: self.calc(g))
                cb.grid(row=len(fields), column=0, sticky='w', pady=(4, 0))
                _Tip(cb, T('mock.calc.tip', 'Solve this group the most efficient way and put the values in the boxes '
                                           '(they then count as your values)'))
            for i, (k, lab, kind, extra) in enumerate(fields):
                hint = T(f'mock.h.{k}', M.HINTS.get(k, ''))
                if kind == 'bool':
                    v = tk.BooleanVar()
                    w = ttk.Checkbutton(box, text=T(f'mock.f.{k}', lab), variable=v)
                    w.grid(row=i, column=0, columnspan=2, sticky='w', pady=1)
                else:
                    ttk.Label(box, text=T(f'mock.f.{k}', lab)).grid(row=i, column=0, sticky='w')
                    v = tk.StringVar()
                    if kind == 'choice':
                        if k == 'weapon_base':          # sorted by the shown name, letter keys jump
                            extra = (lambda f: lambda *a, **kw: sort_labels(f(*a, **kw)))(extra)
                        vals = extra(data=getattr(self.app, 'data', None)) if callable(extra) else extra
                        w = ttk.Combobox(box, textvariable=v, values=list(vals), state='readonly',
                                         width=22 if callable(extra) else 9)
                        if callable(extra):                 # e.g. the shield bases: per class, from the tables
                            self.dyn_choice[k] = (w, extra)
                        if k == 'weapon_base':
                            letter_jump(w)
                    else:
                        w = ttk.Spinbox(box, textvariable=v, from_=extra[0], to=extra[1], increment=1, width=9)
                        _wheel_scrolls_page(w, sc)
                    w.grid(row=i, column=1, sticky='w', pady=1, padx=(2, 2))
                _Tip(w, hint)
                e = ttk.Label(box, text='', foreground=COLORS[M.BAD], wraplength=170, justify='left')
                e.grid(row=i, column=2, sticky='w')
                self.ov[k], self.err[k] = v, e
                self.field_tab[k] = gi
                v.trace_add('write', lambda *_a, k=k: self._touch(k))
                if kind != 'bool':                  # Enter / leaving the field re-solves the untouched fields at once
                    w.bind('<Return>', lambda _e: self._live(0), add='+')
                    w.bind('<FocusOut>', lambda _e: self._live(0), add='+')
            if 'tk' in self.ov and self.field_tab.get('tk') == gi and not hasattr(self, 'mana_ranges'):
                # the TK's good mana ranges and funky values, live (they change with the TK)
                self.mana_ranges = ttk.Label(box, text='', wraplength=300, justify='left')
                self.mana_ranges.grid(row=len(fields) + 1, column=0, columnspan=3, sticky='w', pady=(4, 0))
                self.ov['tk'].trace_add('write', lambda *_a: self._show_mana_ranges())
        self.summary = SummaryPanel(right, title=T('mock.sum.plan', 'Summary of the plan'))
        self.summary.frame.pack(fill='both', expand=True)
        self._preset_changed()
        snap = _state.pop('snap', None)                   # a page rebuilt with another character's window:
        if snap:                                          # the user's inputs carry over
            self.restore(snap)
        self.host.bind('<Destroy>', lambda e: e.widget is self.host and _state.get('page') is self
                       and _state.__setitem__('snap', self.snapshot()), add='+')

    def key(self):
        label = self.preset.get()
        if label in self.personal:
            return self.personal[label]['base']
        return self.labels.get(label, 'mock_high')

    def _reload_presets(self):
        import mxl_profile

        profile = mxl_profile.active()
        self.preset_path = Path(profile['root']) / 'mock-presets.json' if profile else None
        try:
            entries = json.loads(self.preset_path.read_text(encoding='utf-8')) if self.preset_path else {}
        except (OSError, ValueError, RecursionError):
            entries = {}
        self.personal = {}
        if isinstance(entries, dict):
            for label, entry in entries.items():
                if not label.strip() or label in self.labels or not isinstance(entry, dict):
                    continue
                base, fields, touched = (entry.get(k) for k in ('base', 'ov', 'touched'))
                if (isinstance(base, str) and base in M.PRESETS
                        and isinstance(entry.get('name'), str) and type(entry.get('read_only')) is bool
                        and isinstance(fields, dict) and isinstance(touched, list)
                        and all(isinstance(k, str) and k in fields for k in touched)
                        and all((type(fields[k]) is bool if M.FIELD_KIND[k] == 'bool'
                                 else isinstance(fields[k], str)) for k in fields.keys() & M.FIELD_KIND.keys())):
                    self.personal[label] = entry
        self.preset_combo.configure(values=[*self.labels, *self.personal])

    def _write_presets(self, entries):
        temporary = None
        try:
            self.preset_path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.preset_path.parent,
                                    delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(entries, stream, indent=2)
            temporary.replace(self.preset_path)
        except OSError as error:
            self._show_errors({'': str(error)})
            return False
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self._reload_presets()
        return True

    def save_preset(self, from_character=False):
        if self.preset_path is None:
            return
        snap = self.snapshot()
        if snap is None:
            return
        title = (T('mock.preset.save_char', 'Save character as preset...') if from_character
                 else T('mock.preset.save', 'Save as preset...'))
        if from_character:
            from mxl_char import CharError

            try:
                _, ch = self._character(live=True)
                if ch is None:
                    return
                fields = M.character_preset_fields(ch)
            except (OSError, ValueError, CharError) as error:
                messagebox.showerror(title, str(error), parent=self.host)
                return
            snap['ov'].update({k: str(v) if type(v) is not bool else v for k, v in fields.items()})
            snap['touched'].update(fields)
        label = (simpledialog.askstring(title, T('mock.preset.name', 'Preset name:'),
                                        parent=self.host) or '').strip()
        if not label:
            return
        self._reload_presets()
        if label in self.labels:
            messagebox.showerror(title, T('mock.preset.builtin', 'That name belongs to a built-in preset.'),
                                 parent=self.host)
            return
        if label in self.personal and not messagebox.askyesno(
                title, T('mock.preset.replace', 'Replace the saved preset “{name}”?', name=label), parent=self.host):
            return
        entry = dict(base=snap['base'], name=snap['name'], read_only=snap['read_only'],
                     ov=snap['ov'], touched=sorted(snap['touched']))
        if self._write_presets({**self.personal, label: entry}):
            self.preset.set(label)
            self._preset_changed()
            if from_character:
                self.nb.select(0)

    def _refresh_load_btn(self):
        try:
            path = self.app.character_file()
        except Exception:
            path = None
        try:
            self.load_btn.configure(state='normal' if path and os.path.isfile(path) else 'disabled')
        except tk.TclError:
            pass

    def load_character(self):
        """Fill the generator fields from the open character (the fields 'Save character as preset' stores)."""
        from mxl_char import CharError

        title = T('mock.preset.load_char', 'Load current character')
        try:
            _, ch = self._character(live=True)
            if ch is None:
                self._refresh_load_btn()
                return
            fields = M.character_preset_fields(ch)
        except (OSError, ValueError, CharError) as error:
            messagebox.showerror(title, str(error), parent=self.host)
            return
        if 'cls' in fields:
            self.ov['cls'].set(fields['cls'])
            self._touch('cls')
        keys = [k for k in fields if k in self.ov]
        self._fill({k: (fields[k] if type(fields[k]) is bool else str(fields[k])) for k in keys}, keys, why='character')
        self.touched.update(keys)
        self.pinned = set(keys)          # (tester: a loaded Barbs 0 equal to the preset was dropped and re-solved)
        self.wanted.clear()
        self.calced.clear()
        self.check()

    def delete_preset(self):
        label = self.preset.get()
        self._reload_presets()
        if label not in self.personal:
            return
        title = T('mock.preset.delete', 'Delete preset')
        if messagebox.askyesno(title, T('mock.preset.confirm_delete', 'Delete “{name}”?', name=label),
                               parent=self.host):
            entries = dict(self.personal)
            del entries[label]
            if self._write_presets(entries):
                self.preset.set(M.PRESETS['mock_high']['label'])
                self._preset_changed()

    def snapshot(self):
        """The user's inputs, so a rebuilt page (the Hero Editor window of another character) keeps them."""
        try:
            return dict(preset=self.preset.get(), base=self.key(), name=self.name.get(), read_only=self.read_only.get(),
                        ov={k: v.get() for k, v in self.ov.items()}, touched=set(self.touched),
                        last=getattr(self, 'last', None))
        except (tk.TclError, AttributeError):
            return None

    def restore(self, snap):
        if not snap:
            return
        try:
            label = snap['preset']
            if label not in self.labels and label not in self.personal:
                label = M.PRESETS[snap.get('base', 'mock_high')]['label']
            self.preset.set(label)
            self._preset_changed()
            self._apply_snapshot(snap)
            self.check()
            self.last = snap['last']
        except (tk.TclError, KeyError, AttributeError):
            pass

    def _apply_snapshot(self, snap):
        self._fill(snap['ov'], self.ov.keys() & snap['ov'].keys(), why='reset')
        self.touched = self.ov.keys() & set(snap['touched'])
        self.wanted, self.calced = {}, set()
        self.name.set(snap['name'])
        self.read_only.set(snap['read_only'])

    def _preset_changed(self):
        p = M.PRESETS[self.key()]
        self.delete_btn.configure(state='normal' if self.preset.get() in self.personal else 'disabled')
        self.note.configure(text=p.get('note', ''))
        cur = self.name.get()
        if not cur or cur == getattr(self, '_auto_name', None) or cur == 'MockHigh':
            self._auto_name = ''.join(c for c in p['label'] if c.isalpha())[:15]     # the preset's name
            self.name.set(self._auto_name)
        self.reset_fields()

    def _touch(self, k):
        if not self._filling:
            self.touched.add(k)
            self.wanted.pop(k, None)
            self.calced.discard(k)
            self._live(700)                                 # a short debounce, then the solved fields follow
        if k == 'cls' and self.dyn_choice:                  # the shields that class may use
            c = self.ov['cls'].get()
            cls = M.CLASSES.index(c) if c in M.CLASSES else 1
            for w, fn in self.dyn_choice.values():
                try:
                    w.configure(values=list(fn(cls, data=getattr(self.app, 'data', None))))
                except tk.TclError:
                    pass

    def _show_mana_ranges(self):
        label = getattr(self, 'mana_ranges', None)
        if label is None:
            return
        try:
            tk_level = int(float(self.ov['tk'].get()))
        except (ValueError, tk.TclError):
            return
        if 0 <= tk_level <= 99:
            label.configure(text=M.mana_ranges(tk_level))

    def calc(self, group=None):
        """Calc / Calc all: the solved values of a group (or every group) replace the boxes; they become the
        user's values (touched) and stay."""
        try:
            vals = (M.calc_group(self.key(), group, self.form(), self.pre) if group
                    else M.calc_all(self.key(), self.form(), self.pre))
        except M.PlanError as e:
            self._show_errors({getattr(e, 'key', None) or '': str(e)})
            return
        self.calced |= {k for k in vals if k in self.ov and (k not in self.touched or str(vals[k]) != str(self.form()[k]))}
        self._fill(vals, [k for k in vals if k in self.ov], why=f'calc {group or "all"}')
        self.touched.update(k for k in vals if k in self.ov)
        for k in vals:
            self.wanted.pop(k, None)
        self.check()

    def _live(self, ms):
        """Re-check (re-solving Meditation, Oak, regen ... that the user did not touch) after a pause."""
        job = getattr(self, '_live_job', None)
        if job:
            try:
                self.host.after_cancel(job)
            except Exception:
                pass
            self._live_job = None
        if self._filling:
            return
        self._live_job = self.host.after(ms, self._live_run) if ms else None
        if not ms:
            self._live_run()

    def _live_run(self):
        self._live_job = None
        try:
            if not self.host.winfo_exists():            # Mock Mode switched off while the re-check waited
                return
        except tk.TclError:
            return
        if self.touched and not self._filling and self._check_sig() != getattr(self, '_sig', None):
            try:                                        # (a focus change / Enter without an edit re-checks nothing)
                self.check(switch=False)
            except tk.TclError:                         # an old page's widgets are gone (Mock Mode switched off)
                pass

    def _fill(self, values, keys, why='solved'):
        self._filling = True
        changed = []
        try:
            for key in keys:
                v = self.ov[key]
                new = values[key] if isinstance(v, tk.BooleanVar) else str(values[key])
                if str(v.get()) != str(new):
                    changed.append(f'{key}: {v.get()!r} -> {new!r}')
                v.set(new)
        finally:
            self._filling = False
        if changed and why != 'reset':                  # the support zip shows which box the solver rewrote
            _mlog(f'mock fields {why}: ' + '; '.join(changed[:12]))

    def reset_fields(self):
        """Every field back to the preset's values (then a Check)."""
        try:
            self.pre = _prefill(self.key())
        except M.PlanError as e:
            self._show_errors({'': str(e)})
            return
        self.touched.clear()
        self.pinned = set()
        self.wanted.clear()
        self.calced.clear()
        self._fill(self.pre, self.ov, why='reset')
        personal = self.personal.get(self.preset.get())
        if personal is not None:
            self._apply_snapshot(personal)
        self.check()

    def _check_sig(self):
        try:
            return (self.key(), tuple(sorted((k, str(v)) for k, v in self.form().items())))
        except tk.TclError:
            return None

    def form(self):
        """The fields the user changed (the others are solved by the plan and repainted after a Check)."""
        return {k: v.get() for k, v in self.ov.items() if k in self.touched}

    def _show_errors(self, errs, switch=True):
        for k, e in self.err.items():
            try:
                e.configure(text=errs.get(k, ''), foreground=COLORS[M.BAD])
            except tk.TclError:                        # the page is being taken down (Mock Mode off)
                return
        if errs:
            k = next(iter(errs))
            if switch and k in self.field_tab:              # the first problem's group comes to the front
                try:
                    self.groups.select(self.field_tab[k])
                except tk.TclError:
                    pass
            lab = next((f[1] for _, fs in M.FIELDS for f in fs if f[0] == k), '')
            self.status.configure(text=(f'{lab}: ' if lab else '') + errs[k], foreground=COLORS[M.BAD])

    def _fit(self):
        """Typed totals over what the stat lists hold drop to the highest value that fits (M.fit); a value brought
        down earlier is tried again first, so it comes back when lists are free. {field: message}."""
        form = self.form()
        typed = dict(form, **{k: v for k, v in self.wanted.items() if k in form})
        vals, notes = M.fit(self.key(), typed, self.pre_pinned())
        if 'life' in notes and 'oak' in self.calced & self.touched:     # Calc's Oak Sage, not a typed one: solve it again
            self.touched.discard('oak')
            self.calced.discard('oak')
            typed.pop('oak')
            vals, notes = M.fit(self.key(), typed, self.pre_pinned())
        self.wanted = {k: typed[k] for k in notes}
        self._fill(vals, [k for k in vals if str(vals[k]) != str(form.get(k))], why='at most')
        return notes

    def check(self, switch=True):
        """The plan of the fields as they are: problems next to their fields, the summary on the right (not
        recomputed on every key stroke). switch: the first problem's group comes to the front (not while typing:
        the re-check after a pause stays on the page you are on)."""
        notes = self._fit()
        sig = self._check_sig()
        over, raw, P, errs = _validate(self.key(), self.form(), self.pre_pinned())
        self._sig = sig
        _mlog(f'mock check ({self.key()}): edited {sorted(self.form().items())}'
              + (f'; problems {dict(list(errs.items())[:4])}' if errs else ''))
        self._show_errors(errs, switch)
        for k, msg in notes.items():
            if k in self.err and not self.err[k].cget('text'):
                self.err[k].configure(text=msg, foreground=COLORS[M.WARN])
        self.defense_targets = M.defense_targets(P) if P is not None else None
        if errs:
            return None
        self.over = over
        if P['aura_switch']:
            _mlog(M.AURA_SWITCH_RULE)
        if over:                    # the solved fields follow the edits (Meditation / Oak after a mana change ...)
            try:
                self._fill(_prefill(self.key(), **over), [k for k in self.ov if k not in self.touched])
            except M.PlanError:
                pass
        for k in ('med', 'oak', 'regen'):                  # a value of yours that the solver would set otherwise
            if k in self.touched and k in self.ov and k in self.err:   # (tester: Mana 1572863 needs Meditation
                try:                                       # 576; the box kept a 590 he had taken over)
                    solved = _prefill(self.key(), **{x: y for x, y in (over or {}).items() if x != k}).get(k)
                except Exception:
                    solved = None
                if solved is not None and str(solved) != str(self.ov[k].get()) and not self.err[k].cget('text'):
                    self.err[k].configure(text=T('mock.solved', 'for these values: {v} (Reset: use it)', v=solved),
                                          foreground='')
        for k, n in M.sources_of(P).items():               # the source count next to each aura field
            if not self.err[k].cget('text'):
                self.err[k].configure(text=T('mock.src', '{n} source(s)', n=n), foreground='')
        self.status.configure(text=M.plan_line(P, raw), foreground='')
        side = 'A' if not P.get('side_b') else self.summary.side.get()
        self.summary.show(M.model_from_plan(P, raw), M.PRESET_ROLE[self.key()], side=side)
        return raw, P

    def overrides(self):
        return M.edited(self.form(), self.pre_pinned())

    def pre_pinned(self):
        """The preset values the form is compared with; a loaded field never counts as unchanged."""
        pinned = getattr(self, 'pinned', ())
        return dict(self.pre, **{k: PINNED for k in pinned if k in self.pre and str(self.ov[k].get()).strip()}) if pinned else self.pre

    def generate(self):
        """Write a new save under an unused name."""
        from mxl_char import confirm_save_name

        name = self.name.get()
        if not confirm_save_name(self.host, name):
            return None
        r = self.check()
        if r is None:
            return None
        key = self.key()
        try:
            raw, P = M.generate(key, name, allow_invalid_name=True, **self.over)
            folder = getattr(self.app, 'save_dir', None) or os.environ.get('MXL_SAVE_DIR')
            if not folder:
                raise M.PlanError(T('mock.err.folder', 'No save folder.'))
            path = M.write_new(raw, folder, name, read_only=self.read_only.get(), allow_invalid_name=True)
            raw = _grid_checked(path, raw, self.app.data)
        except (M.PlanError, OSError) as e:
            self._show_errors({'': str(e)})
            return None
        self.last = path
        self.defense_targets = M.defense_targets(P)
        self.status.configure(text=T('mock.written', 'Written: {file}', file=os.path.basename(path)) + '  '
                              + M.plan_line(P, raw), foreground=COLORS[M.GOOD if len(raw) < M.FILE_LIMIT else M.BAD])
        self.summary.show(M.model_from_plan(P, raw), M.PRESET_ROLE[key])
        snap = self.snapshot()                     # the inputs as they are, before the window is rebuilt
        try:
            self.app.select_character(os.path.splitext(os.path.basename(path))[0], self.app.view.get())
        except Exception as e:
            print('mock: new character not selected:', e)
        live = _state.get('page')
        if live is not None and live is not self:  # the new character's Hero Editor window rebuilt the page
            now = live.snapshot() or {}
            if snap and (now.get('ov'), now.get('touched')) != (snap['ov'], snap['touched']):   # (tester: the typed Mana came back as the preset's 1540681
                _mlog('mock page rebuilt: inputs restored')   # when the new page was built first)
                live.restore(snap)
            live.last, live.defense_targets = path, self.defense_targets
            try:
                live.summary.show(M.model_from_plan(P, raw), M.PRESET_ROLE[key])
                live.status.configure(text=T('mock.written', 'Written: {file}', file=os.path.basename(path)) + '  '
                                      + M.plan_line(P, raw), foreground=COLORS[M.GOOD if len(raw) < M.FILE_LIMIT else M.BAD])
            except tk.TclError:
                pass
            live.analyze()
            return path
        self.analyze()
        return path

    # ------------------------------------------------------------------ analyzer
    def _analyzer(self, f):
        f.columnconfigure(0, weight=1)
        f.rowconfigure(1, weight=1)
        top = ttk.Frame(f)
        top.grid(row=0, column=0, sticky='ew')
        ttk.Button(top, text=T('mock.analyze', 'Analyze'), command=self.analyze).pack(side='left')
        self.role = tk.StringVar(value='mock')
        ttk.Label(top, text=T('mock.role', 'Compare with')).pack(side='left', padx=(6, 2))
        rb = ttk.Combobox(top, textvariable=self.role, values=list(M.CLONE_PROFILE), state='readonly', width=6)
        rb.pack(side='left')
        rb.bind('<<ComboboxSelected>>', lambda e: self.analyze(keep_side=True))
        self.save_character_btn = ttk.Button(
            top, text=T('mock.preset.save_char', 'Save character as preset...'),
            command=lambda: self.save_preset(from_character=True), state='disabled')
        self.save_character_btn.pack(side='right', padx=4)
        self.who = ttk.Label(top, text='')
        self.who.pack(side='left', padx=4)
        self.target_note = ttk.Label(top, text='')
        self.target_note.pack(side='right', padx=4)
        self.ana = SummaryPanel(f, title=T('mock.sum.char', 'Loaded character'))
        self.ana.frame.grid(row=1, column=0, sticky='nsew')
        self.tree = self.ana.tree

    def _character(self, live=False):
        try:
            path = self.app.character_file()
        except Exception:
            path = None
        if not path or not os.path.isfile(path):
            return None, None
        import mxl_char
        if live:
            import mxl_tabs

            ch = getattr(mxl_tabs.built_owner('Character'), 'ch', None)
            if ch is not None and os.path.abspath(ch.path) == os.path.abspath(path):
                return path, ch
        return path, mxl_char.Character(path, self.app.data)

    def analyze(self, keep_side=False):
        self.save_character_btn.configure(state='disabled')
        try:
            path, ch = self._character()
        except Exception as e:
            self.who.configure(text=f'{type(e).__name__}: {e}')
            return None
        if ch is None:
            self.who.configure(text=T('mock.nochar', 'no character loaded'))
            return None
        self.save_character_btn.configure(state='normal')
        m = M.model_from_character(ch)
        side = self.ana.side.get() if keep_side else M.sides(m)[0]
        self.who.configure(text=f'{ch.name} ({os.path.basename(path)})')
        self.target_note.configure(
            text=T('mock.target.generator', 'Targets from Generator') if self.defense_targets is not None else '')

        def checks(sd, bo):
            a = M.analyze(m, sd, bo=bo, targets=self.defense_targets)
            self.report = a
            return [('Defense targets' if key.startswith('target_') else 'Checks', lab, txt, st)
                    for key, lab, txt, st in a['checks']]

        self.ana.show(m, self.role.get(), extra=checks, side=side)
        return self.report
