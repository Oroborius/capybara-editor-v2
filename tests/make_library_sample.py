"""Build a disposable Median XL save pair for the Library and Bit editor tests."""
import argparse
import os
from pathlib import Path
import sys

import capytest as T


def runeword(creator):
    for row, _name, _entry in creator.runewords():
        runes = creator.data.runewords[row][1]
        if len(runes) < 2:
            continue
        for base in creator.runeword_bases(row):
            if creator.max_sockets(base.code, 99) >= len(runes):
                spec = creator.new_spec('runeword', base.code, row)
                spec.update(ilvl=99, sockets=len(runes))
                creator.roll(spec, 'max')
                return bytes(creator.build(spec)[0])
    raise ValueError('The game tables have no buildable socketed runeword')


def make_sample(appdir, user, source, destination):
    os.environ['MXL_USER_DIR'] = str(user.resolve())
    sys.path.insert(0, str(appdir / 'opt' / 'capybara'))
    from mxl_char import SLOTS, item_bodylocs
    from mxl_creator import Creator
    from mxl_data import Data
    import mxl_format_fix
    import mxl_newchar
    import mxl_save

    mxl_format_fix.install()
    data = Data(str(user / 'data'))
    creator = Creator(data)
    original = min(source.glob('*.stash'), default=None)
    if original is None:
        raise ValueError('The fixture save folder has no stash file')
    original_bytes = mxl_save.read_file(str(original))
    items = mxl_save.parse_stash(str(original), data)

    stash_items = [item for item in items if item['page'] == 0][:12]
    if len(stash_items) < 12:
        raise ValueError('The first stash page needs at least 12 items')
    pages = mxl_save.stash_blobs(original_bytes, stash_items)
    base = next(b for b in creator.bases()
                if SLOTS[3] in item_bodylocs(data, b.code) and creator.honorific_stats(b.code)
                and all(creator.rare_name_choices(b.code).values()))
    names = creator.rare_name_choices(base.code)
    spec = creator.new_spec('tempered', base.code)
    spec.update(ilvl=99, rare_names=(names['rareprefix'][0][0], names['raresuffix'][0][0]),
                extra=creator.honorific_stats(base.code))
    armor = bytes(creator.build(spec)[0])
    _, char = mxl_newchar.build(data, 'LibraryTest', 0, 99, median=True, unlocked=True)
    char.place(armor, ('slot', 3))
    raw = char.build()
    mxl_newchar.check(raw, data)

    destination.mkdir()
    (destination / 'LibraryTest.d2s').write_bytes(raw)
    stash = str(destination / 'LibraryTest.stash')
    Path(stash).write_bytes(mxl_save.build_stash(original_bytes[:8], pages))
    for blob in (armor, runeword(creator)):
        items = mxl_save.parse_stash(stash, data)
        spot = mxl_save.free_spot(items, mxl_save.blob_item(blob, data), data, [0])
        if spot is None:
            raise ValueError('The first stash page needs room for the generated items')
        mxl_save.edit_stash(stash, data, insert=[(*spot, blob)], backup=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('user', type=Path, help='fixture user folder with extracted Median XL tables')
    parser.add_argument('source', type=Path, help='fixture save folder with a populated Median XL stash')
    parser.add_argument('destination', type=Path, help='new directory for the generated save pair')
    parser.add_argument('--appdir', type=Path, default=Path(T.REPO) / 'dist' / 'linux' / 'AppDir')
    args = parser.parse_args()
    for folder in (args.user, args.source, args.destination):
        T.guard(str(folder))
    make_sample(args.appdir, args.user, args.source, args.destination)


if __name__ == '__main__':
    main()
