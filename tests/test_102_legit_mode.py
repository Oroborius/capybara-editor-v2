"""Legit mode (vanilla profile): exclusive with Mock Mode, same rules as the dev kit's server validator
(the dev kit validator, vendored unchanged as src/d2bt), refuses hacked characters / items and lets them through with the mode off.

Fixtures: the vanilla install (MXL_TEST_VANILLA_GAME), the vanilla sample character and, read only, the dev kit's
legit_*.d2s files (skipped when the dev kit is not at its usual path)."""
import os
from pathlib import Path
import shutil

import capytest as T

MODE = 'gui'
GEOMETRY = '760x620+0+0'
REPO = Path(T.REPO)
GAME = Path(os.environ.get('MXL_TEST_VANILLA_GAME') or REPO / '.cache/ingame/game')
SOURCE = next((c for c in (REPO / '.cache/samples/vanilla',
                           Path(os.environ.get('MXL_TEST_SAVE_DIR', '/nonexistent')).parent / 'vanilla')
               if (c / 'complex.d2s').is_file()), REPO / '.cache/samples/vanilla')
DEVKIT = Path('/home/ps5/Downloads/D2-Development-Kit/tests')
SAVES = Path(T.guard(os.path.join(T.tmp(), 'legit102-saves')))
AVAILABLE = (GAME / 'd2data.mpq').is_file() and (SOURCE / 'complex.d2s').is_file()
SAVES.mkdir(exist_ok=True)
if AVAILABLE:
    shutil.copy2(SOURCE / 'complex.d2s', SAVES)
ENV = {'MXL_GAME': 'vanilla', 'MXL_GAME_DIR': str(GAME), 'MXL_SAVE_DIR': str(SAVES)}


def need():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')


@T.test
def toggles_are_exclusive():
    need()
    import mxl_legit
    import mxl_mock_gui as G
    import settings
    T.chartab()
    T.pump(5)
    T.check(G._state['lvar'] is not None, 'the Legit Mode checkbox exists next to Mock Mode')
    G.set_mode(False)
    G.set_legit(True)
    T.check(G._state['lvar'].get() and not G._state['var'].get(), 'legit on, mock off')
    T.check(mxl_legit.enabled() and settings.get('legit_mode') is True, 'legit setting saved')
    T.check(G._state['llabel'].winfo_manager() == 'pack', 'the "checked against the server rules" label shows')
    G.set_mode(True)
    T.check(G._state['var'].get() and not G._state['lvar'].get(), 'mock on turns legit off')
    T.check(not mxl_legit.enabled() and not settings.get('legit_mode'), 'legit setting cleared')
    G.set_legit(True)
    T.check(G._state['lvar'].get() and not G._state['var'].get(), 'legit on turns mock off')
    T.check(not settings.get('mock_mode'), 'mock setting cleared')
    G.set_legit(False)
    T.check(not mxl_legit.enabled(), 'legit off')


@T.test
def devkit_legit_saves_validate_clean():
    need()
    starter = DEVKIT / 'legit_starter.d2s'
    if not starter.is_file():
        T.skip('dev kit fixtures not found')
    import mxl_legit
    import mxl_mock_gui as G
    import mxl_char
    T.chartab()
    G.set_legit(True)
    for name in ('starter', 'level_up', 'level_down'):
        raw = (DEVKIT / f'legit_{name}.d2s').read_bytes()
        T.eq(mxl_legit.check_character(raw), [], f'{name}: dev kit bytes')
        path = SAVES / f'fx_{name}.d2s'
        path.write_bytes(raw)
        ch = mxl_char.Character(str(path), T.G.app.data)
        T.eq(mxl_legit.check_character(ch.build()), [], f'{name}: the editor\'s own bytes')
    bad = mxl_legit.check_character((DEVKIT / 'legit_mockhighd.d2s').read_bytes())
    T.check({'experience', 'stat-points', 'skill-points'} <= {f.rule for f in bad}, 'mock clone is not legit')
    G.set_legit(False)


@T.test
def hacked_character_refused_only_in_legit_mode():
    need()
    starter = DEVKIT / 'legit_starter.d2s'
    if not starter.is_file():
        T.skip('dev kit fixtures not found')
    import mxl_char
    import mxl_legit
    import mxl_mock_gui as G
    T.chartab()
    path = SAVES / 'hack.d2s'
    path.write_bytes(starter.read_bytes())
    before = path.read_bytes()
    ch = mxl_char.Character(str(path), T.G.app.data)
    ch.set_stat(0, 500)                                  # strength way over the stat point budget
    G.set_legit(True)
    try:
        ch.save(backup=False)
    except mxl_char.CharError as e:
        T.check(isinstance(e, mxl_legit.LegitError) and 'stat-points' in str(e), f'refused with the rule: {e}')
    else:
        T.check(False, 'the hacked character was written in Legit mode')
    T.check(path.read_bytes() == before, 'file unchanged after the refusal')
    G.set_legit(False)
    ch = mxl_char.Character(str(path), T.G.app.data)
    ch.set_stat(0, 500)
    ch.save(backup=False)
    T.check(path.read_bytes() != before, 'written with Legit mode off')


@T.test
def hacked_item_refused_only_in_legit_mode():
    need()
    import mxl_legit
    import mxl_mock_gui as G
    from mxl_creator import CreateError, Creator
    T.chartab()
    cr = Creator(T.G.app.data)
    spec = None
    for i, _name, u in cr.uniques():
        if T.G.app.data.base(u['code']).kind == 'armor' and T.G.app.data.base(u['code']).size == (2, 2):
            spec = cr.new_spec('unique', None, i)
            break
    T.check(spec is not None, 'a unique armor to build')
    cr.roll(spec, 'max')
    autos = cr.auto_choices(spec['code'], spec['ilvl'], 'unique')      # none: the server gives uniques no innate affix
    if autos:
        spec['auto'] = autos[0][0]
    G.set_legit(False)
    ok, _rec = cr.build(dict(spec))                        # the item as the game makes it
    G.set_legit(True)
    T.eq(mxl_legit.impossible(mxl_legit.check_item(ok)), [], 'a rolled unique passes the item rules')
    spec['unrestricted'] = True
    spec['sockets'] = 7                                    # no unique takes seven sockets
    G.set_legit(False)
    hacked, _rec = cr.build(dict(spec))
    T.check(hacked, 'built with Legit mode off')
    G.set_legit(True)
    try:
        cr.build(dict(spec))
    except CreateError as e:
        T.check('sockets' in str(e), f'refused with the rule: {e}')
    else:
        T.check(False, '7 sockets on a unique built in Legit mode')
    G.set_legit(False)



def _illegit_charm(cr):
    """A small charm (cm1) carrying a medium-charm life suffix, its life value far above any small charm's."""
    import mxl_legit
    from d2bt.legit import allowed
    v = mxl_legit._validator()
    types = v.save_tables.ancestors(v.bases['cm1'][1].get('type'))
    hp = [i for (t, i), (_t, r) in v.affixes.items()
          if t == 'magicsuffix' and r.get('name') and r.get('mod1code') == 'hp' and r.get('spawnable') == '1'
          and not allowed(types, r) and to_int(r.get('level')) <= 30]
    T.check(hp, 'a life suffix that small charms cannot take')
    spec = cr.new_spec('magic', 'cm1 ')
    spec['ilvl'] = 60
    spec['suffix'] = next(i for i, _l, a in cr.affix_choices('magicsuffix', 'cm1 ', 60)
                          if v.affixes[('magicsuffix', i)][1].get('mod1code') == 'hp')
    spec['prefix'] = None
    blob, rec = cr.build(spec)
    from mxl_creator import decode_blob, build_blob
    rec, kids = decode_blob(blob, T.G.app.data)
    rec['suffix'] = hp[0]
    for st in rec['stats']:
        if st['id'] == 7:                               # maximum life
            st['value'] = 400
    return build_blob(rec, kids, T.G.app.data, preserve_stat_order=True)


def to_int(x):
    from d2bt.tooltip.data import to_int as f
    return f(x)


@T.test
def convert_to_strict_legit_charm_and_sockets():
    need()
    import mxl_legit
    import mxl_legit_convert as C
    import mxl_mock_gui as G
    from mxl_creator import Creator, decode_blob, build_blob, FLAG_SOCKETED
    T.chartab()
    cr = Creator(T.G.app.data)
    G.set_legit(False)
    blob = _illegit_charm(cr)
    G.set_legit(True)
    bad = mxl_legit.impossible(mxl_legit.check_item(blob))
    T.check({f.rule for f in bad} >= {'affix-type'}, f'the charm is not legit: {[f.rule for f in bad]}')
    T.check(C.needs_conversion(blob), 'conversion is offered')
    res = C.convert(blob, T.G.app.data)
    T.check(res.blob is not None, f'converted: {C.report(res)} ;; {res.changes} ;; {[(f.rule, f.detail) for f in bad]}')
    T.eq(mxl_legit.impossible(mxl_legit.check_item(res.blob)), [], 'the converted charm is legit')
    kinds = lambda b: sorted({s['id'] for s in decode_blob(b, T.G.app.data)[0]['stats']})
    T.eq(kinds(res.blob), kinds(blob), 'same stat kinds kept')
    T.check(any('->' in c for c in res.changes), f'changes listed: {res.changes}')
    T.check(not C.needs_conversion(res.blob), 'nothing left to convert')
    # (b) too many sockets: a small charm cannot be socketed at all; use a body armor with 7
    G.set_legit(False)
    spec = None
    for code in ('plt ', 'ltp ', 'qui '):
        if code in T.G.app.data.bases:
            spec = cr.new_spec('normal', code)
            break
    spec['sockets'] = 3
    sblob, rec = cr.build(spec)
    rec, kids = decode_blob(sblob, T.G.app.data)
    rec['sockets'] = 7
    sblob = build_blob(rec, kids, T.G.app.data, preserve_stat_order=True)
    G.set_legit(True)
    T.check(any(f.rule == 'sockets' for f in mxl_legit.impossible(mxl_legit.check_item(sblob))),
            f'too many sockets: {[(f.rule, f.detail) for f in mxl_legit.check_item(sblob)]}')
    res = C.convert(sblob, T.G.app.data)
    T.check(res.blob is not None, f'sockets converted: {C.report(res)}')
    T.eq(mxl_legit.impossible(mxl_legit.check_item(res.blob)), [], 'legit after reducing sockets')
    rec, _k = decode_blob(res.blob, T.G.app.data)
    T.check(0 < rec.get('sockets', 0) <= 4, f"sockets reduced to the legal max: {rec.get('sockets')}")
    G.set_legit(False)


@T.test
def convert_menu_entry_only_for_illegit_items_in_legit_mode():
    need()
    import tkinter as tk
    import mxl_legit_convert as C
    import mxl_mock_gui as G
    from mxl_creator import Creator
    win = T.chartab()
    cr = Creator(T.G.app.data)
    G.set_legit(False)
    blob = _illegit_charm(cr)

    class E:
        pass
    e = E()
    e.blob = blob
    menu = tk.Menu(win.top, tearoff=False)
    T.check(not C.add_menu_entry(win, menu, e), 'hidden with Legit mode off')
    G.set_legit(True)
    T.check(C.add_menu_entry(win, menu, e), 'shown for an illegit item in Legit mode')
    T.eq(menu.entrycget(0, 'label'), C.LABEL, 'label')
    res = C.convert(blob, T.G.app.data)
    e.blob = res.blob
    menu2 = tk.Menu(win.top, tearoff=False)
    T.check(not C.add_menu_entry(win, menu2, e), 'hidden once the item passes')
    G.set_legit(False)


# impossible findings per private reference save (sorted order), as the dev kit's checker at the vendored commit
# reports them (None: unreadable = hacked). The saves are private (.cache/samples, never committed): skipped without.
REF_EXPECTED = {
    'legit-ref': [0, 74, 102, 146, 172, 93, 100, 96, 48, 48, 64, 28, 94, 109, 141, 141, 169, 34, 73, 43, 93, 35, 101,
                  0, 97, 94, 96, 91, 30, 125, 146, 26, 74, 75, 64, 108],      # dev kit f60e5b1: 3091 findings in all
    'lld-ref': [166, 167, 171, 171, 129, 172, 42],
}


