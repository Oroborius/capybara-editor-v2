"""Hero Editor layout: Mock Mode from the Menu shows its tools page; opening the Menu repeatedly keeps texts."""
import os
from pathlib import Path
import shutil

import capytest as T

MODE = 'gui'
GEOMETRY = '760x620+0+0'
REPO = Path(T.REPO)
GAME = Path(os.environ.get('MXL_TEST_VANILLA_GAME') or REPO / '.cache/ingame/game')
SOURCE = REPO / '.cache/samples/vanilla'
SAVES = Path(T.guard(os.path.join(T.tmp(), 'he97-saves')))
AVAILABLE = (GAME / 'd2data.mpq').is_file() and (SOURCE / 'complex.d2s').is_file()
SAVES.mkdir(exist_ok=True)
if AVAILABLE:
    shutil.copy2(SOURCE / 'complex.d2s', SAVES)
ENV = {'MXL_GAME': 'vanilla', 'MXL_GAME_DIR': str(GAME), 'MXL_SAVE_DIR': str(SAVES)}


def texts(root):
    out = {}
    stack = [root]
    while stack:
        w = stack.pop()
        stack.extend(w.winfo_children())
        for key in ('text',):
            try:
                out[(str(w), key)] = str(w.cget(key))
            except Exception:
                pass
        if w.winfo_class() == 'Canvas':
            for item in w.find_all():
                try:
                    t = w.itemcget(item, 'text')
                except Exception:
                    continue
                out[(str(w), 'item', item)] = t
    return out


@T.test
def he_menu_open_close_keeps_every_text():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    cw = T.chartab()
    T.pump(5)
    menu = cw.he_menu
    before = texts(T.G.root)
    for _ in range(20):
        menu.tk.call(menu.cget('postcommand'))
        T.pump(2)
    after = texts(T.G.root)
    T.eq({k: v for k, v in before.items() if after.get(k) != v}, {}, 'texts changed or vanished')
    T.check(len(before) > 20, f'{len(before)} texts compared')


@T.test
def he_menu_mock_mode_shows_the_mock_tools():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_mock_gui
    import mxl_tabs
    cw = T.chartab()
    menu = cw.he_menu
    var = mxl_mock_gui._state['var']
    T.check(var is not None, 'Mock Mode switch exists in the vanilla profile')
    menu.tk.call(menu.cget('postcommand'))
    idx = {menu.entrycget(i, 'label'): i for i in range(menu.index('end') + 1)
           if menu.type(i) in ('command', 'cascade', 'checkbutton')}
    T.check('Mock Mode' in idx and 'Open Mock Tools' in idx, 'Mock entries in the HE Menu')
    T.eq(menu.entrycget(idx['Open Mock Tools'], 'state'), 'disabled', 'tools entry off while Mock Mode is off')
    menu.invoke(idx['Mock Mode'])
    T.pump(10)
    T.check(var.get() and mxl_mock_gui._state['page'] is not None, 'Mock page created')
    menu.tk.call(menu.cget('postcommand'))
    T.eq(menu.entrycget(idx['Open Mock Tools'], 'state'), 'normal', 'tools entry on')
    page = mxl_mock_gui._state['page']
    nb = mxl_tabs._state['nb']
    T.check(page.host.winfo_ismapped(), 'switching Mock Mode on opens the Mock page right away')
    menu.invoke(idx['Open Mock Tools'])                 # toggles it off ...
    T.pump(10)
    T.check(not page.host.winfo_ismapped(), 'the tools entry closes the open Mock page')
    menu.invoke(idx['Open Mock Tools'])                 # ... and on again
    T.pump(10)
    T.check(str(page.host).startswith(nb.select()), 'the Mock tools page is shown in the Hero Editor window')
    T.check(page.host.winfo_ismapped(), 'Mock page is visible')
    T.check(cw.he_back is not None if hasattr(cw, 'he_back') else True, 'ok')
    menu.invoke(idx['Mock Mode'])
    T.pump(10)
    T.check(mxl_mock_gui._state['page'] is None, 'Mock page removed again')


