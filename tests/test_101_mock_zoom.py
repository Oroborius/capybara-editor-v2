"""Mock Mode: dragging the window bigger scales the Hero Editor pages and the Mock tab by one factor; off -> 1x."""
import os
from pathlib import Path
import shutil

import capytest as T

MODE = 'gui'
GEOMETRY = '760x620+0+0'
REPO = Path(T.REPO)
GAME = Path(os.environ.get('MXL_TEST_VANILLA_GAME') or REPO / '.cache/ingame/game')
SOURCE = REPO / '.cache/samples/vanilla'
SAVES = Path(T.guard(os.path.join(T.tmp(), 'zoom101-saves')))
AVAILABLE = (GAME / 'd2data.mpq').is_file() and (SOURCE / 'complex.d2s').is_file()
SAVES.mkdir(exist_ok=True)
if AVAILABLE:
    shutil.copy2(SOURCE / 'complex.d2s', SAVES)
ENV = {'MXL_GAME': 'vanilla', 'MXL_GAME_DIR': str(GAME), 'MXL_SAVE_DIR': str(SAVES)}


def sample(root):
    """(a placed widget's width, a tuple-font size, TkDefaultFont size)"""
    from tkinter import font as tkfont
    placed = fonted = None
    stack = [root]
    while stack and (placed is None or fonted is None):
        w = stack.pop()
        stack.extend(w.winfo_children())
        if placed is None and w.winfo_manager() == 'place' and str(w.place_info().get('width', '')).isdigit() \
                and int(w.place_info()['width']) > 40:
            placed = w
        if fonted is None:
            try:
                f = w.cget('font')
            except Exception:
                f = None
            if f and str(f) not in tkfont.names(w):
                fonted = w
    return placed, fonted


def size_of(w):
    from tkinter import font as tkfont
    return abs(tkfont.Font(root=w, font=w.cget('font')).actual()['size'])


@T.test
def mock_zoom_scales_with_the_window():
    """The resize zoom is off by default now (the user: resizing made the text unreadable); MXL_DRAG_ZOOM=1 keeps
    the old behaviour, tested here."""
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    os.environ['MXL_DRAG_ZOOM'] = '1'
    import mxl_mock_gui
    from tkinter import font as tkfont
    T.chartab()
    T.pump(5)
    root = T.G.root
    placed, fonted = sample(root)
    T.check(placed is not None and fonted is not None, 'found a placed widget and a widget font')
    w0, f0 = int(placed.place_info()['width']), size_of(fonted)
    d0 = abs(tkfont.nametofont('TkDefaultFont').cget('size'))
    mxl_mock_gui.set_mode(True, select=False)
    T.pump(5)
    zoom = mxl_mock_gui._state['zoom']
    root.geometry('1200x700+0+0')
    T.pump(5)
    zoom.apply()
    T.pump(5)
    T.check(zoom.z > 1.2, f'zoomed to {zoom.z}')
    T.check(int(placed.place_info()['width']) > w0, f"placed width {w0} -> {placed.place_info()['width']}")
    T.check(size_of(fonted) > f0, f'font {f0} -> {size_of(fonted)}')
    T.check(abs(tkfont.nametofont('TkDefaultFont').cget('size')) > d0, 'TkDefaultFont scaled')
    root.update_idletasks()
    shot = os.environ.get('ZOOM_SHOT')
    if shot:
        os.system(f'import -window root {shot}')
        import mxl_tabs
        page = mxl_mock_gui._state['page']
        if page is not None and mxl_tabs._state.get('nb') is not None:
            mxl_tabs._state['nb'].select(page.host)
            T.pump(10)
            zoom.apply()
            T.pump(5)
            os.system(f'import -window root {shot[:-4]}-mock.png')
    mxl_mock_gui.set_mode(False)
    T.pump(5)
    zoom.apply()
    T.pump(3)
    T.eq(zoom.z, 1.0, 'Mock Mode off: back to 1x')
    T.eq(int(placed.place_info()['width']), w0, 'placed width restored')
    T.eq(size_of(fonted), f0, 'font restored')
    T.eq(abs(tkfont.nametofont('TkDefaultFont').cget('size')), d0, 'TkDefaultFont restored')


