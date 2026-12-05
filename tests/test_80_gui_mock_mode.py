"""Mock Mode in the window (vanilla profile): the character Menu’s "Mock Mode" command turns
the Mock tab on / off and is kept in the settings; the analyzer lists colour-coded checks and the summary of the
loaded mock per weapon switch; the generator's fields are prefilled, an edited field reaches the plan, a bad value
is reported next to its field, the summary panel follows the switch selector, and Generate writes a new save
that the analyzer scores without a bad check. Invalid names require confirmation. Copies of the mock samples only; skipped without the vanilla install / samples
(see test 75). The Median XL side (no toggle) is test 81."""
import glob
import os
import shutil

import capytest as T

MODE = 'gui'
G = T.G
GAME = os.environ.get('MXL_TEST_VANILLA_GAME') or os.path.expanduser(
    '~/Games/diablo-ii-lord-of-destruction/drive_c/Program Files (x86)/Diablo II')


def _saves():
    cands = [os.path.join(T.REPO, '.cache', 'samples', 'mock')]
    if os.sep + '.claude' + os.sep + 'worktrees' + os.sep in T.REPO:
        cands.append(os.path.join(T.REPO.split(os.sep + '.claude' + os.sep)[0], '.cache', 'samples', 'mock'))
    m = next((c for c in cands if glob.glob(os.path.join(c, '*.d2s'))), None)
    if not m or not os.path.isfile(os.path.join(GAME, 'd2data.mpq')):
        return None
    dst = T.guard(os.path.join(T.tmp(), 'mocksaves'), 'mock save copies')
    if not os.path.isdir(dst):
        os.makedirs(dst)
        for f in ('clone-90.d2s', 'clones/clone-41.d2s', 'clones/clone-35.d2s', 'clones/clone-55.d2s'):
            shutil.copy(os.path.join(m, f), dst)
    return dst


_S = _saves()
ENV = {'MXL_GAME': 'vanilla', 'MXL_GAME_DIR': GAME, **({'MXL_SAVE_DIR': _S} if _S else {})}
WAIT_TABS = True


def _tab_names():
    """The notebook tabs, plus 'Mock' while the Mock page exists (it is embedded in the Hero Editor window)."""
    import mxl_tabs
    import mxl_mock_gui
    nb = mxl_tabs._state['nb']
    names = [nb.tab(t, 'text') for t in nb.tabs()]
    if mxl_mock_gui._state.get('page') is not None and 'Mock' not in names:
        names.append('Mock')
    return names


def _rows(tree):
    """(section, label, value, tag) of every row of a summary tree."""
    out = []
    for h in tree.get_children():
        sec = tree.item(h)['text']
        for i in tree.get_children(h):
            r = tree.item(i)
            out.append((sec, r['text'].strip('✔!✖ '), str(r['values'][0]) if r['values'] else '',
                        r['tags'][0] if r['tags'] else ''))
    return out


def _shot(name, geo):
    shot = os.environ.get('CAPY_SHOT_DIR')
    if not shot:
        return
    G.root.geometry(geo)
    T.pump(30, 0.03)
    w, h = (int(x) for x in geo.split('+')[0].split('x'))
    x, y = G.root.winfo_rootx(), G.root.winfo_rooty()
    os.system(f'import -window root -crop {w}x{h}+{x}+{y} {os.path.join(shot, name)} 2>/dev/null')