@T.test
def he_stash_opens_the_inventory_stash_view_and_bit_editor_hint():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_tabs
    cw = T.chartab()
    T.pump(5)
    embed = cw.he_embed
    bar = T.G.app.char_combo.master
    T.check(not bar.winfo_ismapped(), 'collector bar hidden in the character view')
    embed.toggle('Stash')                  # doc #6: one inventory screen - the Inventory page's stash view
    T.pump(10)
    T.eq((embed.current, cw.tab.get(), cw.inv_view.get()), (None, 'inventory', 'stash'), 'Stash: Inventory > (2) Stash')
    T.check(not bar.winfo_ismapped(), 'no collector bar: its entries are in the Hero Editor Menu')
    embed.toggle('Bit editor')
    T.pump(10)
    page = embed.page('Bit editor')
    texts = [w.cget('text') for w in page.winfo_children() if hasattr(w, 'cget') and 'text' in w.keys()]
    T.check(any('Right-click an item > Open in Bit editor' in t for t in texts) or page.built,
            f'Bit editor hint or the last item: {texts}')
    embed.leave()
    T.pump(5)



@T.test
def mock_generator_wheel_and_live_check_stay_on_the_group():
    """Tester (master86): changing DR jumped to the Auras group, a Mana value changed back. Tk 9: the wheel over
    the group tabs switched the group, and over a number field it stepped the number while the page scrolled. The
    wheel now leaves both alone, and the re-check while typing does not switch groups."""
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    from tkinter import ttk
    import mxl_mock_gui as MG
    T.chartab()
    MG.set_mode(True)
    T.pump(10)
    try:
        page = MG._state['page']

        def walk(w):
            for c in w.winfo_children():
                yield c
                yield from walk(c)

        def field(k):
            name = str(page.ov[k])
            return next(x for x in walk(page.groups) if isinstance(x, ttk.Spinbox) and str(x.cget('textvariable')) == name)

        def group():
            return page.groups.tab(page.groups.select(), 'text')
        page.groups.select(page.field_tab['dr'])
        T.pump(3)
        for d in (120, 120, 120):
            page.groups.event_generate('<MouseWheel>', delta=d, x=5, y=5)
            T.pump(2)
        T.eq(group(), 'Defenses', 'the wheel over the tabs keeps the group')
        w = field('mana')
        page.groups.select(page.field_tab['mana'])
        T.pump(3)
        before = page.ov['mana'].get()
        for d in (120, -120, -120):
            w.event_generate('<MouseWheel>', delta=d, x=3, y=3)
            T.pump(2)
        T.eq(page.ov['mana'].get(), before, 'the wheel over Mana leaves the number alone')
        page.groups.select(page.field_tab['dr'])
        T.pump(2)
        page.ov['hf_level'].set('-5')                    # a problem on another group (Auras)
        page.ov['dr'].set('20')
        page._live_run()
        T.pump(3)
        T.eq(group(), 'Defenses', 'the re-check while typing stays on the group')
        page.check()
        T.pump(3)
        T.check(group() != 'Defenses' or not page.err['hf_level'].cget('text'), 'an explicit Check shows the problem')
        page.reset_fields()                              # leave no bad input for the next page
    finally:
        MG.set_mode(False)


@T.test
def mock_generate_keeps_the_typed_values():
    """Tester (master86): Mana 1572863 typed, Generate - the box showed the preset's 1540681 again. The new
    character's window rebuilds the Mock page; the page keeps the typed values (restored after Generate)."""
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import os
    import mxl_char
    import mxl_mock_gui as MG
    T.chartab()
    MG.set_mode(True)
    T.pump(10)
    path = None
    try:
        page = MG._state['page']
        page.reset_fields()                              # (an earlier test's inputs carry over)
        T.pump(3)
        page.ov['mana'].set('1572863')
        page.name.set('ZzManaKeep')
        T.pump(3)
        o = mxl_char.confirm_save_name
        mxl_char.confirm_save_name = lambda *a, **k: True
        try:
            path = page.generate()
        finally:
            mxl_char.confirm_save_name = o
        T.pump(10)
        T.check(path is not None, 'generated')
        live = MG._state['page']
        T.eq(live.ov['mana'].get(), '1572863', 'the typed Mana stays after Generate')
        T.check('mana' in live.touched, 'and still counts as typed')
    finally:
        if path and os.path.exists(path):
            os.chmod(path, 0o644)
            os.remove(path)
        MG.set_mode(False)