@T.test
def legit_verdicts_match_the_dev_kit_on_the_references():
    import glob
    import mxl_legit
    root = Path(T.REPO) / '.cache' / 'samples'
    if not all((root / d).is_dir() for d in REF_EXPECTED) or not mxl_legit.prepare():
        T.skip('private reference saves or stock tables unavailable')
    for d, want in REF_EXPECTED.items():
        files = sorted(glob.glob(str(root / d / '**' / '*.d2s'), recursive=True))
        T.eq(len(files), len(want), f'{d}: file count')
        got = []
        for f in files:
            fs = mxl_legit.check_character(Path(f).read_bytes())
            got.append(None if any(x.rule in ('unreadable', 'stat') and x.item == 'character' for x in fs)
                       else len(mxl_legit.impossible(fs)))
        T.eq(got, want, f'{d}: impossible findings per save, as the dev kit')


@T.test
def mpq_reads_work_without_os_pread():
    """Windows has no os.pread (tester: Legit mode "module 'os' has no attribute 'pread'"): the stand-in reads the
    game's archives the same way (the vendored reader's own fallback)."""
    import os
    from d2bt.mpq import MPQArchive
    mpq = next((p for p in GAME.glob('*.mpq') if p.name.lower() == 'patch_d2.mpq'), None)
    if mpq is None:
        T.skip('no patch_d2.mpq')
    name = r'data\global\excel\magicprefix.txt'
    want = MPQArchive(str(mpq)).read(name)
    real = os.pread
    try:
        del os.pread
        T.eq(MPQArchive(str(mpq)).read(name), want, 'same bytes without os.pread (the seek + read fallback)')
    finally:
        os.pread = real


@T.test
def illegit_items_get_a_red_border_in_legit_mode():
    """In Legit Mode an item the server would reject has a red box around it on the Character tab; none without
    the mode (user: they see at once what is not legit)."""
    need()
    import mxl_mock_gui as G
    win = T.chartab()
    T.pump(5)

    def boxes():
        n = 0
        stack = [win.top]
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            if w.winfo_class() == 'Canvas':
                n += len(w.find_withtag('illegit'))
        return n
    G.set_legit(False)
    T.pump(5)
    T.eq(boxes(), 0, 'no borders with Legit Mode off')
    G.set_legit(True)
    T.pump(10)
    shot = os.environ.get('LEGIT_SHOT')
    if shot:
        win.top.update_idletasks()
        os.system(f'import -window root {shot}')
    T.check(boxes() > 0, f'{boxes()} red borders on the sample character (it holds editor-made items)')
    G.set_legit(False)
    T.pump(5)
    T.eq(boxes(), 0, 'borders gone with the mode off')


@T.test
def dev_kit_item_vectors_give_their_expected_verdicts():
    """The dev kit's item-generation test vectors (tests/data/itemgen_vectors.json, vendored with d2bt): each item
    gets exactly the expected findings from the vendored validator, as in the dev kit's own itemgen_test."""
    import collections
    import json
    import mxl_legit
    from d2bt.lint.savescan import ParsedItem
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    v = mxl_legit._validator()

    def parsed_item(fields):
        fields = dict(fields)
        fields['children'] = [parsed_item(child) for child in fields.get('children', [])]
        fields['set_stats'] = {int(k): val for k, val in fields.get('set_stats', {}).items()}
        return ParsedItem(**fields)
    vectors = json.loads((Path(T.REPO) / 'tests' / 'data' / 'itemgen_vectors.json').read_text())
    bad = []
    required = getattr(v, 'check_required', None)
    v.check_required = False                     # the vectors carry partial stat lists (as in the dev kit's test)
    for vector in vectors:
        got = collections.Counter(f.rule for f in v.validate_item(parsed_item(vector['item'])))
        if got != collections.Counter(vector['rules']):
            bad.append(f"{vector['name']}: {sorted(got.elements())} != {sorted(vector['rules'])}")
    if required is not None:
        v.check_required = required
    T.check(len(vectors) >= 40, f'{len(vectors)} vectors')
    T.eq(bad, [], 'vectors with other findings than expected')
@T.test
def legit_creator_hides_bases_that_cannot_drop():
    """Legit Mode lists no base the server's tables can never spawn; with the mode off the same bases are offered."""
    need()
    import mxl_legit
    import mxl_mock_gui as G
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    v = mxl_legit._validator()
    try:
        G.set_legit(False)
        free = {b.code for b in cr.bases()}
        G.set_legit(True)
        limited = {b.code for b in cr.bases()}
    finally:
        G.set_legit(False)
    gone = {c for c in free if c.strip() in v.bases and v.base_unobtainable(c.strip())}
    T.check(gone, 'the stock tables have bases that can never drop')
    T.eq(free - limited, gone, 'Legit Mode hides exactly the unobtainable bases')
    T.check(limited and limited <= free, 'everything else stays offered')


@T.test
def convert_raises_sockets_to_the_socket_affix_minimum():
    """A Mechanist-type socket affix guarantees sockets at creation: fewer is refused and Convert raises them."""
    need()
    import mxl_legit
    import mxl_legit_convert as C
    import mxl_mock_gui as G
    from mxl_creator import decode_blob, build_blob, FLAG_SOCKETED
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    v = mxl_legit._validator()
    G.set_legit(False)
    try:
        found = None
        for code in ('plt ', 'ltp ', 'qui ', 'gth '):
            if code not in win.data.bases:
                continue
            for kind, key in (('magicprefix', 'prefix'), ('magicsuffix', 'suffix')):
                for idx, _l, _a in cr.affix_choices(kind, code, 99):
                    if v.affixes[(kind, idx)][1].get('mod1code') == 'sock':
                        found = code, key, idx
                        break
                if found:
                    break
            if found:
                break
        if not found:
            T.skip('no socket affix offered on the test bases')
        code, key, idx = found
        spec = cr.new_spec('magic', code)
        spec['ilvl'] = 99
        spec[key] = idx
        for m in cr.mods(spec):
            if m.variable:
                spec['rolls'][m.source] = m.max
        blob, _r = cr.build(spec)
        rec, kids = decode_blob(blob, win.data)
        rec['sockets'] = 0
        rec['flags'] &= ~FLAG_SOCKETED
        rec.pop('socketed_count', None)
        low = build_blob(rec, [], win.data, preserve_stat_order=True)
        G.set_legit(True)
        bad = [f.detail for f in mxl_legit.impossible(mxl_legit.check_item(low)) if f.rule == 'sockets']
        T.check(bad and 'guarantees at least' in bad[0], f'too few sockets flagged: {bad}')
        res = C.convert(low, win.data)
        T.check(res.blob is not None and any(c.startswith('sockets 0 -> ') for c in res.changes), f'Convert: {res.changes}')
        T.eq([f for f in mxl_legit.impossible(mxl_legit.check_item(res.blob)) if f.rule == 'sockets'], [],
             'the sockets are legit after Convert')
        T.check(decode_blob(res.blob, win.data)[0].get('sockets', 0) >= 1, 'at least one socket')
    finally:
        G.set_legit(False)


@T.test
def creator_offers_only_what_the_server_accepts():
    """Every magic affix the item creator offers (one base per item type, a low and a high item level), built at its
    max roll, passes the server's checker; the rare offers are the same rows with the rare flag (user: the creator
    offered a 50% resist rare ring the game cannot drop)."""
    import collections
    import time
    import mxl_legit
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    v = mxl_legit._validator()
    reps = {}
    for code, (kind, row) in v.bases.items():
        if row.get('spawnable') == '1' and row.get('type') not in reps and (code.ljust(4)) in win.data.bases:
            if cr.can_have_quality(code.ljust(4), 'magic'):
                reps[row.get('type')] = code.ljust(4)
    bad, built, t0 = collections.Counter(), 0, time.time()
    examples = []
    for code in reps.values():
        for ilvl in (30, 99):
            ilvl = max(ilvl, cr.min_ilvl(cr.new_spec('magic', code)))
            for kind, key in (('magicprefix', 'prefix'), ('magicsuffix', 'suffix')):
                for idx, label, _a in cr.affix_choices(kind, code, ilvl):
                    spec = cr.new_spec('magic', code)
                    spec['ilvl'] = ilvl
                    spec[key] = idx
                    autos = cr.auto_choices(code, ilvl, 'magic')
                    spec['auto'] = autos[-1][0] if autos else None
                    for m in cr.mods(spec):
                        if m.variable:
                            spec['rolls'][m.source] = m.max
                    try:
                        blob, _rec = cr.build(spec)
                    except Exception as e:
                        bad[('build', type(e).__name__)] += 1
                        if len(examples) < 3:
                            examples.append(f'{code} ilvl {ilvl} {label}: {e}')
                        continue
                    built += 1
                    for f in mxl_legit.impossible(mxl_legit.check_item(blob)):
                        bad[(f.rule, f.detail.split(' ')[0])] += 1
                        if len(examples) < 12:
                            examples.append(f'{code.strip()} ilvl {ilvl} {label}: {f.rule} {f.detail}')
    T.check(built > 1000, f'{built} items built over {len(reps)} item types in {time.time() - t0:.0f} s')
    T.eq(dict(bad), {}, 'creator offers the server rejects; e.g. ' + ' | '.join(examples))



def _pad_rare(cr, spec):
    """The server wants at least three affixes on a rare: tops the spec up with other-group rare affixes (the ones
    already chosen stay)."""
    code, ilvl = spec['code'], spec['ilvl']
    d = cr.data
    for kind, key in (('magicprefix', 'rare_prefixes'), ('magicsuffix', 'rare_suffixes'),
                      ('magicprefix', 'rare_prefixes'), ('magicsuffix', 'rare_suffixes')):
        if len(spec['rare_prefixes']) + len(spec['rare_suffixes']) >= 3:
            break
        used = {d.affixes[k][i - 1]['group'] for k, lst in (('magicprefix', spec['rare_prefixes']),
                                                            ('magicsuffix', spec['rare_suffixes'])) for i in lst}
        for i, _l, a in cr.affix_choices(kind, code, ilvl, rare=True):
            if len(spec[key]) < 3 and i not in spec[key] and (not a['group'] or a['group'] not in used):
                spec[key].append(i)
                break
    return spec


class _Defaults:
    """The creator window's default logic (prepare_defaults, fill_new_rolls) without a window."""

    def __init__(self, cr):
        self.cr, self.data = cr, cr.data

    def make(self, spec, how='max', ilvl=99):
        import mxl_creator_gui as CG
        spec['ilvl'] = min(max(spec['ilvl'], ilvl), self.cr.max_ilvl(spec))   # crafts stop at 98 (cube output)
        CG.CreatorWindow.prepare_defaults(self, spec)
        self.add_affixes(spec)
        self.cr.roll(spec, how)
        return spec

    def add_affixes(self, spec):
        """What a user adds to the empty magic / rare / crafted item the creator starts with."""
        cr, code, ilvl, q = self.cr, spec['code'], spec['ilvl'], spec['quality']
        if q == 'magic' and not (spec.get('prefix') or spec.get('suffix')):
            ch = cr.affix_choices('magicprefix', code, ilvl) or cr.affix_choices('magicsuffix', code, ilvl)
            spec['prefix' if cr.affix_choices('magicprefix', code, ilvl) else 'suffix'] = ch[-1][0]
        elif q == 'rare' and not (spec['rare_prefixes'] or spec['rare_suffixes']):
            for kind, key in (('magicprefix', 'rare_prefixes'), ('magicsuffix', 'rare_suffixes')):
                groups = set()
                for i, _l, a in reversed(cr.affix_choices(kind, code, ilvl, rare=True)):
                    if len(spec[key]) >= 2:
                        break
                    if a['group'] not in groups:
                        spec[key].append(i)
                        groups.add(a['group'])
        elif q == 'crafted' and not (spec['rare_prefixes'] or spec['rare_suffixes']):
            cr.reroll_crafted(spec)