@T.test
def toggle_tab_analyzer_generator():
    if _S is None:
        T.skip('no vanilla install / mock samples')
    import mxl_mock_gui as MG
    import mxl_mock as M
    import settings
    cw = T.chartab()
    T.check(cw.top.winfo_ismapped(), 'Character is the landing view')
    T.check(not G.app.char_combo.master.winfo_ismapped(), 'collector toolbar is hidden on Character')
    T.check('Mock' not in _tab_names(), 'no Mock tab while off')
    cw.he_menu.invoke('Mock Mode')
    T.pump(10, 0.02)
    T.check('Mock' in _tab_names(), 'Mock tab after the toggle')
    T.eq(settings.get('mock_mode'), True, 'setting kept')
    page = MG._state['page']
    T.eq([page.nb.tab(t, 'text') for t in page.nb.tabs()], ['Generator', 'Analyzer'], 'sub tabs')
    # ---- analyzer: checks + summary of the loaded character, per switch
    G.app.select_character('clone-90', G.app.view.get())
    T.pump(10, 0.02)
    page = MG._state['page']             # the Hero Editor window of the new character embeds a fresh Mock page
    a = page.analyze()
    T.check(a is not None, 'analysis of the loaded character')
    rows = _rows(page.ana.tree)
    T.check(any(r[0] == 'Checks' and 'Mana' in r[1] and '1438452' in r[2] for r in rows), 'mana row of clone-90')
    defenses = {label: value for section, label, value, _ in rows if section == 'Defense targets'}
    T.check({'Flat damage reduction', 'Cold pierce', 'Fire resist', 'Lightning absorb'} <= defenses.keys(),
            'analyzer shows defense totals and Generator targets')
    T.check(all(' target' in text for text in defenses.values()), 'target shown beside each defense total')
    page.ana.bo.set(False)                              # BO not cast: the saved mana
    page.ana.render()
    T.check(any(r[1] == 'Mana' and r[2].startswith('1438452') for r in _rows(page.ana.tree)), 'BO cast off')
    page.ana.bo.set(True)
    page.ana.render()
    T.check(any(r[3] == 'good' for r in rows), 'colour tags')
    T.check(any(r[0] == 'Auras' and r[1] == 'Holy Freeze' and 'source(s)' in r[2] for r in rows), 'aura sources')
    side0 = page.ana.side.get()
    other = 'A' if side0 == 'B' else 'B'
    page.ana.side.set(other)
    page.ana.render()
    rows2 = _rows(page.ana.tree)
    m0 = next(r[2] for r in rows if r[1] == 'Mana' and r[0] == 'Checks')
    m1 = next(r[2] for r in rows2 if r[1] == 'Mana' and r[0] == 'Checks')
    T.check(m0 != m1, f'switch selector: side {other} has its own mana ({m0[:12]} / {m1[:12]})')
    # ---- generator: every field prefilled, the summary of the plan on the right
    pre = M.prefill('mock_high')
    T.eq({k: page.ov[k].get() for k in ('thorns', 'ias', 'res_cold', 'hf_target')},
         {k: str(pre[k]) for k in ('thorns', 'ias', 'res_cold', 'hf_target')}, 'fields prefilled with the preset')
    T.eq(page.ov['dopplezon'].get(), True, 'check box prefilled')
    T.eq(page.err['hf_level'].cget('text'), '7 source(s)', 'source count next to the Holy Freeze field')
    srows = _rows(page.summary.tree)
    T.check({'Caps', 'Auras', 'Defenses', 'Speeds', 'Damage', 'Clone profile'} <= {r[0] for r in srows},
            'summary sections')
    T.check(any(r[0] == 'Clone profile' and r[3] == 'good' for r in srows), 'no clone category missing')
    T.check(any(r[0] == 'Damage' and r[1] == 'Thorns damage' and 'per source' in r[2] for r in srows),
            'the generator shows reflective damage per Thorns source')
    # an edited field reaches plan() and the summary
    page.ov['ias'].set('-100')
    T.check(page.check() is not None, 'Check with an edited field')
    T.eq(page.over, {'ias': -100}, 'only the edited field is passed on')
    T.check(any(r[1] == 'IAS' and r[2].startswith('-100') for r in _rows(page.summary.tree)), 'IAS -100 in the summary')
    # a bad value: the message sits next to its field, nothing is generated
    page.ov['position'].set('Host')                     # a solved field follows the edit (DTM 500 on a Host)
    T.check(page.check() is not None, 'Check with Host')
    T.eq((page.ov['dtm'].get(), page.ov['ias'].get()), ('500', '-100'), 'DTM re-solved, the edited IAS kept')
    page.ov['position'].set('LPJ')
    page.ov['level'].set('abc')
    T.check(page.check() is None, 'a level that is no number is refused')
    T.check('not a number' in page.err['level'].cget('text'), f"message next to the field: {page.err['level'].cget('text')}")
    # a value over the maximum drops to it; it comes back when the stat lists allow more
    page.ov['level'].set('140')
    T.check(page.check() is not None, 'level 140 accepted as the maximum')
    T.eq((page.ov['level'].get(), '99-127' in page.err['level'].cget('text')), ('127', True), 'level 127, with the reason')
    page.ov['ignore_fs'].set(True)
    page.ov['pierce'].set('60000')
    T.check(page.check() is not None, 'pierce over the lists')
    T.eq(page.ov['pierce'].get(), '45390', 'pierce drops to 178 lists x 255')
    T.check('at most 45390' in page.err['pierce'].cget('text'), page.err['pierce'].cget('text'))
    page.ov['dopplezon'].set(False)
    page.ov['weapon'].set(True)
    T.check(page.check() is not None, 'with a socketed weapon')
    T.eq(page.ov['pierce'].get(), '50490', 'the typed pierce is tried again: 198 lists')
    page.ov['weapon'].set(False)
    page.ov['pierce'].set('100')
    T.check(page.check() is not None, 'a lower pierce typed by hand')
    T.eq((page.ov['pierce'].get(), 'pierce' in page.wanted), ('100', False), 'stays as typed')
    # Oak Sage filled in by Calc follows a life typed later; a typed one limits the life
    page.ov['pierce'].set('0')
    page.ov['life'].set('5000000')
    page.check()
    page.calc('Auras')
    low = int(page.ov['oak'].get())
    page.ov['life'].set('8000000')
    T.check(page.check() is not None, 'a higher life after Calc')
    T.check(int(page.ov['oak'].get()) > low and page.ov['life'].get() == '8000000',
            f"Oak Sage {low} -> {page.ov['oak'].get()}, life {page.ov['life'].get()}")
    page.ov['oak'].set('1000')
    T.check(page.check() is not None, 'Oak Sage typed by hand')
    T.check(page.ov['oak'].get() == '1000' and int(page.ov['life'].get()) < 8000000
            and 'Oak Sage 1000' in page.err['life'].cget('text'), page.err['life'].cget('text'))
    page.reset_fields()
    T.eq(page.err['level'].cget('text'), '', 'reset clears the message')
    # the switch selector: a balance switch shows its stun only on side A
    page.preset.set(M.PRESETS['balance_switch']['label'])
    page._preset_changed()
    T.pump(5, 0.02)
    page.summary.side.set('A')
    page.summary.render()
    ra = _rows(page.summary.tree)
    page.summary.side.set('B')
    page.summary.render()
    rb = _rows(page.summary.tree)
    sa = next(r[2] for r in ra if r[1] == 'Stun')
    sb = next(r[2] for r in rb if r[1] == 'Stun')
    T.check('att' in sa and sb.startswith('none'), f'stun on side A only ({sa} / {sb})')
    T.check(next(r[2] for r in ra if r[1] == 'Mana') != next(r[2] for r in rb if r[1] == 'Mana'), 'side B mana')
    import mxl_tabs
    mxl_tabs.show(MG.TAB)                # a notebook tab, or embedded in the Hero Editor window
    page.nb.select(page.nb.tabs()[0])
    T.pump()
    calc = page.calc_btn
    x = calc.winfo_rootx() + calc.winfo_width() // 2
    y = calc.winfo_rooty() + calc.winfo_height() // 2
    T.eq(G.root.winfo_containing(x, y), calc, 'Calc all is reachable by mouse')
    _shot('v80-800x600.png', '800x600+0+0')
    _shot('v80-1280x800.png', '1280x800+0+0')
    G.root.geometry('1180x680+0+0')
    T.pump(10, 0.02)
    T.check(page.gen_btn.winfo_width() > 40, 'Generate button shown')
    # ---- Generate: no question, a NEW file, the analyzer has no bad check
    page.preset.set(M.PRESETS['funky']['label'])
    page._preset_changed()
    page.name.set('GuiMock')
    before = set(os.listdir(_S))
    G.boxes.clear()
    T.check(page.generate() is not None, 'generated')
    T.pump(10, 0.02)
    old_page, page = page, MG._state['page']     # the new character's Hero Editor window rebuilds the Mock page
    if page is not old_page:
        T.eq(page.name.get(), 'GuiMock', 'the rebuilt page keeps the inputs')
    new = set(os.listdir(_S)) - before
    T.eq(sorted(new), ['GuiMock.d2s'], 'new file')
    T.eq([x for x in G.boxes if x[0] in ('askyesno', 'showerror')], [], 'no dialog')
    T.check('GuiMock.d2s' in page.status.cget('text'), 'written: shown in the status line')
    a = page.analyze()
    T.eq([c for c in a['checks'] if c[3] == 'bad'], [], 'generated funky: no bad check')
    T.check(a['values']['band']['funky'], 'generated funky: on the funky zero')
    page.generate()                                     # same name again: a free name, nothing overwritten
    page = MG._state['page']
    T.eq(sorted(set(os.listdir(_S)) - before), ['GuiMock.d2s', 'GuiMocka.d2s'], 'second file, free name')
    from mxl_char import Character

    page = MG._state['page']
    page.name.set('9')
    files = set(os.listdir(_S))
    G.boxes.clear()
    G.answers['askyesno'] = False
    try:
        T.check(page.generate() is None, 'declining cancels generation')
        T.eq(set(os.listdir(_S)), files, 'declining creates no save')
        T.check(any(kind == 'askyesno' and 'Save anyway?' in msg for kind, _, msg in G.boxes),
                'invalid name asks for confirmation')
        G.answers['askyesno'] = True
        page = MG._state['page']
        path = page.generate()
        T.eq(os.path.basename(path), '9.d2s', 'confirmed name in filename')
        T.eq(Character(path, G.app.data).name, '9', 'confirmed name in save header')
    finally:
        G.answers.pop('askyesno', None)
    G.app.select_character('clone-41', G.app.view.get())
    T.pump(10, 0.02)
    # ---- off again
    T.chartab().he_menu.invoke('Mock Mode')
    T.pump(10, 0.02)
    T.check('Mock' not in _tab_names(), 'Mock tab gone')
    T.eq(settings.get('mock_mode'), False, 'setting kept off')


T.main(globals())