@T.test
def mock_mode_holds_item_edits_until_save():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_mock_gui
    cw = T.chartab()
    T.pump(5)
    mxl_mock_gui.set_mode(True, select=False)
    T.pump(5)
    path = cw.ch.path
    before = T.read(path)
    e = cw.ch.items[0]
    n = len(cw.ch.items)
    cw.ch.remove(e, False)
    T.check(cw.save('deleted', operation='item'), 'item action accepted')
    T.eq(T.read(path), before, 'Mock Mode: the file is not written by an item action')
    T.check(cw.dirty(), 'the pending item edit counts as unsaved')
    T.eq(len(cw.ch.items), n - 1, 'the edit stays in memory')
    cw.discard()
    T.pump(3)
    T.eq(len(cw.ch.items), n, 'RELOAD drops it')
    T.check(not cw.dirty(), 'nothing pending after RELOAD')
    cw.ch.remove(cw.ch.items[0], False)
    cw.save('deleted', operation='item')
    cw.save_progress()
    T.pump(3)
    T.check(T.read(path) != before, 'SAVE writes the held item edit')
    T.check(not cw.dirty(), 'nothing pending after SAVE')
    mxl_mock_gui.set_mode(False)
    T.pump(3)
    with open(path, 'wb') as f:
        f.write(before)
    cw.discard()
    T.pump(3)
    cw.ch.remove(cw.ch.items[0], False)
    cw.save('deleted', operation='item')
    T.check(T.read(path) != before, 'Mock Mode off: item actions save at once again')
    with open(path, 'wb') as f:
        f.write(before)



@T.test
def mana_ranges_follow_the_tk():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_mock_gui
    T.chartab()
    mxl_mock_gui.set_mode(True, select=False)
    T.pump(5)
    page = mxl_mock_gui._state['page']
    page.ov['tk'].set('31')
    T.pump(2)
    T.check('TK 31' in page.mana_ranges.cget('text') and '1,048,576-1,572,863' in page.mana_ranges.cget('text'),
            page.mana_ranges.cget('text'))
    page.ov['tk'].set('30')
    T.pump(2)
    text = page.mana_ranges.cget('text')
    T.check('TK 30' in text and '1,048,576.000' in text, f'TK 30 ranges and funky value: {text}')
    mxl_mock_gui.set_mode(False)
    T.pump(3)

@T.test
def personal_presets_round_trip():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import json
    from unittest.mock import patch
    import mxl_mock as M
    import mxl_mock_gui as MG
    import mxl_profile

    cw = T.chartab()
    MG.set_mode(True)
    page = MG._state['page']
    page.preset.set(M.PRESETS['balance_switch']['label'])
    page._preset_changed()
    page.ov['ias'].set('-100')
    page.name.set('PresetTest')
    page.read_only.set(True)
    T.check(page.check() is not None, 'valid edited plan')
    expected = page.over.copy()
    with patch.object(MG.simpledialog, 'askstring', return_value='My preset'):
        page.save_preset()
    path = page.preset_path
    T.eq(path.parent, Path(mxl_profile.active()['root']), 'active profile settings directory')
    entries = json.loads(path.read_text(encoding='utf-8'))
    path.write_text(json.dumps({**entries, 'Invalid preset': {'base': []}}), encoding='utf-8')

    MG.set_mode(False)
    MG.set_mode(True)
    page = MG._state['page']
    T.eq(tuple(page.preset_combo['values']), (*page.labels, 'My preset'), 'built-ins then valid saved presets')
    page.preset.set(M.PRESETS['mock_high']['label'])
    page._preset_changed()
    page.preset.set('My preset')
    page.preset_combo.event_generate('<<ComboboxSelected>>')
    T.eq(page.key(), 'balance_switch', 'personal preset keeps its built-in base')
    T.eq(page.over, expected, 'loaded preset produces the same generation overrides')
    T.eq((page.name.get(), page.read_only.get()), ('PresetTest', True), 'name and save setting restored')
    page.ov['ias'].set('-90')
    page.reset_fields()
    T.eq(page.ov['ias'].get(), '-100', 'reset restores personal preset')

    with patch.object(MG.messagebox, 'askyesno', return_value=True):
        page.delete_btn.invoke()
    T.eq(tuple(page.preset_combo['values']), tuple(page.labels), 'deleted preset disappears')
    T.eq(json.loads(path.read_text(encoding='utf-8')), {}, 'deletion persisted')

    page.analyze()
    with patch.object(MG.simpledialog, 'askstring', return_value='From character'):
        page.save_character_btn.invoke()
    T.eq(page.preset.get(), 'From character', 'character preset selected')
    T.eq(page.ov['cls'].get(), M.CLASSES[cw.ch.cls], 'character class copied')
    T.eq(page.ov['level'].get(), str(cw.ch.level), 'character level copied')
    _, ch = page._character(live=True)
    stats = M.totals(M.model_from_character(ch))['T']
    T.eq(page.ov['ias'].get(), str(stats.get(93, 0)), 'active character stat copied')
    with patch.object(MG.messagebox, 'askyesno', return_value=True):
        page.delete_btn.invoke()
    page.preset.set(M.PRESETS['mock_high']['label'])
    page._preset_changed()
    page._refresh_load_btn()
    T.eq(str(page.load_btn['state']), 'normal', 'Load current character is enabled with a character open')
    page.load_btn.invoke()
    T.eq((page.ov['cls'].get(), page.ov['level'].get(), page.ov['ias'].get()),
         (M.CLASSES[cw.ch.cls], str(cw.ch.level), str(stats.get(93, 0))), 'Load current character fills the fields')
    T.check({'cls', 'level', 'ias'} <= page.touched, 'loaded fields count as typed')
    with patch.object(page.app, 'character_file', return_value=None):
        page._refresh_load_btn()
        T.eq(str(page.load_btn['state']), 'disabled', 'greyed out with no character')
    MG.set_mode(False)
    MG._state.pop('snap', None)