def _example(examples, key, text):
    """examples: list of texts, one per (tag, rule) key."""
    seen = examples.__dict__.setdefault('k', set()) if hasattr(examples, '__dict__') else None
    if seen is not None and key not in seen:
        seen.add(key)
        examples.append(text)


class _Ex(list):
    pass


def _problems(cr, spec, tag, bad, examples, v=None):
    import mxl_legit
    try:
        blob, _rec = cr.build(spec)
    except Exception as e:
        bad[(tag, 'build')] += 1
        _example(examples, (tag, 'build'), f'{tag} {spec["code"].strip()}: {type(e).__name__} {str(e)[:100]}')
        return None
    for f in mxl_legit.impossible(mxl_legit.check_item(blob)):
        bad[(tag, f.rule)] += 1
        _example(examples, (tag, f.rule), f'{tag} {spec["code"].strip()} {f.item}: {f.rule} {f.detail}')
    return blob


@T.test
def creator_default_items_are_legit():
    """Everything the creator builds by default in vanilla passes the server's checker: rare / crafted names and
    affixes, innate (automagic) affixes, every set and unique row, superior and low quality, the defense at its max,
    the creator's socket maximum, ethereal where offered."""
    import collections
    import time
    import mxl_legit
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    d = win.data
    v = mxl_legit._validator()
    dflt = _Defaults(cr)
    bad, examples, built, t0 = collections.Counter(), _Ex(), collections.Counter(), time.time()

    def go(spec, tag, how='max', ilvl=99):
        try:
            dflt.make(spec, how, ilvl)
        except Exception as e:
            bad[(tag, 'defaults')] += 1
            _example(examples, (tag, 'defaults'), f'{tag} {spec["code"]}: defaults {type(e).__name__} {e}')
            return
        if spec['code'] in d.bases and d.base(spec['code']).kind == 'armor':
            spec['defense'] = cr.defense_range(spec)[1]
        n = cr.creator_socket_limit(spec)
        spec['sockets'] = max(n, cr.innate_sockets(spec))
        if cr.ethereal_ok(spec):
            spec['ethereal'] = True
        if _problems(cr, spec, tag, bad, examples, v) is not None:
            built[tag] += 1

    reps = {}
    for code, (kind, row) in v.bases.items():
        c = code.ljust(4)
        if row.get('spawnable') == '1' and c in d.bases:
            reps.setdefault(row.get('type'), []).append(c)
    one = {t: cs[0] for t, cs in reps.items()}
    for t, c in sorted(one.items()):
        for ilvl in (30, 99):
            for q in ('normal', 'superior', 'low', 'magic', 'rare', 'crafted'):
                if c == 'gld ' or not (cr.can_have_quality(c, q) and
                                       (q not in ('magic', 'rare') or cr.can_roll_affixes(c, q))):
                    continue
                if q == 'crafted' and not cr.craft_rows(c):
                    continue
                spec = cr.new_spec(q, c)
                spec['ilvl'] = max(ilvl, cr.min_ilvl(spec))
                go(spec, q, ilvl=ilvl)
    for t, c in sorted(one.items()):
        if cr.can_have_quality(c, 'superior') and d.base(c).kind in ('weapons', 'armor'):
            for sup in cr.superior_choices(c):
                spec = cr.new_spec('superior', c)
                spec['superior'] = sup
                go(spec, 'superior-variant')
    # a rare / crafted item with each single rare-eligible affix, and every innate affix
    for t, c in sorted(one.items()):
        if not (cr.can_have_quality(c, 'rare') and cr.can_roll_affixes(c, 'rare')):
            continue
        for kind, key in (('magicprefix', 'rare_prefixes'), ('magicsuffix', 'rare_suffixes')):
            for i, _l, _a in cr.affix_choices(kind, c, 99, rare=True):
                spec = cr.new_spec('rare', c)
                spec[key] = [i]
                spec['ilvl'] = 99
                _pad_rare(cr, spec)
                go(spec, 'rare-affix')
    for c in sorted({x for cs in reps.values() for x in cs} - {'gld '}):
        for i, _l, _a in cr.auto_choices(c, 99):
            spec = cr.new_spec('normal', c)
            spec['ilvl'], spec['auto'] = 99, i
            go(spec, 'auto')
    for kind, rows, q in (('uniqueitems', d.uniques, 'unique'), ('setitems', d.set_items, 'set')):
        for row in range(len(rows)):
            if q == 'unique' and not cr.unique_enabled(row):
                continue
            if not rows[row].get('code') or rows[row]['code'] not in d.bases:
                continue
            go(cr.new_spec(q, None, row), q)
    for k, n in sorted(bad.items()):
        print('BAD', k, n)
    T.check(sum(built.values()) > 1000, f'{dict(built)} items built in {time.time() - t0:.0f} s')
    bad = +bad
    T.eq(dict(bad), {}, 'default creator items the server rejects: ' + ' | '.join(examples[:25]))



@T.test
def creator_starts_new_affix_items_empty():
    """Vanilla: a new magic / rare / crafted item has no affixes (the user adds them); the rare name keeps its
    default fragments."""
    import mxl_legit
    import mxl_creator_gui as CG
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    dflt = _Defaults(cr)
    seen = set()
    for code in ('hax ', 'rin ', 'cap '):
        for q in ('magic', 'rare', 'crafted'):
            if not cr.can_have_quality(code, q) or (q == 'crafted' and not cr.craft_rows(code)):
                continue
            spec = cr.new_spec(q, code)
            spec['ilvl'] = 99
            CG.CreatorWindow.prepare_defaults(dflt, spec)
            T.check(not (spec.get('prefix') or spec.get('suffix') or spec['rare_prefixes'] or spec['rare_suffixes']),
                    f'{q} {code}: starts without affixes: {spec}')
            if q != 'magic':
                T.check(spec['rare_names'] is not None, f'{q} {code}: has a default name')
            seen.add(q)
    T.check({'magic', 'rare'} <= seen, f'qualities checked: {seen}')


def _open_creator(win, **kw):
    import mxl_creator_gui as CG
    w = CG.CreatorWindow(win.app, data=win.data, **kw)
    T.pump(10)
    return w


def _walk(widget):
    for c in widget.winfo_children():
        yield c
        yield from _walk(c)


@T.test
def creator_rare_names_are_dropdowns():
    """Both parts of a rare / crafted name are read-only dropdowns (ttk.Combobox) with the full lists."""
    from tkinter import ttk
    import mxl_creator_gui as CG
    need()
    win = T.chartab()
    w = _open_creator(win, target=lambda blob: 'ok', target_label='x')
    cr = w.cr
    code = next(c for c in ('hax ', 'rin ', 'cap ') if cr.can_have_quality(c, 'rare'))
    for q in ('rare', 'crafted'):
        if q == 'crafted' and not cr.craft_rows(code):
            continue
        spec = cr.new_spec(q, code)
        spec['ilvl'] = 99
        w.spec = spec
        w.load_spec(spec)
        T.pump(5)
        names = cr.rare_name_choices(code)
        combos = [c for c in _walk(w.opts) if isinstance(c, ttk.Combobox)]
        for kind in ('rareprefix', 'raresuffix'):
            want = [CG.clean(t) for _, t in names[kind]]
            T.check(want, f'{kind}: a list')
            hit = [c for c in combos if list(c.cget('values')) == want]
            T.check(hit and str(hit[0].cget('state')) == 'readonly', f'{q} {kind}: a readonly dropdown holds the list')
    w.top.destroy()


@T.test
def creator_in_the_hero_editor_layout_creates_into_the_item_buffer():
    need()
    win = T.chartab()
    win.app._capy_clip = None
    w = _open_creator(win)
    spec = w.cr.new_spec('normal', 'hax ')
    w.spec = spec
    w.load_spec(spec)
    w.commit()
    T.pump(5)
    clip = getattr(win.app, '_capy_clip', None)
    T.check(clip is not None, 'the item is in the item buffer')
    T.check('item buffer' in str(win.app.status.cget('text')), f'status: {win.app.status.cget("text")!r}')
    from mxl_creator import decode_blob
    T.eq(decode_blob(bytes(clip[0]), win.data)[0]['code'].strip(), 'hax', 'the buffered item is the one made')
    w.top.destroy()
    win.app._capy_clip = None


@T.test
def creator_vanilla_has_no_shared_stash_target():
    """1.14d has no shared stash: the creator's button creates into the item buffer, nothing offers a stash file."""
    need()
    win = T.chartab()
    w = _open_creator(win)
    T.check('stash' not in str(w.btn_ok.cget('text')).lower(), f'button: {w.btn_ok.cget("text")!r}')
    T.check('shared' not in str(w.dest.cget('text')).lower() and 'stash' not in str(w.dest.cget('text')).lower(),
            f'destination: {w.dest.cget("text")!r}')
    w.top.destroy()


@T.test
def creator_diadem_and_hand_axe_offers():
    """A diadem (ci3) is offered the skill-tab prefixes and the class-skill affixes the server accepts (magic and
    rare, ilvl 99), each passing at max roll; a hand axe gets no Sorceress / Barbarian-only tab prefixes of the
    caster kind (their item types do not include axes)."""
    import mxl_legit
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    v = mxl_legit._validator()
    from d2bt.legit import allowed
    types = v.save_tables.ancestors('circ') | v.save_tables.ancestors(v.bases['ci3'][1].get('type2'))
    tab, cls = 0, 0
    for kind, key, rkey in (('magicprefix', 'prefix', 'rare_prefixes'), ('magicsuffix', 'suffix', 'rare_suffixes')):
        for rare in (False, True):
            offered = {i for i, _l, _a in cr.affix_choices(kind, 'ci3 ', 99, rare=rare)}
            for (t, i), (_t, row) in v.affixes.items():
                if t != kind or not allowed(v.save_tables.ancestors(v.bases['ci3'][1]['type']), row):
                    continue
                if row.get('mod1code') not in ('skilltab', 'ama', 'sor', 'nec', 'pal', 'bar', 'dru', 'ass'):
                    continue
                ok = row.get('spawnable') == '1' and int(row.get('frequency') or 0) > 0 and (not rare or row.get('rare') == '1')
                lvl = int(row.get('level') or 0)
                if ok and lvl <= cr.affix_level('ci3 ', 99) and (not row.get('maxlevel') or lvl <= 99):
                    T.check(i in offered, f'diadem {kind} {i} {row["name"]} ({row["mod1code"]}) offered (rare={rare})')
                    if row['mod1code'] == 'skilltab':
                        tab += 1
                    else:
                        cls += 1
            for i in offered:
                spec = cr.new_spec('rare' if rare else 'magic', 'ci3 ')
                spec['ilvl'] = 99
                autos = cr.auto_choices('ci3 ', 99, spec['quality'])
                spec['auto'] = autos[-1][0] if autos else None
                if rare:
                    names = cr.rare_name_choices('ci3 ')
                    spec['rare_names'] = (names['rareprefix'][0][0], names['raresuffix'][0][0])
                    spec[rkey] = [i]
                    _pad_rare(cr, spec)
                else:
                    spec[key] = i
                for m in cr.mods(spec):
                    if m.variable:
                        spec['rolls'][m.source] = m.max
                if v.affixes[(kind, i)][1].get('mod1code') in ('skilltab', 'ama', 'sor', 'nec', 'pal', 'bar', 'dru', 'ass'):
                    blob, _r = cr.build(spec)
                    T.eq(mxl_legit.impossible(mxl_legit.check_item(blob)), [], f'diadem {kind} {i} built')
    T.check(tab > 0 and cls > 0, f'diadem tab {tab} / class {cls} affixes checked')
    caster = {'sor', 'amul'}
    for kind in ('magicprefix', 'magicsuffix'):
        for i, _l, a in cr.affix_choices(kind, 'hax ', 99):
            row = v.affixes[(kind, i)][1]
            T.check(not (row.get('mod1code') == 'skilltab' and row.get('classspecific') == 'sor'),
                    f'hand axe is offered a Sorceress tab affix: {row["name"]}')