@T.test
def mock_generator_plans_all_forty_ith_charm_swaps():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_mock as M
    import mxl_mock_gui as MG

    T.chartab()
    MG.set_mode(True)
    T.pump(10)
    try:
        page = MG._state['page']
        page.reset_fields()
        T.pump(3)
        page.ov['ith_inv'].set('40')
        page.ov['ith_charms'].set('12')
        page.ov['abs_lvl'].set(False)
        page.ov['replenish'].set(False)
        page.ov['thorns'].set('0')
        page.ov['barbs'].set('1')
        result = page.check()
        T.check(result is not None, page.status.cget('text'))
        if result is None:
            return
        raw, plan = result
        T.eq(plan['o']['ith_inv'], 40, 'the form keeps all forty Ith charms')
        T.check('mana after charm swaps' in page.status.cget('text'), 'the status labels the planned mana')
        T.check(any(row[1] == 'Regular charms in the stash' and 'by hand' in row[2]
                    for row in M.summary_rows(M.model_from_plan(plan, raw))), 'the summary explains the manual swap')
        page.ov['ith_charms'].set('61')
        page.check()                                     # brought down to what the stash holds (M.fit), with why
        T.check(int(page.ov['ith_charms'].get()) < 61, f"stash overflow brought down: {page.ov['ith_charms'].get()}")
        T.check('Stash is full' in page.err['ith_charms'].cget('text'), 'the form explains the stash overflow')
    finally:
        page.reset_fields()
        MG.set_mode(False)


@T.test
def loaded_fields_reach_the_plan_even_when_equal_to_the_preset():
    """Tester 2026-12-06: Load current character filled Barbs 0 (as Mock High's own 0); the form sent only the
    fields that differ from the preset, so Barbs was solved again (3767 levels: "need 122 lists, 100 free")."""
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_mock as M
    import mxl_mock_gui as MG

    T.chartab()
    MG.set_mode(True)
    T.pump(10)
    page = MG._state['page']
    real = M.character_preset_fields, page._character
    try:
        page.reset_fields()
        T.pump(3)
        T.eq(str(page.pre['barbs']), '0', 'Mock High plans no Barbs by itself')
        M.character_preset_fields = lambda ch: dict(thorns=3550, barbs=0, dr_total=11214, dr_pct=255)
        page._character = lambda live=False: ('loaded.d2s', object())
        page.load_character()
        T.pump(3)
        over = page.overrides()
        T.eq((over.get('barbs'), over.get('thorns')), (0, 3550), 'the loaded Barbs 0 is sent, not solved again')
        page.check()
        T.check('levels need' not in page.err['barbs'].cget('text'), page.err['barbs'].cget('text'))
        page.reset_fields()
        T.eq(page.overrides(), {}, 'Reset forgets the loaded fields')
    finally:
        M.character_preset_fields, page._character = real[0], real[1]
        del page._character
        page.reset_fields()
        MG.set_mode(False)


def _widgets(root):
    out, stack = [], [root]
    while stack:
        w = stack.pop()
        out.append(w)
        stack.extend(w.winfo_children())
    return out


