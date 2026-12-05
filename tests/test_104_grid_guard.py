"""No save keeps an item hanging off its grid (x + w > cols or y + h > rows) or lying on another item: the game
drops such an item at join and a big one (a 2x3 shield at inventory column 10, row 4 of 10 x 4) is lost.
Character.grid_problems finds them, fix_grid moves each to the nearest free cell of its grid (else inventory /
cube / stash) and save() runs it first. Median (15 x 10) and vanilla 1.14d (10 x 4) variants, on copies only."""
import glob
import os
import shutil

import capytest as T

MODE = 'engine'
NEEDS = ()
VARIANTS = {'median': {}, 'vanilla': {'CAPY93_VANILLA': '1'}}
VANILLA = bool(os.environ.get('CAPY93_VANILLA'))


def _engine():
    if VANILLA:
        import test_93_data_limits as L
        return L.engine()
    return T.engine()


def _char():
    E = _engine()
    import mxl_char as MC
    if VANILLA:
        import mxl_vanilla_pages                 # the window installs it: cube / stash grids of the file
        MC.PANEL_SIZE = mxl_vanilla_pages.panel_size
        src = os.path.join(T.REPO, '.cache', 'samples', 'vanilla', 'complex.d2s')
        if not os.path.isfile(src):
            T.skip('no vanilla sample')
    else:
        src = next(iter(sorted(glob.glob(os.path.join(os.environ['MXL_SAVE_DIR'], '*.d2s')))), None)
        if src is None:
            T.skip('no Median sample')
    dst = T.guard(os.path.join(T.tmp(), 'grid104', os.path.basename(src)), 'grid test copy')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    return E, MC, MC.Character(dst, E.data)


def _push_off(MC, ch):
    """The widest inventory item (or any inventory item) moved so it hangs off the right / bottom edge."""
    inv = ch.inventory()
    if not inv:
        T.skip('no inventory item in the sample')
    e = max(inv, key=lambda x: ch.data.base(x.it['code']).size[0] * 10 + ch.data.base(x.it['code']).size[1])
    w, h = ch.data.base(e.it['code']).size
    x, y = MC.INV_W - w + 1, MC.INV_H - h + 1 if h > 1 else MC.INV_H - 1
    e.blob = e.moved(ch.data, location=MC.LOC_STORED, equipped=0, x=x, y=y, panel=MC.PANEL_INVENTORY)
    e.it = MC.blob_item(e.blob, ch.data)
    T.eq((e.it['x'], e.it['y']), (x, y), 'item written off the grid for the test')
    return e


@T.test
def an_off_grid_item_is_found():
    _E, MC, ch = _char()
    T.eq(ch.grid_problems(), [], 'the sample is clean')
    e = _push_off(MC, ch)
    bad = ch.grid_problems()
    T.eq([b[0] for b in bad], [e], 'the moved item is reported')
    T.check('grid' in bad[0][1], bad[0][1])


@T.test
def save_moves_it_back_inside():
    _E, MC, ch = _char()
    e = _push_off(MC, ch)
    name = e.it['name']
    ch.save(backup=False)
    T.check(ch.grid_fixes and name in ch.grid_fixes[0], f'save reports the move: {ch.grid_fixes}')
    back = MC.Character(ch.path, ch.data)
    T.eq(back.grid_problems(), [], 'the written file has nothing off its grid')
    T.eq(len(back.items), len(ch.items), 'no item lost')
    for it in (b.it for b in back.inventory()):
        w, h = back.data.base(it['code']).size
        T.check(it['x'] + w <= MC.INV_W and it['y'] + h <= MC.INV_H, f"{it['name']} inside {MC.INV_W}x{MC.INV_H}")


@T.test
def an_item_on_another_is_moved_off_it():
    _E, MC, ch = _char()
    inv = ch.inventory()
    if len(inv) < 2:
        T.skip('fewer than two inventory items')
    a, b = inv[0], inv[1]
    b.blob = b.moved(ch.data, location=MC.LOC_STORED, equipped=0, x=a.it['x'], y=a.it['y'],
                     panel=MC.PANEL_INVENTORY)
    b.it = MC.blob_item(b.blob, ch.data)
    T.eq([x[0] for x in ch.grid_problems()], [b], 'the item lying on another is reported')
    moved = ch.fix_grid()
    T.eq(len(moved), 1, 'one item moved')
    T.eq(ch.grid_problems(), [], 'nothing left on another item')


@T.test
def no_free_place_refuses_the_save():
    _E, MC, ch = _char()
    e = _push_off(MC, ch)
    real = ch._free_spot
    ch._free_spot = lambda *a, **k: None          # every grid full
    try:
        before = open(ch.path, 'rb').read()
        try:
            ch.save(backup=False)
            T.check(False, 'save refused')
        except MC.CharError as err:
            T.check('no free place' in str(err), str(err))
        T.eq(open(ch.path, 'rb').read(), before, 'file unchanged')
    finally:
        ch._free_spot = real
    T.check(e in [b[0] for b in ch.grid_problems()], 'item still flagged')


@T.test
def a_copy_keeps_nothing_off_its_grid():
    _E, MC, ch = _char()
    _push_off(MC, ch)
    ch.save(backup=False)                         # (moves it back) - write an off-grid file by hand instead:
    e = _push_off(MC, ch)
    content = ch.build()
    with open(ch.path, 'wb') as f:
        f.write(content)
    MC.copy_character(ch.path, 'Gridcopy', ch.data)
    dst = os.path.join(os.path.dirname(ch.path), 'Gridcopy.d2s')
    try:
        T.eq(MC.Character(dst, ch.data).grid_problems(), [], 'the copy has nothing off its grid')
        T.check(MC.Character(ch.path, ch.data).grid_problems(), 'the original file is left as it was')
    finally:
        os.remove(dst)
    _ = e


@T.test
def a_belt_item_past_the_worn_belt_is_moved():
    if not VANILLA:
        T.skip('belt rows are read in folder profiles only')
    _E, MC, ch = _char()
    cells = ch._belt_cells()
    T.check(cells in (4, 8, 12, 16), f'belt slots {cells}')
    belt = [e for e in ch.items if e.it['location'] == MC.LOC_BELT]
    if not belt:
        T.skip('no belt item in the sample')
    if cells >= 16:                               # a 4-row belt worn: test as with a 1-row one, one potion
        cells = 4
        ch._belt_cells = lambda: 4
        for other in belt[1:]:
            ch.items.remove(other)
    e = belt[0]
    e.blob = e.moved(ch.data, location=MC.LOC_BELT, equipped=0, x=cells, y=0, panel=0)
    e.it = MC.blob_item(e.blob, ch.data)
    T.eq([b[0] for b in ch.grid_problems()], [e], 'the potion past the belt is reported')
    ch.save(backup=False)
    T.check(ch.grid_fixes, f'moved: {ch.grid_fixes}')
    T.eq(ch.grid_problems(), [], 'saved inside')


T.main(globals())