@T.test
def creator_rare_name_round_trip():
    """The chosen rare name fragments are what the item shows and what Edit item reads back."""
    import mxl_creator_gui as CG
    from mxl_creator import decode_blob
    from mxl_save import blob_item
    need()
    win = T.chartab()
    cr = _Defaults(win and __import__('mxl_rc_menu')._creator_for(win)).cr
    names = cr.rare_name_choices('hax ')
    pre, suf = names['rareprefix'][3], names['raresuffix'][5]
    spec = cr.new_spec('rare', 'hax ')
    spec['ilvl'] = 99
    spec['rare_names'] = (pre[0], suf[0])
    spec['rare_prefixes'], spec['rare_suffixes'] = [cr.affix_choices('magicprefix', 'hax ', 99, rare=True)[0][0]], \
        [cr.affix_choices('magicsuffix', 'hax ', 99, rare=True)[0][0]]
    _pad_rare(cr, spec)
    cr.roll(spec, 'max')
    blob, _rec = cr.build(spec)
    back = cr.spec_from_item(blob_item(blob, win.data))
    T.eq(tuple(back['rare_names']), (pre[0], suf[0]), 'Edit item reads the same name rows')


@T.test
def creator_hellfire_torch_every_class_and_grand_charm_tabs():
    """Random class skills (property function 36): the sheet's 0..6 is the class, the stat's value is the property's
    own 3 - built for each class the torch passes the checker. A grand charm is offered the skill-tab prefixes of
    all seven classes."""
    import mxl_legit
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    v = mxl_legit._validator()
    d = win.data
    row = next(i for i, r in enumerate(v.uniques) if r['index'] == 'Hellfire Torch')
    for cls in range(7):
        spec = cr.new_spec('unique', None, row)
        cr.roll(spec, 'max')
        for m in cr.mods(spec):
            if m.raw[0] == next(p for p in range(len(d.prop_func)) if d.prop_func[p] == 36):
                spec['rolls'][m.source] = cls
        blob, rec = cr.build(spec)
        T.eq(mxl_legit.impossible(mxl_legit.check_item(blob)), [], f'torch class {cls}')
        st = [x for x in rec['stats'] if x['id'] == 83]
        T.eq([(x['param'], x['value']) for x in st], [(cls, 3)], f'torch class {cls}: +3 to that class')
    classes = set()
    for kind in ('magicprefix', 'magicsuffix'):
        for i, _l, _a in cr.affix_choices(kind, 'cm3 ', 99):
            r = v.affixes[(kind, i)][1]
            if r.get('mod1code') == 'skilltab':
                classes.add(int(r['mod1param']) // 3)
    T.eq(classes, set(range(7)), 'grand charm skill-tab prefixes of all 7 classes')


@T.test
def copies_and_duplicates_get_a_new_item_id():
    need()
    import mxl_rc_menu as RC
    from mxl_creator import ClipItem, decode_blob, renew_item_ids
    win = T.chartab()
    cr = RC._creator_for(win)
    spec = cr.new_spec('normal', 'hax ')
    blob, _r = cr.build(spec)
    old = decode_blob(blob, win.data)[0]['id']
    new = renew_item_ids(blob, win.data)
    rec = decode_blob(new, win.data)[0]
    T.check(rec['id'] != old, 'the renewed copy has another id')
    T.eq((rec['code'], rec['ilvl'], rec['quality']), ('hax ', spec['ilvl'], 'normal'), 'the rest of the item is unchanged')
    clip = ClipItem(blob, 'x', win.data)
    a, b = decode_blob(clip[0], win.data)[0]['id'], decode_blob(clip[0], win.data)[0]['id']
    T.check(a != b and old not in (a, b), 'every paste of the clipboard item has its own id')
    T.eq(mxl_legit_impossible(new), [], 'a renewed copy is still a legit item')


def mxl_legit_impossible(blob):
    import mxl_legit
    return mxl_legit.impossible(mxl_legit.check_item(blob))


@T.test
def creator_runewords_and_defense_are_legit():
    """Every runeword in up to three of its bases (plain and ethereal where offered), defense at its max."""
    import collections
    import mxl_legit
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    d = win.data
    bad, ex, n = collections.Counter(), _Ex(), 0
    for row, _name, _runes in cr.runewords():
        bases, seen = cr.runeword_bases(row), set()
        picks = [b for b in bases if not (b.type in seen or seen.add(b.type))][:3]
        for b in picks:
            for eth in (False, True):
                spec = cr.new_spec('runeword', b.code, row)
                spec['ilvl'] = 99
                spec['sockets'] = len(d.runewords[row][1])
                if eth and not cr.ethereal_ok(spec):
                    continue
                spec['ethereal'] = eth
                import mxl_creator_gui as CG
                CG.CreatorWindow.prepare_defaults(_Defaults(cr), spec)
                cr.roll(spec, 'max')
                if d.base(b.code).kind == 'armor':
                    spec['defense'] = cr.defense_range(spec)[1]
                n += 1
                _problems(cr, spec, 'runeword', bad, ex)
    T.check(n > 100, f'{n} runeword items built')
    T.eq(dict(+bad), {}, 'runeword items the server rejects: ' + ' | '.join(ex[:10]))


@T.test
def make_item_socketed_follows_the_servers_socket_rule_in_legit_mode():
    """A rare helm gets at most 1 socket through the socket menu in Legit Mode, up to the hand-edit limit without."""
    need()
    import mxl_mock_gui as G
    import mxl_socket_menu as SM
    from mxl_creator import decode_blob
    from mxl_rc_menu import _creator_for
    win = T.chartab()
    cr = _creator_for(win)
    code = next(c for c in ('cap ', 'skp ', 'ghm ') if c in win.data.bases and cr.can_have_quality(c, 'rare'))
    spec = cr.new_spec('rare', code)
    spec['ilvl'] = 99
    names = cr.rare_name_choices(code)
    spec['rare_names'] = (names['rareprefix'][0][0], names['raresuffix'][0][0])
    spec['rare_prefixes'] = [cr.affix_choices('magicprefix', code, 99, rare=True)[0][0]]
    spec['rare_suffixes'] = [cr.affix_choices('magicsuffix', code, 99, rare=True)[0][0]]
    _pad_rare(cr, spec)
    cr.roll(spec, 'max')
    blob, _r = cr.build(spec)
    rec = decode_blob(blob, win.data)[0]
    try:
        G.set_legit(True)
        T.eq(SM.max_sockets(cr, code, rec), 1, 'rare helm, Legit Mode on')
        G.set_legit(False)
        T.check(SM.max_sockets(cr, code, rec) >= 4, f'Legit Mode off: {SM.max_sockets(cr, code, rec)}')
    finally:
        G.set_legit(False)



@T.test
def legit_save_judges_only_what_the_edit_adds():
    """User report: editing one item refused because of OTHER non-legit items on the character. A save is refused
    only for impossible findings the change adds; a new hacked value is still refused."""
    need()
    import shutil
    import mxl_char
    import mxl_legit
    import mxl_mock_gui as G
    T.chartab()
    path = SAVES / 'mixed.d2s'
    shutil.copy2(SOURCE / 'complex.d2s', path)                 # holds editor-made items (many findings)
    if not mxl_legit.prepare() or not mxl_legit.impossible(mxl_legit.check_character(path.read_bytes())):
        T.skip('stock tables unavailable or the sample has no findings')
    G.set_legit(True)
    try:
        ch = mxl_char.Character(str(path), T.G.app.data)
        ch.remove(ch.items[0], False)                         # an edit that adds nothing illegal
        ch.save(backup=False)
        T.check(len(mxl_char.Character(str(path), T.G.app.data).items) == len(ch.items), 'saved despite old findings')
        ch = mxl_char.Character(str(path), T.G.app.data)
        before = path.read_bytes()
        ch.set_stat(0, 1000)                                  # adds a stat-points finding
        try:
            ch.save(backup=False)
        except mxl_char.CharError as e:
            T.check(isinstance(e, mxl_legit.LegitError), f'new finding refused: {e}')
        else:
            T.check(False, 'a new hacked value was written in Legit mode')
        T.eq(path.read_bytes(), before, 'file unchanged after the refusal')
    finally:
        G.set_legit(False)


@T.test
def rare_name_storm_touch_round_trip():
    """Tester: a rare ring named "Storm Touch" showed as "Rune Finger". The game reads the ids 1-based over
    raresuffix + rareprefix (D2Common DATATBLS_GetRareAffixTxtRecord); written 169 / 97, shown "Storm Touch"."""
    need()
    import mxl_creator as C
    import mxl_legit
    import mxl_rules
    from mxl_rc_menu import _creator_for
    win = T.chartab()
    cr = _creator_for(win)
    d = win.data

    def row(lst, word):
        return next(k for k, x in enumerate(lst)
                    if word in str(x if isinstance(x, str) else getattr(x, 'get', lambda k: x)('name')).lower())
    stored = cr.rare_names_stored((row(d.rare_prefix, 'storm'), row(d.rare_suffix, 'touch')))
    T.eq(tuple(stored), (169, 97), 'written as the game numbers them')
    spec = cr.new_spec('rare', 'rin ')
    spec['ilvl'] = 99
    spec['rare_names'] = cr.rare_names_from_stored(stored)
    pre = cr.affix_choices('magicprefix', 'rin ', 99, rare=True)
    if pre:
        spec['rare_prefixes'] = [pre[0][0]]
    _pad_rare(cr, spec)
    blob, _rec = cr.build(spec)
    it = C.decode_item(bytes(blob), d)[0]
    T.eq(tuple(it['rare_names']), (169, 97), 'the saved ids')
    T.check('storm touch' in str(mxl_rules.rare_name(it, d)).lower(), f'shown as {mxl_rules.rare_name(it, d)!r}')
    if mxl_legit.prepare():
        T.eq([f.rule for f in mxl_legit.check_item(blob) if f.rule == 'rare-name'], [], 'the server accepts the name')
def stat_params_use_the_dev_kit_vocabulary():
    """Skill-tab / class params are named by statvocab ('Combat Skills (Barbarian Only)'), stat lines come from
    statvocab.display."""
    need()
    import mxl_statnames as SN
    win = T.chartab()
    tabs = dict(SN.param_choices(win.data, 188))
    T.check('Combat Skills (Barbarian Only)' in tabs, f'skill tab names: {list(tabs)[:4]}')
    T.eq(tabs['Combat Skills (Barbarian Only)'], 4 << 3, 'the packed class << 3 | tab layer')
    T.check('Barbarian' in dict(SN.param_choices(win.data, 83)), 'class names')
    T.eq(SN.vanilla_stat_value(win.data, 188, 4 << 3, 2), '+2 to Combat Skills (Barbarian Only)', 'item line')
    from mxl_vanilla_he_extras import skill_tab_choices
    T.eq(dict(skill_tab_choices(win.data))['Combat Skills (Barbarian Only)'], 4 << 3, 'Item editor dropdown')


@T.test
def creator_affix_inference_compares_the_skill_tab_layer():
    """A skill-tab affix's stat carries the packed layer (class << 3 | tab), as the saved item does."""
    need()
    import mxl_legit
    import mxl_creator as MC
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    cr = _creator_for(T.chartab())
    found = 0
    for _i, _l, a in cr.affix_choices('magicprefix', 'cm3 ', 99):
        for m in a['mods']:
            if cr.data.prop_func[m['prop']] == 10:
                st = MC.layered_stats([(m['prop'], m['param'], m['min'], m['max'])], cr.data, 'max')
                T.eq([x['param'] for x in st], [((m['param'] // 3) << 3) | (m['param'] % 3)], 'packed layer')
                found += 1
    T.check(found >= 7, f'{found} skill-tab prefixes on a grand charm')


@T.test
def create_here_writes_where_clicked_not_into_the_item_buffer():
    """Doc #1: "Create here" put the new item into the item buffer (Picked Up) in the Hero Editor layout. A creator
    opened for a place calls its writer; the item buffer stays as it was."""
    need()
    win = T.chartab()
    win.app._capy_clip = None
    called = []
    w = _open_creator(win, target=lambda blob: called.append(1) or 'written', target_label='x')
    spec = w.cr.new_spec('normal', 'hax ')
    w.spec = spec
    w.load_spec(spec)
    w.commit()
    T.pump(5)
    T.check(called and getattr(win.app, '_capy_clip', None) is None, 'written there, item buffer untouched')
    w.top.destroy()
    win.app._capy_clip = None


@T.test
def convert_remaps_retired_affix_rows_and_rare_name_fragments():
    """A rare ring made by an older editor: retired classic rows (prefix 78, suffix 91: frequency 0) and the rare name
    fragment 199 the base cannot have. Convert to Strict Legit maps the rows to the rolling twins that
    legal_affixes offers, replaces the fragment, clamps the rolls and leaves no impossible finding."""
    need()
    import mxl_legit
    import mxl_legit_convert as LC
    from mxl_creator import build_blob, decode_blob
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    v = mxl_legit._validator()
    spec = cr.new_spec('rare', 'rin ')
    spec['ilvl'] = 80
    names = cr.rare_name_choices('rin ')
    spec['rare_names'] = (names['rareprefix'][0][0], names['raresuffix'][0][0])
    spec['rare_prefixes'] = [cr.affix_choices('magicprefix', 'rin ', 80, rare=True)[0][0]]
    spec['rare_suffixes'] = [cr.affix_choices('magicsuffix', 'rin ', 80, rare=True)[0][0]]
    _pad_rare(cr, spec)
    cr.roll(spec, 'max')
    blob, _r = cr.build(spec)
    rec, kids = decode_blob(blob, win.data)
    rec['rare_affixes'][0], rec['rare_affixes'][1] = 78, 91
    old = build_blob(rec, kids, win.data, preserve_stat_order=True)
    found = mxl_legit.impossible(mxl_legit.check_item(old))
    T.check(any(f.rule == 'affix-quality' for f in found), f'the retired rows are refused: {[f.detail for f in found]}')
    res = LC.convert(old, win.data)
    T.check(res.blob is not None, f'converted: {res.changes} / {[f.detail for f in res.remaining]}')
    T.eq(mxl_legit.impossible(mxl_legit.check_item(res.blob)), [], 'no impossible finding left')
    new = decode_blob(res.blob, win.data)[0]['rare_affixes']
    made = decode_blob(blob, win.data)[0]['rare_affixes']   # the stats are still those of the rows it was made with
    T.eq({v.affixes[('magicprefix', new[0])][1]['name'], v.affixes[('magicsuffix', new[1])][1]['name']},
         {v.affixes[('magicprefix', made[0])][1]['name'], v.affixes[('magicsuffix', made[1])][1]['name']},
         'the rolling rows that carry the item\'s own stats')
    T.check(new[0] != 78 and new[1] != 91, f'rows replaced: {new[:2]}')
    # the fragment: a name the base cannot have
    rec2, kids2 = decode_blob(blob, win.data)
    rec2['rare_names'] = (199, rec2['rare_names'][1])
    bad = build_blob(rec2, kids2, win.data, preserve_stat_order=True)
    f2 = mxl_legit.impossible(mxl_legit.check_item(bad))
    if any(f.rule == 'rare-name' for f in f2):
        r2 = LC.convert(bad, win.data)
        T.check(r2.blob is not None and not mxl_legit.impossible(mxl_legit.check_item(r2.blob)),
                f'fragment replaced: {r2.changes}')



@T.test
def set_items_carry_their_partial_set_bonuses():
    """Tester: Trang-Oul's Claws lacked "+25% to Poison Skill Damage" - a partial set bonus (setitems aprop3a,
    3 items) the item stores in its own set lists. Every set item is built with them and passes the validator."""
    need()
    import mxl_creator as C
    import mxl_legit
    from mxl_rc_menu import _creator_for
    win = T.chartab()
    cr = _creator_for(win)
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    row = next(k for k, label, _r in cr.set_items() if 'Trang' in label and 'Claws' in label)
    spec = cr.new_spec('set', None, row)
    blob, _rec = cr.build(spec)
    it = C.decode_item(bytes(blob), win.data)[0]
    bonus = [s for k in range(5) for s in (it.get(f'set_stats_{k}') or [])]
    T.check(any(s['value'] == 25 for s in bonus), f'the 3-item bonus is there: {bonus} (mask {it.get("set_mask")})')
    T.eq(mxl_legit.impossible(mxl_legit.check_item(blob)), [], 'the server accepts it')
    bad = []
    for key, label, _r in cr.set_items():
        sp = cr.new_spec('set', None, key)
        try:
            autos = cr.auto_choices(sp['code'], sp['ilvl'], 'set')
        except TypeError:
            autos = cr.auto_choices(sp['code'], sp['ilvl'])
        if autos:
            sp['auto'] = autos[0][0]                         # class bases need their innate (the GUI default)
        try:
            b2, _ = cr.build(sp)
        except Exception as e:
            bad.append(f'{label}: {type(e).__name__} {e}')
            continue
        bad += [f'{label}: {f.rule} {f.detail}' for f in mxl_legit.impossible(mxl_legit.check_item(b2))]
    T.eq(bad, [], 'every set item with its bonuses passes')


@T.test
def convert_fixes_ethereal_base_defense_and_renews_the_id():
    """Old editors stored an ethereal item's base defense without its x1.5 (server: "base defense outside range",
    suspicious). Convert puts it in range and gives the item a fresh id (copies with one id: "duplicate")."""
    need()
    import mxl_creator as C
    import mxl_legit
    import mxl_legit_convert as LC
    from mxl_rc_menu import _creator_for
    win = T.chartab()
    cr = _creator_for(win)
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    spec = cr.new_spec('normal', 'uui ')
    spec['ilvl'] = 99
    spec['ethereal'] = True
    blob, _rec = cr.build(spec)
    rec, kids = C.decode_blob(bytes(blob), win.data)
    rec['defense'] = rec['defense'] * 2 // 3                # stored without the ethereal x1.5
    bad = C.build_blob(rec, kids, win.data, preserve_stat_order=True)
    T.check(any(f.rule == 'defense' for f in mxl_legit.check_item(bad)), 'the old value is out of range')
    res = LC.convert(bad, win.data)
    T.check(res.blob is not None, 'converted')
    T.eq([f.rule for f in mxl_legit.check_item(res.blob) if f.rule == 'defense'], [], 'defense in range')
    T.check(C.decode_blob(res.blob, win.data)[0]['id'] != rec['id'], 'a fresh item id')


@T.test
def convert_adds_missing_required_stats():
    """Tester characters from older releases: Spirit without its FHR, Enigma without its defense... Convert adds
    every stat the game always puts on the item (d2bt required_stats) at the top of its range."""
    need()
    import mxl_creator as C
    import mxl_legit
    import mxl_legit_convert as LC
    from mxl_rc_menu import _creator_for
    win = T.chartab()
    cr = _creator_for(win)
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    key = next(k for k, label, _r in cr.runewords() if 'Spirit' in label)
    spec = cr.new_spec('runeword', 'uit ', key)
    spec['ilvl'] = 99
    spec['sockets'] = 4
    blob, _rec = cr.build(spec)
    rec, kids = C.decode_blob(bytes(blob), win.data)
    rec['stats_runeword'] = [x for x in rec['stats_runeword'] if x['id'] != 99]      # FHR gone
    bad = C.build_blob(rec, kids, win.data, preserve_stat_order=True)
    T.check(any(f.rule == 'missing-stat' for f in mxl_legit.check_item(bad)), 'the missing FHR is found')
    res = LC.convert(bad, win.data)
    T.check(res.blob is not None, f'converted: {res.changes}')
    T.eq(mxl_legit.impossible(mxl_legit.check_item(res.blob)), [], 'complete again')
    fhr = [x['value'] for x in C.decode_blob(res.blob, win.data)[0]['stats_runeword'] if x['id'] == 99]
    T.eq(fhr, [55], 'FHR 55 back')


@T.test
def disabled_unique_rows_are_not_offered():
    """uniqueitems rows with enabled = 0 never drop (dev kit fact-check: Azurewrath, Constricting Ring were listed);
    the real uber charms and Gheed's stay."""
    need()
    from mxl_rc_menu import _creator_for
    win = T.chartab()
    import mxl_legit
    offered = _creator_for(win).uniques()
    labels = [label for _k, label, _r in offered]
    v = mxl_legit._validator()
    disabled = [k for k, _l, _r in offered if v.uniques[k].get('enabled') != '1']
    T.eq(disabled, [], 'no disabled row offered (Azurewrath row 29: the old one; row 301 is the real one)')
    for name in ('Hellfire Torch', 'Annihilus', "Gheed's Fortune"):
        T.check(any(name in x for x in labels), f'{name} still offered')

@T.test
def staff_mods_of_a_wand_build_and_validate():
    """Bone Wand: up to 3 Necromancer staff mods (native stat 107), none of another class, a 4th refused."""
    need()
    import mxl_legit
    from mxl_creator import CreateError, decode_blob
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    spec = cr.new_spec('magic', 'bwn ')
    spec['ilvl'] = 99
    spec['prefix'] = cr.affix_choices('magicprefix', 'bwn ', 99)[0][0]
    T.eq(spec['staffmods'], [], 'a new item starts with none')
    ch = cr.staffmod_choices(spec)
    names = [n for _i, n, _m in ch]
    T.check(len(ch) >= 4, f'choices offered: {names}')
    v = mxl_legit._validator()
    T.check(all((v.rows('skills')[i].get('charclass') or '').strip() == 'nec' for i, _n, _m in ch), 'only Necromancer skills')
    T.check(not any((v.rows('skills')[i].get('charclass') or '').strip() == 'sor' for i, _n, _m in ch), 'no Sorceress skill')
    sor = next(i for i, r in enumerate(v.rows('skills')) if (r.get('charclass') or '').strip() == 'sor')
    spec['staffmods'] = [(sor, 1)]
    try:
        cr.build(spec)
        T.check(False, 'a Sorceress skill on a wand is refused')
    except CreateError:
        pass
    spec['staffmods'] = [(i, 3) for i, _n, _m in ch[:3]]
    blob, _r = cr.build(spec)
    T.eq(mxl_legit.impossible(mxl_legit.check_item(blob)), [], 'three staff mods at level 3 validate')
    got = sorted((s['param'], s['value']) for s in decode_blob(bytes(blob), win.data)[0]['stats'] if s['id'] == 107)
    T.eq(got, sorted(spec['staffmods']), 'written as stat 107')
    spec2 = cr.spec_from_item(decode_blob(bytes(blob), win.data)[0])
    T.eq(sorted(spec2['staffmods']), sorted(spec['staffmods']), 'edit item recognises them')
    T.check(not any(x['id'] == 107 for x in spec2['extra']), 'not kept as unknown stats')
    spec['staffmods'] = [(i, 3) for i, _n, _m in ch[:4]]
    try:
        cr.build(spec)
        T.check(False, 'a 4th staff mod is refused')
    except CreateError:
        pass
    spec['staffmods'] = [(ch[0][0], 3), (ch[0][0], 2)]
    try:
        cr.build(spec)
        T.check(False, 'a duplicate is refused')
    except CreateError:
        pass
    spec['staffmods'] = [(ch[0][0], 4)]
    try:
        cr.build(spec)
        T.check(False, 'level 4 is refused')
    except CreateError:
        pass
    low = cr.new_spec('magic', 'bwn ')
    low['ilvl'] = 1
    T.check(len(cr.staffmod_choices(low)) < len(ch), 'a low item level reaches fewer tiers')
    T.eq(cr.staffmod_choices(cr.new_spec('magic', 'lsd ')), [], 'a sword has none')


@T.test
def staff_mod_pairs_follow_the_per_slot_tier_rule():
    """Each staff-mod slot rolls its own tier (base-2..base+1, base by ilvl > 11/18/24/36), so a set of skills is
    possible exactly where every skill's own window holds the item level. Player: Dragon Talon (tier 1) + Fade
    (tier 4) on a claw: base 3, item level 19-24 (rare: Dragon Talon needs boots, so six rerolls must fail);
    Dragon Talon + a tier-5/6 skill never fit one item."""
    need()
    import mxl_legit
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    cr = _creator_for(T.chartab())
    v = mxl_legit._validator()
    code = next(c for c in cr.data.bases if cr.staffmod_class(c) == 'ass')
    spec = cr.new_spec('magic', code)
    names = {n.replace(' (rare)', ''): i for i, n, _m in cr.staffmod_choices(spec, any_level=True)}
    dt, fade = names['Dragon Talon'], names['Fade']
    T.eq(cr.staffmod_level_range(spec, [dt, fade]), (19, 24), 'Dragon Talon + Fade: item level 19-24 only')
    T.eq(cr.staffmod_level_range(spec, [fade]), (19, 110), 'Fade alone')
    top = max(names.values())
    T.eq(cr.staffmod_tier(spec, top), 6, 'last skill is tier 6')
    T.eq(cr.staffmod_level_range(spec, [dt, top]), None, 'tier 1 + tier 6 cannot roll together at any level')
    # brute force the game rule: an item level allows a set when every tier is inside base-2..base+1
    def possible(tiers, il):
        b = 1 + sum(il > t for t in (11, 18, 24, 36))
        return all(max(1, b - 2) <= t <= b + 1 for t in tiers)
    for sk in ([dt, fade], [fade], [dt, top], [dt, names['Dragon Claw'], fade]):
        ok = [il for il in range(1, 100) if possible([cr.staffmod_tier(spec, s) for s in sk], il)]
        rng = cr.staffmod_level_range(spec, sk)
        T.eq(rng and [il for il in range(1, 100) if rng[0] <= il <= rng[1]], ok or None, f'range matches the rule {sk}')


@T.test
def staff_mods_section_is_in_the_gui_for_a_wand_only():
    need()
    win = T.chartab()
    w = _open_creator(win, target=lambda blob: 'ok', target_label='x')
    for code, want in (('bwn ', True), ('lsd ', False)):
        spec = w.cr.new_spec('magic', code)
        spec['ilvl'] = 99
        w.spec = spec
        w.load_spec(spec)
        T.pump(5)
        kinds = [k for k, _w in w.staffmod_widgets]
        T.eq(kinds.count('skill'), 3 if want else 0, f'{code}: skill rows')
        T.eq(kinds.count('level'), 3 if want else 0, f'{code}: level rows')
    spec = w.cr.new_spec('magic', 'bwn ')
    spec['ilvl'] = 99
    w.spec = spec
    w.load_spec(spec)
    first = w.cr.staffmod_choices(spec)[0][0]
    w.set_staffmod(0, sid=first)
    T.eq(w.spec['staffmods'], [(first, 3)], 'picking a skill sets it')
    w.top.destroy()



@T.test
def chance_to_cast_level_follows_the_item_level():
    """Dev kit fact-check: chance-to-cast props with a sheet level <= 0 (Lightsabre, Stormrider, Hellslayer...) got
    level 0; the game sets it from the item level (ITEMMODS_PropertyFunc11, d2bt proc_level)."""
    need()
    import mxl_creator as C
    import mxl_legit
    from mxl_rc_menu import _creator_for
    win = T.chartab()
    cr = _creator_for(win)
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    for name in ('Lightsabre', 'Stormrider'):
        row = next((k for k, label, _r in cr.uniques() if name in label), None)
        if row is None:
            continue
        spec = cr.new_spec('unique', None, row)
        blob, _rec = cr.build(spec)
        it = C.decode_item(bytes(blob), win.data)[0]
        procs = [x for x in it['stats'] if x['id'] in (195, 196, 197, 198, 199, 201)]
        T.check(procs and all((x.get('param') or 0) & 63 for x in procs), f'{name}: proc levels {procs}')
        T.eq(mxl_legit.impossible(mxl_legit.check_item(blob)), [], f'{name} passes the server')


@T.test
def every_staffmod_skill_is_offered_and_the_item_level_follows():
    """User: Bone Armor was missing from wands. It is a tier-1 Necromancer skill the game rolls up to item level 24;
    the creator offers every class skill and moves the item level so the chosen skills can roll."""
    need()
    import mxl_legit
    win = T.chartab()
    w = _open_creator(win)
    spec = w.cr.new_spec('magic', 'bwn ')
    spec['ilvl'] = 99
    w.spec = spec
    w.load_spec(spec)
    names = {n: i for i, n, _m in w.cr.staffmod_choices(w.spec, any_level=True)}
    bone = next((i for n, i in names.items() if 'Bone Armor' in n), None)
    T.check(bone is not None, f'Bone Armor offered: {sorted(names)[:8]}')
    w.set_staffmod(0, sid=bone)
    T.pump(3)
    T.check(w.spec['ilvl'] <= 24, f"item level moved to {w.spec['ilvl']}")
    T.eq([x[0] for x in w.spec['staffmods']], [bone], 'Bone Armor kept')
    pre = w.cr.affix_choices('magicprefix', 'bwn ', w.spec['ilvl'])
    if pre:
        w.spec['prefix'] = pre[0][0]
    blob, _rec = w.cr.build(w.spec)
    if mxl_legit.prepare():
        T.eq(mxl_legit.impossible(mxl_legit.check_item(blob)), [], 'the server accepts it')
    w.top.destroy()


@T.test
def runeword_item_level_survives_a_low_tier_skill_pick():
    """Player: Fury on Greater Talons at 99, Skill 1 Fade keeps 99, Skill 2 Dragon Talon silently set 24. Dragon Talon
    is a tier-1 skill the game rolls only up to item level 24, so the pick is refused and 99 stays."""
    need()
    win = T.chartab()
    w = _open_creator(win)
    cr = w.cr
    row = next(i for i, r in enumerate(cr.data.runewords) if cr.data.key(r[0]) == 'Fury')
    cls = [b for b in cr.runeword_bases(row) if cr.staffmod_class(b.code) == 'ass']
    T.check(cls, 'a Fury base with class staff mods exists')
    spec = cr.new_spec('runeword', cls[0].code, row)
    spec['sockets'] = len(cr.data.runewords[row][1])
    spec['ilvl'] = 99
    w.spec = spec
    w.load_spec(spec)
    names = {n: i for i, n, _m in cr.staffmod_choices(w.spec, any_level=True)}
    dt = next(i for n, i in names.items() if 'Dragon Talon' in n)
    fade = next(i for n, i in names.items() if n.startswith('Fade'))
    w.set_staffmod(0, sid=fade)
    T.eq(w.spec['ilvl'], 99, 'Fade keeps 99')
    w.set_staffmod(1, sid=dt)
    T.eq(w.spec['ilvl'], 99, 'Dragon Talon does not move the item level')
    T.eq([x[0] for x in w.spec['staffmods']], [fade], 'Dragon Talon refused')
    w.top.destroy()


@T.test
def creator_offers_exactly_what_possible_lists():
    """The dev kit's possible() lists what can spawn on a base at a quality and item level; the creator must offer
    exactly that: prefixes, suffixes, automagic, staff-mod skills, sockets, ethereal and superior rows."""
    need()
    import time
    import mxl_legit
    from d2bt.itemgen import possible
    win = T.chartab()
    v = mxl_legit._validator()
    from mxl_rc_menu import _creator_for
    cr = _creator_for(win)
    qids = {'low': 1, 'normal': 2, 'superior': 3, 'magic': 4, 'rare': 6, 'crafted': 8, 'runeword': 2}
    ilvls = (1, 12, 19, 25, 37, 60, 85, 99)
    bases = [b for b in cr.bases() if b.code.strip() in v.bases]
    per_type, picked = {}, []
    for b in bases:                      # every item type at least once, a few bases of each
        t = v.bases[b.code.strip()][1].get('type')
        if per_type.get(t, 0) < (1 if b.kind == 'misc' else 2):
            per_type[t] = per_type.get(t, 0) + 1
            picked.append(b)
    bad = {}

    def miss(kind, b, text):
        t = v.bases[b.code.strip()][1].get('type')
        row = bad.setdefault((kind, t), [0, text])
        row[0] += 1

    t0 = time.time()
    for b in picked:
        raw, code = b.code, b.code.strip()     # the creator keys its bases with the table's padding
        offered = sorted(cr.superior_choices(raw))
        want = sorted(possible(v, code, 3, 1)['superior'])
        if offered != want:
            miss('superior', b, f'{code}: offered {offered} possible {want}')
        for qn, qid in qids.items():
            if qn in ('low', 'superior') and not cr.can_have_quality(raw, qn):
                continue
            for ilvl in ilvls:
                p = possible(v, code, qid, ilvl)
                spec = cr.new_spec(qn, raw)
                spec['ilvl'] = ilvl
                if qn in ('magic', 'rare', 'crafted'):
                    for kind, key in (('magicprefix', 'prefix'), ('magicsuffix', 'suffix')):
                        got = sorted(i for i, _l, _a in cr.affix_choices(kind, raw, ilvl, rare=qn != 'magic'))
                        want = sorted(r['id'] for r in p['affixes'][key])
                        if got != want:
                            miss(key, b, f'{code} {qn} ilvl {ilvl}: extra {sorted(set(got) - set(want))[:6]} '
                                         f'missing {sorted(set(want) - set(got))[:6]}')
                if qn in ('magic', 'rare', 'crafted', 'normal', 'superior', 'low'):
                    got = sorted(i for i, _l, _a in cr.auto_choices(raw, ilvl, qn))
                    want = sorted(r['id'] for r in p['affixes']['automagic'])
                    if got != want and qn in ('magic', 'rare', 'crafted', 'normal'):
                        miss('automagic', b, f'{code} {qn} ilvl {ilvl}: got {got[:6]} want {want[:6]}')
                if qn in cr.STAFFMOD_QUALITIES:
                    # possible() lists the common rolls; a skill whose weapon type does not fit is offered too,
                    # marked rare (kept when all 6 rerolls fail: doc #2, Holy Shield on scepters)
                    got = sorted(i for i, n, _m in cr.staffmod_choices(spec) if not n.endswith(' (rare)'))
                    sm = p['staffmods']
                    want = sorted({s for t in sm['tiers'] for s in sm['skills'][t]}) if sm else []
                    if got != want:
                        miss('staffmods', b, f'{code} {qn} ilvl {ilvl}: got {got} want {want}')
                if qn != 'runeword':
                    # sockets on every quality: possible()['sockets']['max'] is the cap without a socket affix (dev kit
                    # 3a34bf1: drop sockets, or Larzuk: magic 2, rare / crafted 1)
                    lim, mx = cr.creator_socket_limit(spec), p['sockets']['max']
                    if lim != mx:
                        miss('sockets', b, f'{code} {qn} ilvl {ilvl}: creator {lim} possible {mx}')
                    if bool(cr.ethereal_ok(spec)) != bool(p['ethereal_allowed']):
                        miss('ethereal', b, f"{code} {qn}: creator {cr.ethereal_ok(spec)} possible {p['ethereal_allowed']}")
    report = {f'{k} / {t}': (n, ex) for (k, t), (n, ex) in sorted(bad.items())}
    T.check(not report, f'{len(picked)} bases in {time.time() - t0:.0f}s, mismatches: {report}')



@T.test
def normal_charm_reads_its_affix_field():
    """A tester's character showed "cm1 - 495": an identified normal-quality charm has 1 + 11 bits after its quality
    (D2MOO ITEMS_DecodeItemBitstreamComplete). The charm decodes, and re-encodes to the same bytes."""
    need()
    from mxl_creator import decode_item, encode_item
    win = T.chartab()
    blob = bytes.fromhex('4a4d100080006400403ad616030200000080bf0000c458157269cc4ff67bf537f67bf51ff67bf567f7affbd5fd54ff53ff52ff88fe87fe62c0fe07')
    rec, n = decode_item(blob, win.data)
    T.eq(n, len(blob), 'the whole item is read')
    T.eq(rec['charm_affix'], (0, 0), 'the affix field')
    ids = [x['id'] for x in rec['stats']]
    T.eq(ids, [98, 66, 151, 201, 198, 195, 236, 235, 234, 340, 339, 338, 136, 135, 98], 'stats as the game reads them')
    T.eq(bytes(encode_item(rec, win.data, preserve_stat_order=True)), blob, 'written back unchanged')


@T.test
def nv_states_use_the_dev_kit_names():
    """Owner: the editor showed wrong NV state names (raw keys, skill names). Vanilla uses the dev kit's 1.14d list
    (d2bt/data/nv_states_114d.json: states.txt ids, ShadowDiablo "Nv States" names)."""
    need()
    import json
    import os
    import d2bt
    from mxl_creator import decode_item
    from mxl_statnames import state_name, state_names_sorted, vanilla_stat_value
    win = T.chartab()
    with open(os.path.join(os.path.dirname(d2bt.__file__), 'data', 'nv_states_114d.json'), encoding='utf-8') as f:
        rows = json.load(f)['states']
    bad = [(r['id'], r['name'], state_name(win.data, r['id'])) for r in rows if r['id'] and r.get('name')
           and state_name(win.data, r['id']) != r['name']]
    T.eq(bad, [], 'every state by the list')
    T.eq(state_name(win.data, 86), 'Just Hit', '86')
    T.eq(state_name(win.data, 8), 'Resist All', '8 (not Salvation)')
    picks = state_names_sorted(win.data)
    T.eq(len(picks), 185, 'the picker lists all 185 states, 0-184')
    T.eq(len({label for label, _sid in picks}), 185, 'every label unique')
    T.eq([n.casefold() for n, _ in picks], sorted(n.casefold() for n, _ in picks), 'by name (user 2026-12-09)')
    by_id = {sid: label for label, sid in picks}
    T.eq(by_id[86], 'Just Hit (86)', 'number after the name')
    T.eq(by_id[101], 'Holy Shield (101)', '101')
    T.eq(by_id[139], 'Wolf (139) (state only: no shapeshift from items)', 'wolf does not morph from an item')
    blob = bytes.fromhex('4a4d100080006400403ad616030200000080bf0000c458157269cc4ff67bf537f67bf51ff67bf567f7affbd5fd54ff53ff52ff88fe87fe62c0fe07')
    rec, _n = decode_item(blob, win.data)
    lines = [str(vanilla_stat_value(win.data, x['id'], x.get('param'), x['value'])) for x in rec['stats'] if x['id'] == 98]
    T.check(any('Just Hit' in l for l in lines) and any('Revive' in l for l in lines), f'the charm shows them: {lines}')


@T.test
def socketed_jewel_without_realm_bit_reads():
    """A tester's character did not open ("corpse items not found"): mock tools wrote socketed jewels without the
    realm bit before their stats, so the reader ran into the next item. Both readers retry a socketed item without
    the bit when only that read ends where the next item starts (dev kit, D2MOO)."""
    need()
    import mxl_format_fix as FF
    from mxl_creator import decode_item
    win = T.chartab()
    jewel = bytes.fromhex('4a4d10008000641800a0567607023c2b1a89310100005c1af399d44deaff')
    nxt = bytes.fromhex('4a4d10008000641800a0567607023c2b1a89310100005c1af30f511051baa0fe03')
    blob = jewel + nxt
    rec, n = decode_item(blob, win.data)
    T.eq(n, len(jewel), 'creator reader: the jewel ends where the next starts')
    T.eq([x['id'] for x in rec['stats']], [151, 76, 77], 'its stats')
    it, br = FF.parse_item(memoryview(blob), win.data)          # the host passes a memoryview
    T.eq(2 + (br.pos + 7) // 8, len(jewel), 'host reader too')
    rec2, n2 = decode_item(nxt, win.data)
    T.eq((n2, [x['id'] for x in rec2['stats']]), (len(nxt), [151, 135, 136, 93]), 'the last one in a list')


@T.test
def convert_keeps_all_resistances_on_a_charm():
    """Doc #4.5: a small charm from another community (prefix row "Crimson" of armor, suffix "of Strength" of rings,
    four 5% resists). Convert kept fire resist and removed the other three; it is the all-resistances prefix."""
    need()
    import mxl_legit
    import mxl_legit_convert as LC
    from mxl_creator import build_blob, decode_blob
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    v = mxl_legit._validator()
    from d2bt.legit import properties

    def row_of(table, name, pred):
        for (t, i), (_t, r) in v.affixes.items():
            if t == table and r.get('name') == name and pred(r):
                return i
        return None

    def codes(r):
        return {c for c, *_ in properties(r, 'mod{}code mod{}param mod{}min mod{}max', range(1, 4))}

    crimson = row_of('magicprefix', 'Crimson', lambda r: 'scha' not in r.values() and 'res-fire' in codes(r))
    strength = row_of('magicsuffix', 'of Strength', lambda r: 'scha' not in r.values() and 'str' in codes(r))
    T.check(crimson and strength, f'rows found: {crimson} {strength}')
    spec = cr.new_spec('magic', 'cm1 ')
    spec['ilvl'] = 40
    blob, _r = cr.build(spec)
    rec, kids = decode_blob(blob, win.data)
    rec['prefix'], rec['suffix'] = crimson, strength
    rec['stats'] = [{'id': 0, 'value': 2}] + [{'id': sid, 'value': 5} for sid in (39, 41, 43, 45)]
    old = build_blob(rec, kids, win.data, preserve_stat_order=True)
    T.check(mxl_legit.impossible(mxl_legit.check_item(old)), 'the charm is refused as it is')
    res = LC.convert(old, win.data)
    T.check(res.blob is not None, f'converted: {res.changes} / {[f.detail for f in res.remaining]}')
    T.eq(mxl_legit.impossible(mxl_legit.check_item(res.blob)), [], f'legit after: {res.changes}')
    stats = {s['id']: s['value'] for s in decode_blob(res.blob, win.data)[0]['stats']}
    T.eq([stats.get(sid) for sid in (39, 41, 43, 45)], [5, 5, 5, 5], f'all four resists kept: {res.changes}')
    T.eq(stats.get(0), 2, 'strength kept')



@T.test
def scepter_offers_holy_shield_as_a_rare_staff_mod():
    """Doc #2: Holy Shield was missing on Paladin scepters. Its weapon type (shield) only makes it rare: the game
    rerolls up to 6 times and keeps it when every reroll fails; the server accepts it."""
    need()
    import mxl_legit
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    v = mxl_legit._validator()
    hs = next(i for i, r in enumerate(v.rows('skills')) if (r.get('skill') or '').strip() == 'Holy Shield')
    spec = cr.new_spec('magic', 'scp ')
    spec['ilvl'] = 99
    spec['prefix'] = cr.affix_choices('magicprefix', 'scp ', 99)[0][0]
    names = {i: n for i, n, _m in cr.staffmod_choices(spec, any_level=True)}
    T.check(hs in names, f'Holy Shield offered: {sorted(names.values())}')
    T.check('rare' in names[hs], names[hs])
    spec['staffmods'] = [(hs, 3)]
    blob, _r = cr.build(spec)
    T.eq(mxl_legit.impossible(mxl_legit.check_item(blob)), [], 'the server accepts it')


@T.test
def create_here_puts_the_item_on_the_clicked_cell():
    """Doc #1: the new item's top-left is the inventory cell right-clicked (moved in when it would stick out)."""
    need()
    import mxl_char_gui
    win = T.chartab()
    for e in list(win.ch.inventory()):
        win.ch.items.remove(e)
    T.check(win.save('empty inventory'), 'inventory emptied')
    opened = []
    orig = mxl_char_gui.CreatorWindow
    mxl_char_gui.CreatorWindow = lambda app, **kw: opened.append(kw)
    try:
        win.create_here(cell=(6, 2))
    finally:
        mxl_char_gui.CreatorWindow = orig
    w = _open_creator(win, target=opened[0]['target'], target_label='x')
    spec = w.cr.new_spec('normal', 'hax ')
    w.spec = spec
    w.load_spec(spec)
    w.commit()
    T.pump(5)
    w.top.destroy()
    got = [(e.it['code'], e.it['x'], e.it['y']) for e in win.ch.inventory()]
    T.eq(got, [('hax ', 6, 1)], 'at the clicked cell (3 high: moved up one row to fit)')


@T.test
def convert_gives_a_rare_without_affixes_rows_for_its_stats():
    """Doc #4: rares from other communities carry stats and no affix ids ("rare item has no affix"). Convert used
    to drop every stat; it adds the rows that carry them, so the item keeps them."""
    need()
    import collections
    import mxl_legit
    import mxl_legit_convert as LC
    from mxl_creator import build_blob, decode_blob
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    spec = cr.new_spec('rare', 'rin ')
    spec['ilvl'] = 80
    names = cr.rare_name_choices('rin ')
    spec['rare_names'] = (names['rareprefix'][0][0], names['raresuffix'][0][0])
    spec['rare_prefixes'] = [cr.affix_choices('magicprefix', 'rin ', 80, rare=True)[0][0]]
    spec['rare_suffixes'] = [cr.affix_choices('magicsuffix', 'rin ', 80, rare=True)[0][0]]
    _pad_rare(cr, spec)
    cr.roll(spec, 'max')
    blob, _r = cr.build(spec)
    rec, kids = decode_blob(blob, win.data)
    stats = sorted((s['id'], s['value']) for s in rec['stats'])
    rec['rare_affixes'] = [None] * 6
    old = build_blob(rec, kids, win.data, preserve_stat_order=True)
    T.check(any(f.rule == 'affix-count' for f in mxl_legit.check_item(old)), 'no affix: refused')
    res = LC.convert(old, win.data)
    T.check(res.blob is not None, f'converted: {res.changes} / {[f.detail for f in res.remaining]}')
    T.eq(mxl_legit.impossible(mxl_legit.check_item(res.blob)), [], f'legit: {res.changes}')
    now = collections.Counter((s['id'], s['value']) for s in decode_blob(res.blob, win.data)[0]['stats'])
    T.check(not collections.Counter(stats) - now, f'stats kept (a rare keeps at least its own, may gain the rows to reach 3 affixes): {stats} / {sorted(now)}')


@T.test
def convert_fixes_runeword_charges_and_superior_variant():
    """Doc #4: a Heart of the Oak with charges 14/14 and 4/4 (60 and 25 in 1.14d), and runeword bases saved as
    superior variant 0, which the base cannot have."""
    need()
    import mxl_legit
    import mxl_legit_convert as LC
    from mxl_creator import build_blob, decode_blob
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    hoto = next(k for k, name, _r in cr.runewords() if name == 'Heart of the Oak')
    spec = cr.new_spec('runeword', 'fla ', hoto)
    spec['sockets'] = 4
    spec['ilvl'] = 99
    cr.roll(spec, 'max')
    blob, _r = cr.build(spec)
    T.eq(mxl_legit.impossible(mxl_legit.check_item(blob)), [], 'made legit')
    rec, kids = decode_blob(blob, win.data)
    for s in rec['stats_runeword']:
        if s['id'] == 204:
            s['value'] = 14 * 257                     # 14/14, as another editor wrote it
    old = build_blob(rec, kids, win.data, preserve_stat_order=True)
    T.check(mxl_legit.impossible(mxl_legit.check_item(old)), 'wrong charges refused')
    res = LC.convert(old, win.data)
    T.check(res.blob is not None, f'converted: {res.changes} / {[f.detail for f in res.remaining]}')
    T.eq(mxl_legit.impossible(mxl_legit.check_item(res.blob)), [], f'legit: {res.changes}')
    rec['quality'], rec['subquality'] = 'superior', 0
    for s in rec['stats_runeword']:
        if s['id'] == 204:
            s['value'] = 0
    sup = build_blob(rec, kids, win.data, preserve_stat_order=True)
    if any('superior variant cannot spawn' in f.detail for f in mxl_legit.check_item(sup)):
        res = LC.convert(sup, win.data)
        T.check(res.blob is not None, f'superior converted: {res.changes} / {[f.detail for f in res.remaining]}')
        T.eq(mxl_legit.impossible(mxl_legit.check_item(res.blob)), [], f'legit: {res.changes}')



@T.test
def convert_leaves_a_crafted_items_recipe_stats_alone():
    """The new Convert passes (rows that carry the item's own stats) must not take a crafted item's recipe stats
    for affix stats: an illegal affix row on a legit crafted item is replaced, no row is added for the recipe's
    stats and no stat goes or comes (a value may be clamped into the replacement row's range)."""
    need()
    import mxl_legit
    import mxl_legit_convert as LC
    from mxl_creator import build_blob, decode_blob
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    v = mxl_legit._validator()
    tried = 0
    why = []
    for code in ('rin ', 'amu ', 'vgl ', 'tbl '):
        if not cr.can_have_quality(code, 'crafted'):
            why.append((code, 'no crafted'))
            continue
        spec = cr.new_spec('crafted', code)
        spec['ilvl'] = 80
        crafts = cr.craft_choices(code)
        if not crafts:
            why.append((code, 'no recipe'))
            continue
        spec['craft'] = crafts[0][0]
        names = cr.rare_name_choices(code)
        spec['rare_names'] = (names['rareprefix'][0][0], names['raresuffix'][0][0])
        cr.reroll_crafted(spec)
        cr.roll(spec, 'max')
        try:
            blob, _r = cr.build(spec)
        except Exception as e:
            why.append((code, 'build', str(e)[:80]))
            continue
        if mxl_legit.impossible(mxl_legit.check_item(blob)):
            why.append((code, 'not legit', [f.detail for f in mxl_legit.impossible(mxl_legit.check_item(blob))][:3]))
            continue
        rec, kids = decode_blob(blob, win.data)
        k = next((i for i, a in enumerate(rec['rare_affixes']) if a), None)
        if k is None:
            why.append((code, 'no affix', rec['rare_affixes']))
            continue
        table = 'magicprefix' if k % 2 == 0 else 'magicsuffix'
        old_row = v.affixes[(table, rec['rare_affixes'][k])][1]
        from d2bt.itemgen import legal_affixes
        legal = {r['id'] for r in legal_affixes(v, code.strip(), 99, 8)['prefix' if k % 2 == 0 else 'suffix']}
        twin = next((i for (t, i), (_t, r) in v.affixes.items() if t == table and i not in legal
                     and LC._sig(v, r) == LC._sig(v, old_row)), None)
        if twin is None:
            why.append((code, 'no twin'))
            continue
        stats = sorted((s['id'], s.get('param') or 0, s['value']) for s in rec['stats'])
        rec['rare_affixes'][k] = twin
        bad = build_blob(rec, kids, win.data, preserve_stat_order=True)
        if not mxl_legit.impossible(mxl_legit.check_item(bad)):
            why.append((code, 'twin accepted'))
            continue
        tried += 1
        res = LC.convert(bad, win.data)
        T.check(res.blob is not None, f'{code}: converted {res.changes}')
        T.check(not any('added for its stats' in c for c in res.changes), f'{code}: nothing added: {res.changes}')
        T.eq(mxl_legit.impossible(mxl_legit.check_item(res.blob)), [], f'{code}: legit {res.changes}')
        T.eq(sorted((s['id'], s.get('param') or 0) for s in decode_blob(res.blob, win.data)[0]['stats']),
             [x[:2] for x in stats], f'{code}: the same stats (values may be clamped): {res.changes}')
    if not tried:
        T.skip(f'no crafted item with a replaceable affix row: {why}')


@T.test
def convert_renews_item_ids_socketed_items_share():
    """Doc #4: five Rainbow Facets in one Caduceus shared one item id (the server: duplicates). Convert is offered
    and gives every socketed item its own id."""
    need()
    import mxl_legit
    import mxl_legit_convert as LC
    from mxl_creator import build_blob, decode_blob
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    jspec = cr.new_spec('magic', 'jew ')
    jspec['ilvl'] = 80
    jspec['prefix'] = cr.affix_choices('magicprefix', 'jew ', 80)[0][0]
    cr.roll(jspec, 'max')
    jrec = decode_blob(cr.build(jspec)[0], win.data)[0]
    spec = cr.new_spec('normal', 'cap ')
    spec['ilvl'] = 80
    spec['sockets'] = 2
    rec, _kids = decode_blob(cr.build(spec)[0], win.data)
    T.check(rec.get('sockets') == 2, f'two sockets: {rec.get("sockets")}')
    import copy
    kids = [copy.deepcopy(jrec), copy.deepcopy(jrec)]
    for k in kids:
        k['id'] = 12345678
    rec['socketed_count'] = 2
    same = build_blob(rec, kids, win.data, preserve_stat_order=True)
    mxl_legit.set_enabled(True)
    try:
        T.check(LC.needs_conversion(same, win.data), 'Convert offered')
    finally:
        mxl_legit.set_enabled(False)
    res = LC.convert(same, win.data)
    T.check(res.blob is not None, f'converted: {res.changes}')
    r2, k2 = decode_blob(res.blob, win.data)
    ids = [r2['id']] + [k['id'] for k in k2]
    T.eq(len(set(ids)), len(ids), f'every record its own id: {ids}')
    T.eq(mxl_legit.impossible(mxl_legit.check_item(res.blob)), [], 'still legit')


@T.test
def legit_mode_refuses_a_second_annihilus():
    """Dev kit e5ae31d (carry1, Game.exe 0x55CA40): one Annihilus / Hellfire Torch / Gheed's Fortune carried, stash
    and cube included. In Legit Mode a save that adds a second copy is refused, the file stays as it was."""
    need()
    import mxl_legit
    from mxl_char import Character
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    row = next((k for k, label, _r in cr.uniques() if label.startswith('Annihilus')), None)
    if row is None:
        T.skip('no Annihilus row')
    spec = cr.new_spec('unique', None, row)
    blob, _r = cr.build(spec)
    T.eq(mxl_legit.impossible(mxl_legit.check_item(blob)), [], 'one Annihilus is legit')
    for e in [e for e in win.ch.items if e.it['code'] == 'cm1 ' and e.it['quality'] == 'unique']:
        win.ch.items.remove(e)
    for e in list(win.ch.inventory())[:4]:
        win.ch.items.remove(e)
    T.check(win.save('room'), 'room made')
    mxl_legit.set_enabled(True)
    try:
        spot = win.ch.free_inventory_spot(win.ch.data and __import__('mxl_save').blob_item(blob, win.data))
        win.ch.place(bytes(blob), ('inv',) + tuple(spot))
        T.check(win.save('first'), 'the first Annihilus is saved')
        on_disk = open(win.ch.path, 'rb').read()
        spot = win.ch.free_inventory_spot(__import__('mxl_save').blob_item(blob, win.data))
        win.ch.place(bytes(blob), ('inv',) + tuple(spot))
        import tkinter.messagebox as mb
        o = mb.showerror
        mb.showerror = lambda *a, **k: None
        try:
            T.check(not win.save('second'), 'a second Annihilus is refused')
        finally:
            mb.showerror = o
        T.eq(open(win.ch.path, 'rb').read(), on_disk, 'the file stays as it was')
        n = sum(1 for e in Character(win.ch.path, win.data).items if e.it['code'] == 'cm1 ' and e.it['quality'] == 'unique')
        T.eq(n, 1, 'one Annihilus in the saved character')
    finally:
        mxl_legit.set_enabled(False)


@T.test
def legit_mode_marks_a_second_annihilus_in_the_stash():
    """carry1 extras already in a save: the first Annihilus stays clean, the copy in the stash gets the red border
    (the stash grid drew no border at all before)."""
    need()
    import mxl_legit
    import mxl_vanilla_he as V
    from mxl_rc_menu import _creator_for
    from mxl_save import blob_item
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    win = T.chartab()
    cr = _creator_for(win)
    row = next((k for k, label, _r in cr.uniques() if label.startswith('Annihilus')), None)
    if row is None:
        T.skip('no Annihilus row')
    blob, _r = cr.build(cr.new_spec('unique', None, row))
    page = win.extra.get('containers')
    for e in [e for e in win.ch.items if e.it['code'] == 'cm1 ' and e.it['quality'] == 'unique']:
        win.ch.items.remove(e)
    for e in list(win.ch.inventory())[:2]:
        win.ch.items.remove(e)
    spot = win.ch.free_inventory_spot(blob_item(blob, win.data))
    win.ch.place(bytes(blob), ('inv',) + tuple(spot))
    where = page.free_spot('stash', bytes(blob))
    T.check(where is not None, 'room in the stash')
    win.ch.place(bytes(blob), where)
    T.check(win.save('two Annihilus (Legit Mode off)'), 'saved with Legit Mode off')
    mxl_legit.set_enabled(True)
    try:
        V.set_tab(win, 'inventory')
        win._show_inventory('stash')
        win.redraw()
        page.refresh()
        T.pump(5)
        T.eq(len(mxl_legit.carry1_extras(win.ch)), 1, 'one extra')
        T.check(page.canvases['stash'].find_withtag('illegit'), 'the stash copy has the red border')
        first = next(e for e in win.ch.items if e.it['code'] == 'cm1 ' and e.it['location'] == 0
                     and e.it.get('panel') == 1)
        T.check(not mxl_legit.entry_is_illegit(first.blob, mxl_legit.carry1_extras(win.ch)),
                'the first copy (inventory) stays clean')
    finally:
        mxl_legit.set_enabled(False)


@T.test
def crafted_items_stop_at_the_cube_output_level():
    """D2O server: "crafted item level 99 exceeds 98" (players' crafted amulet, gloves, ring made here). A craft's
    level is int(clvl * plvl / 100) + int(base ilvl * ilvl / 100) (CubeMain 50/50: 98 at most). The creator stops at
    98, Legit Mode flags more, Convert lowers it."""
    need()
    import mxl_legit
    import mxl_legit_convert as LC
    from mxl_creator import CreateError, build_blob, decode_blob
    from mxl_rc_menu import _creator_for
    if not mxl_legit.prepare():
        T.skip('stock tables unavailable')
    T.eq(mxl_legit.craft_ilvl_cap(), 98, 'the stock crafts: 49 + 49')
    win = T.chartab()
    cr = _creator_for(win)
    spec = cr.new_spec('crafted', 'amu ')
    T.eq(cr.max_ilvl(spec), 98, 'the creator offers up to 98')
    spec['craft'] = cr.craft_choices('amu ')[0][0]
    names = cr.rare_name_choices('amu ')
    spec['rare_names'] = (names['rareprefix'][0][0], names['raresuffix'][0][0])
    spec['ilvl'] = 99
    try:
        cr.build(spec)
        T.check(False, 'item level 99 is refused for a craft')
    except CreateError:
        pass
    spec['ilvl'] = 98
    cr.reroll_crafted(spec)
    cr.roll(spec, 'max')
    blob, _r = cr.build(spec)
    T.eq(mxl_legit.impossible(mxl_legit.check_item(blob)), [], 'a craft at 98 is legit')
    rec, kids = decode_blob(blob, win.data)
    rec['ilvl'] = 99
    bad = build_blob(rec, kids, win.data, preserve_stat_order=True)
    found = [f.detail for f in mxl_legit.impossible(mxl_legit.check_item(bad))]
    T.check(any(x.startswith('crafted item level 99 exceeds 98') for x in found), f'Legit flags 99: {found}')
    res = LC.convert(bad, win.data)
    T.check(res.blob is not None and 'item level 99 -> 98' in res.changes, f'Convert: {res.changes}')
    T.eq(decode_blob(res.blob, win.data)[0]['ilvl'], 98, 'lowered to 98')
    T.eq(mxl_legit.impossible(mxl_legit.check_item(res.blob)), [], 'legit after Convert')

T.main(globals())