@T.test
def mock_save_warns_once_about_a_file_over_8_kb():
    """User 2026-12-06: in Mock Mode a manual SAVE of a character over 8191 bytes warns once that the game may
    refuse it in a game; 'Don't remind me' switches the warning off."""
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import settings
    import mxl_mock as M
    import mxl_mock_gui as MG

    T.G.app.select_character('complex', T.G.app.view.get())     # (an earlier test removed its own character)
    T.G.app.open_view(keep_page=True)
    T.pump(20, 0.02)
    cw = T.chartab()
    T.check(cw is not None and os.path.isfile(cw.ch.path), f'a character file is open: {getattr(getattr(cw, "ch", None), "path", None)}')
    MG.set_mode(True)
    T.pump(10)
    limit, old = M.FILE_LIMIT, settings.get(MG.SIZE_WARNING_SETTING)
    seen = []

    def answer(button):
        def press():
            top = MG._state.get('size_dialog')
            if top is None or not top.winfo_exists():
                cw.top.after(50, press)
                return
            seen.append(' '.join(str(w.cget('text')) for w in _widgets(top) if w.winfo_class() == 'TLabel'))
            next(w for w in _widgets(top) if w.winfo_class() == 'TButton' and w.cget('text') == button).invoke()
        cw.top.after(50, press)

    def save():
        n = len(seen)
        cw.save_progress()
        T.pump(4)
        return len(seen) - n

    try:
        settings.put(MG.SIZE_WARNING_SETTING, None)
        MG._SIZE_WARNED.clear()
        T.eq(save(), 0, 'a file under the limit: no warning')
        M.FILE_LIMIT = 1000                          # the sample is larger than this
        answer('OK')
        T.eq(save(), 1, 'over the limit: warned on SAVE')
        T.check('may refuse' in seen[-1] and '999' in seen[-1], seen[-1])
        T.eq(save(), 0, 'once per character and session')
        MG._SIZE_WARNED.clear()
        answer("Don't remind me")
        T.eq(save(), 1, 'warned again in a new session')
        T.eq(settings.get(MG.SIZE_WARNING_SETTING), False, "Don't remind me switches it off")
        MG._SIZE_WARNED.clear()
        T.eq(save(), 0, 'switched off: no warning')
        menu = cw.he_menu                            # Menu > 'Mock: warn over 8 KB' turns it back on
        menu.tk.call(menu.cget('postcommand'))
        idx = {menu.entrycget(i, 'label'): i for i in range(menu.index('end') + 1) if menu.type(i) == 'checkbutton'}
        T.eq(cw.he_size_warning_var.get(), False, 'the menu shows the warning as off')
        answer('OK')
        menu.invoke(idx['Mock: warn over 8 KB'])
        T.check(settings.get(MG.SIZE_WARNING_SETTING) is not False, 'the menu switch turns the warning on')
        T.eq(save(), 1, 'switched on again: warned')
        MG.set_mode(False)
        T.pump(4)
        settings.put(MG.SIZE_WARNING_SETTING, None)
        T.eq(save(), 0, 'Mock Mode off: no warning')
    finally:
        M.FILE_LIMIT = limit
        settings.put(MG.SIZE_WARNING_SETTING, old)
        MG._SIZE_WARNED.clear()
        MG.set_mode(False)


@T.test
def mock_nv_states_show_by_name_on_the_charm():
    """Tester (master86): NV state Dopplezon + Just Hit ticked, "not on any charm". They were: the description
    said "State: 1 (parameter 63)". It names them now (NV state: 63 - DoppleZon ...)."""
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import os
    import mxl_mock as M
    import mxl_tabs
    import mxl_vanilla_he as V
    win = T.chartab()
    raw, _P = M.generate('mock_high', 'ZzNvNames', allow_invalid_name=True, dopplezon=True, just_hit=True)
    path = os.path.join(os.path.dirname(win.ch.path), 'ZzNvNames.d2s')
    with open(path, 'wb') as f:
        f.write(raw)
    try:
        win.app.select_character('ZzNvNames', win.app.view.get())
        T.pump(10)
        cw = mxl_tabs.built_owner('Character')
        e = next(x for x in cw.ch.items if any(s['id'] == 98 for s in (x.it.get('stats') or [])))
        T.eq(sorted(s['param'] for s in e.it['stats'] if s['id'] == 98), [63, 86], 'both states on one charm')
        cw.panel.show(V.description_item(V.decoded_item(cw, e)))
        T.pump(3)
        text = cw.preview.get('1.0', 'end')
        T.check('NV state: 63 - DoppleZon' in text and 'NV state: 86 - Just Hit' in text, f'named: {text[-400:]}')
    finally:
        os.remove(path)


@T.test
def mock_shows_the_solved_meditation_next_to_a_kept_value():
    """Tester (master86): Mana 1572863 needs Meditation 576; the box kept 590 (his value since a Calc / an edit:
    the solver leaves it). The page now shows what the solver would put there."""
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_mock_gui as MG
    T.chartab()
    MG.set_mode(True)
    T.pump(10)
    try:
        page = MG._state['page']
        page.reset_fields()
        T.pump(3)
        page.ov['med'].set('590')                    # his value
        page.ov['mana'].set('1572863')
        page.check()
        T.pump(3)
        T.eq(page.ov['med'].get(), '590', 'his value stays')
        T.check('576' in page.err['med'].cget('text'), f'the solved one is shown: {page.err["med"].cget("text")!r}')
        page.reset_fields()
    finally:
        MG.set_mode(False)


