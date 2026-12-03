"""Item Editor on a runeword with a free socket: a socketable put in (Insert copied / add_filler) has no 'index' yet;
the options pane listed it with x['index'] and raised KeyError on every redraw (Unrestricted toggle, base, ...), so
the editor stopped updating ("freezes up") until closed."""
import os
import shutil
from pathlib import Path

import capytest as T

MODE = 'gui'
RESET = True
G = T.G
REPO = Path(T.REPO)
GAME = Path(os.environ.get('MXL_TEST_VANILLA_GAME') or REPO / '.cache/ingame/game')
SOURCE = REPO / '.cache/samples/vanilla'
SAVES = Path(T.guard(os.path.join(T.tmp(), 'rw103-saves')))
AVAILABLE = (GAME / 'd2data.mpq').is_file() and (SOURCE / 'complex.d2s').is_file()
SAVES.mkdir(exist_ok=True)
if AVAILABLE:
    shutil.copy2(SOURCE / 'complex.d2s', SAVES)
ENV = {'MXL_GAME': 'vanilla', 'MXL_GAME_DIR': str(GAME), 'MXL_SAVE_DIR': str(SAVES)}


@T.test
def runeword_editor_redraws_after_inserting_a_socketable():
    if not AVAILABLE:
        T.skip('no 1.14d game data or sample character')
    import mxl_char as MC
    import mxl_creator_gui as CG
    import mxl_save
    import mxl_tabs
    from mxl_creator import Creator
    d = G.app.data
    cr = Creator(d)
    T.chartab()
    del G.boxes[:]                                     # the app's start without a stash file
    inv = G.app.inventory
    row = next(r for r, n, _ in cr.runewords() if n == 'Bramble')
    spec = cr.new_spec('runeword', cr.runeword_bases(row)[0].code, row)
    spec['sockets'] = len(d.runewords[row][1])
    spec['ilvl'] = 99
    df = type('D', (), {})()
    df.cr, df.data = cr, d
    CG.CreatorWindow.prepare_defaults(df, spec)
    cr.roll(spec, 'max')
    blob = cr.build(dict(spec))[0]
    ch = MC.Character(G.app.character_file(), d)
    for x in [x for x in ch.entries(False) if x.it['location'] == 0 and x.it.get('panel') == 1 and x.it['code'] != 'box ']:
        ch.remove(x)
    spot = ch.free_inventory_spot(mxl_save.blob_item(blob, d))
    ch.place(blob, ('inv', spot[0], spot[1]), False)
    ch.save(backup=False)
    inv.merc.set(False)
    inv.refresh(force=True)
    T.pump(6)
    e = next(x for x in inv.ch.entries(False) if x.it['location'] == 0 and (x.it['x'], x.it['y']) == tuple(spot[:2])
             and x.it['code'] != 'box ')
    inv.selected, inv.sel_merc = e, False
    inv.edit()
    T.pump(10)
    w = mxl_tabs.built_owner('Creator')
    T.check(w is not None and w.spec is not None and w.spec['quality'] == 'runeword', 'editor opened on the runeword')
    w.set_field('sockets', w.spec['sockets'] + 1)          # a free socket
    gem = [c for c, _n in cr.sockets_fillers()][0]
    cr.add_filler(w.spec, bytes(cr.build(cr.new_spec('normal', gem))[0]))
    for unr in (True, False):                          # the options pane redraws in both modes
        w.unrestricted.set(unr)
        w.set_unrestricted()
        T.pump(4)
    T.eq(len(w.filler_rows()), 1, 'the inserted socketable is listed')


T.main(globals())