@T.test
def weapon_base_sorted_with_letter_jump():
    import mxl_mock_gui as MG
    L = ['zzz Zebra Axe', 'abc apple Club', 'crs Crystal Sword', 'bcd Bone Wand', 'xyz Crown']
    T.eq(MG.sort_labels(L), ['abc apple Club', 'bcd Bone Wand', 'xyz Crown', 'crs Crystal Sword', 'zzz Zebra Axe'],
         'sorted by displayed name, case-insensitive')
    S = MG.sort_labels(L)
    T.eq(MG.next_match(S, 0, 'c'), 2, 'c jumps to the next C entry')
    T.eq(MG.next_match(S, 2, 'C'), 3, 'and the next one, any case')
    T.eq(MG.next_match(S, 3, 'c'), 2, 'wraps round to the first C entry')
    T.eq(MG.next_match(S, 4, 'a'), 0, 'wraps from the end')
    T.eq(MG.next_match(S, 0, 'a'), 0, 'a lone match stays put')
    T.eq(MG.next_match(S, 0, 'q'), None, 'no match')
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_mock as M
    T.chartab()
    MG.set_mode(True)
    page = MG._state['page']
    cb = page.dyn_choice['weapon_base'][0]
    page.nb.select(0)
    page.groups.select(page.field_tab['weapon_base'])
    page.host.update()
    vals = list(cb['values'])
    names = [v.split(None, 1)[-1].casefold() for v in vals]
    T.eq(names, sorted(names), 'the weapon combobox is sorted by name')
    cb.set(vals[0])
    cb.focus_force()
    cb.update()
    ch = names[1][0]
    nxt = MG.next_match(vals, 0, ch)
    cb.event_generate('<KeyPress>', keysym=ch)
    cb.update()
    T.eq(cb.get(), vals[nxt], 'a letter on the closed combobox changes the selection')
    cb.set(vals[0])
    cb.tk.call('ttk::combobox::Post', str(cb))      # runs the postcommand: the list now has the key binding
    cb.update()
    lb = str(cb.tk.call('ttk::combobox::PopdownWindow', str(cb))) + '.f.l'
    cb.tk.call(lb, 'selection', 'clear', 0, 'end')
    cb.tk.call(lb, 'selection', 'set', 0)
    cb.tk.call('focus', '-force', lb)
    cb.tk.call('event', 'generate', lb, '<KeyPress>', '-keysym', ch)
    cb.update()
    T.eq(tuple(int(i) for i in cb.tk.call(lb, 'curselection')), (nxt,), 'a letter in the open list moves the highlight')
    cb.tk.call('ttk::combobox::Unpost', str(cb))
    MG.set_mode(False)
    MG._state.pop('snap', None)


T.main(globals())