@T.test
def switch_mana_alone_makes_the_switch_and_resizing_keeps_the_text():
    """The user: a character made with a switch (side B) mana had no switch - the "Weapon switch" box stayed on none.
    A typed side-B mana now turns the switch on. And resizing the window no longer zooms the text (unreadable)."""
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_mock as M
    pre = M.prefill('mock_high')
    over, raw, P, errs = M.validate('mock_high', {'mana_b': '1400000'}, pre)
    T.eq(errs, {}, 'no problem')
    T.eq(over.get('switch'), 'balance', 'the switch is on')
    side_b = [u for u in P['units'] if getattr(u, 'side', None) == 'B']
    T.check(side_b, 'side B items made')
    T.eq(sorted({getattr(u, 'body', None) for u in side_b if getattr(u, 'parent', None) is None}), [12],
         'the switch is the shield (left hand, set II), not a weapon')
    over2, _r, P2, _e = M.validate('mock_high', {'mana_b': '1400000', 'switch': 'none'}, pre)
    T.check(not over2.get('switch'), 'an explicit "none" stays none')
    import mxl_mock_zoom as Z
    import mxl_mock_gui as MG
    T.chartab()
    MG.set_mode(True)
    T.pump(5)
    try:
        z = Z._ZOOM[0]
        T.check(z is not None, 'a zoom')
        z.base = (100, 100)                         # a window far bigger than its natural size
        T.eq(z.target(), 1.0, 'resizing does not zoom; only Text size does')
    finally:
        MG.set_mode(False)


@T.test
def one_box_per_aura_fills_level_and_mastery():
    """The user: one check box per holy aura - ticked, the bit-cheapest level + mastery for the damage per source are
    filled in. The presets keep their reference level (box off); typing a level / mastery is by hand."""
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_mock as M
    keys = {k for g, fs in M.FIELDS for k, *_r in fs}
    T.check({'hf_auto', 'hsk_auto', 'hfire_auto'} <= keys and not {'hf_solve', 'hf_cap'} & keys, 'one box per aura')
    pre = M.prefill('mock_high')
    T.eq((pre['hf_auto'], pre['hf_level']), (False, 3100), 'the preset: its own level')
    T.check(pre['hf_mast_pct'] > 0, 'its capping mastery shown')
    auto = M.prefill('mock_high', hf_auto=True)
    T.check(auto['hf_level'] != 3100 and auto['hf_mast_pct'] > 0, f'ticked: solved {auto["hf_level"]} / {auto["hf_mast_pct"]}')


@T.test
def absorb_on_every_list_with_a_switch_does_not_crash():
    """The owner's support zip: IndexError in _fill_absorb - the absorb used every list, so the switch's shield copies
    were added after them, but there was one value per original list. The copies mirror their original's value."""
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_mock as M
    P = M.plan('mock_high', 'Mock', switch='balance', mana_b=1400000, abs_cold=0, abs_fire=0, abs_light=0)
    copies = [s for u in P['units'] for s in u.slots if u.side == 'B']
    T.check(copies, 'the switch copies exist')
    name = next(iter(M.ELEMENTS))[0]
    n = len(P['lists'])
    P['o']['absorb'] = {name: dict(lvl=n, vals=[7] * n, time=[], total=7 * n)}
    M._fill_absorb(P)                                     # raised IndexError
    sid_l = next(e[4] for e in M.ELEMENTS if e[0] == name)
    T.check(any(sid == sid_l for s in copies for sid, _p, _v in s.lines), 'the copies carry the absorb too')


@T.test
def mock_aura_switch_fields_show_both_weapon_sets():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_mock_gui as MG
    T.chartab()
    MG.set_mode(True)
    T.pump(5)
    try:
        page = MG._state['page']
        page.reset_fields()
        page.ov['mana_b'].set('1211974')
        page.ov['hf_shield_sources'].set('2')
        page.ov['hf_level_b'].set('3101')
        T.check(page.check() is not None, page.status.cget('text'))
        for side in ('A', 'B'):
            page.summary.side_btn[side].invoke()
            rows = page.summary.rows()
            T.check(any(r[:3] == ('Weapon set auras', 'Holy Freeze',
                                  'I L3100 ×7 / II L3101 ×5') for r in rows),
                    'the comparison remains visible on either selected side')
    finally:
        page.reset_fields()
        MG.set_mode(False)

@T.test
def mock_switch_tunes_regen_for_each_saved_weapon_set():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_char
    import mxl_mock as M
    import mxl_mock_gui as MG

    T.chartab()
    MG.set_mode(True)
    T.pump(5)
    page = MG._state['page']
    try:
        page.preset.set(M.PRESETS['mock_high']['label'])
        page.reset_fields()
        page.ov['mana'].set('1572863')
        page.ov['mana_b'].set('1211974')
        result = page.check()
        T.check(result is not None, page.status.cget('text'))
        raw, _ = result
        path = SAVES / 'SwitchRegen.d2s'
        path.write_bytes(raw)
        page._character = lambda: (str(path), mxl_char.Character(str(path), page.app.data))
        page.analyze()
        for side, mana, cap, meditation in (('A', 1572863, 15900, 576), ('B', 1211974, 20664, 767)):
            for panel in (page.summary, page.ana):
                panel.side_btn[side].invoke()
                rows = panel.rows()
                T.check(any(label == 'Mana regen' and f'{cap}% of cap {cap}%' in text
                            and f'Meditation lvl {meditation}, 1 source(s)' in text
                            for _, label, text, *_ in rows), f'{side} shows its tuned regen')
                values = M.analyze(panel.model, side, bo=True)['values']
                T.eq(int(values['mana']), mana, f'{side} keeps its mana target')
                T.eq(values['meditation'], meditation, f'{side} encodes its own Meditation')
                T.eq(values['regen'], cap, f'{side} reaches its own regen cap')
        a, b = (M.analyze(page.ana.model, side, bo=True)['values'] for side in ('A', 'B'))
        T.eq(a['life'], b['life'], 'switch keeps the shared life target')
        oak_a, oak_b = (M.totals(page.ana.model, side)['aura_lv'][M.OAK] for side in ('A', 'B'))
        T.eq(oak_a, oak_b, 'Oak Sage follows life on both sets')
        overrides = dict(mana=1572863, mana_b=1211974, switch='balance')
        no_med_a = M.model_from_plan(M.plan('mock_high', med=0, **overrides))
        a, b = (M.analyze(no_med_a, side, bo=True)['values'] for side in ('A', 'B'))
        T.eq(a['meditation'], 0, 'an explicit zero on set I stays off')
        T.check(b['meditation'] > 0, 'set II has its own source when set I disables it')
        T.eq(b['regen'], b['regen_cap'], 'set II reaches its cap with separate Meditation and regen lines')
    finally:
        del page._character
        page.reset_fields()
        MG.set_mode(False)


@T.test
def mock_switch_resistances_show_in_preview_and_reopened_save():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_char
    import mxl_mock as M
    import mxl_mock_gui as MG

    T.chartab()
    MG.set_mode(True)
    T.pump(5)
    page = MG._state['page']
    try:
        page.preset.set(M.PRESETS['balance_switch']['label'])
        page.reset_fields()
        for name, target in zip(M.SWITCH_RES_KEYS, (-100, 95, 0, -37)):
            key = M.SWITCH_RES_KEYS[name]
            T.eq(page.groups.tab(page.field_tab[key], 'text'), 'NV / switch', 'the resistance field is in the switch group')
            page.ov[key].set(str(target))
        result = page.check()
        T.check(result is not None, page.status.cget('text'))
        raw, _ = result
        path = SAVES / 'SwitchResist.d2s'
        path.write_bytes(raw)
        page._character = lambda: (str(path), mxl_char.Character(str(path), page.app.data))
        page.analyze()
        for panel in (page.summary, page.ana):
            panel.side_btn['B'].invoke()
            rows = {label: value for section, label, value, *_ in panel.rows() if section == 'Defenses'}
            for element, target in zip(('Cold', 'Fire', 'Lightning', 'Poison'), (-100, 95, 0, -37)):
                T.eq(rows.get(element + ' resistance'), f'{target}% in Hell', f'set II shows {element}')
            panel.side_btn['A'].invoke()
            T.check(any(label == 'Cold resistance' and value == '75% in Hell'
                        for _, label, value, *_ in panel.rows()), 'set I keeps its cold resistance')
    finally:
        if '_character' in vars(page):
            del page._character
        page.reset_fields()
        MG.set_mode(False)


T.main(globals())
