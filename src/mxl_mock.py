"""Mock Mode engine: analyzer and generator of Diablo II "mock pi" / "funky pi" PvP characters (vanilla LoD
1.10-1.14d, d2s version 96). No GUI here (see mxl_mock_gui.py); everything is testable without a window.

Knowledge: docs/review/mock-pi.md (sections 2, 3, 6, 8, 9) and the user's own rules in
docs/review/mock-pi-user-notes.md (authoritative). The band / mana rule follows our research script
docs/review/mock-pi-data/bands.py: mana = (base + sum(+mana) + 20 Sigon's full-set bonus) x (100 + sum(mana%)) / 100,
item Energy not counted, the inactive weapon pair left out, charms only from the inventory.

Parts:
- a vanilla item codec (encode_item / decode_item) that writes stat lines in the given order without merging
  (the creator's encoder merges and sorts lines, which mock items must not do);
- model_from_character(ch) + analyze(model): computed values with good / warn / bad checks;
- PRESETS, plan(...) (integer solvers for mana, life, regen, damage; aura source plan) and generate(...) -> bytes;
- write_new(raw, folder, name): a NEW .d2s with a non-colliding name (exclusive create, never overwrites).
"""
import math
import os
import random
import struct
from fractions import Fraction
import copy
from functools import lru_cache

ROLL = 8388607                      # 2^23 - 1: the signed 32-bit fixed-point (8 fraction bits) roll point
PVP = Fraction(17, 100)             # PvP damage penalty
DMG_CAP_PVP = Fraction(ROLL) * PVP / 2      # (8388607 * PvP penalty) / 2 = 713031.6 (after 50% DR)
SET_BONUS = 20                      # Sigon's Complete Steel full-set bonus: +20 mana (sets.txt)
SIGON_SET_IDS = tuple(range(35, 41))
INT_MIN = -(1 << 31)
FILE_LIMIT = 8192

# aura skill ids; the highest id on an item is that item's active source
PRAYER, HOLY_FIRE, THORNS, HOLY_FREEZE, HOLY_SHOCK, MEDITATION = 99, 102, 103, 114, 118, 120
CONVICTION, SALVATION, SANCTUARY, BARBS, OAK = 123, 125, 119, 296, 298
AURA_NAMES = {PRAYER: 'Prayer', HOLY_FIRE: 'Holy Fire', THORNS: 'Thorns', HOLY_FREEZE: 'Holy Freeze',
              HOLY_SHOCK: 'Holy Shock', MEDITATION: 'Meditation', CONVICTION: 'Conviction', SALVATION: 'Salvation',
              SANCTUARY: 'Sanctuary', BARBS: 'Barbs Aura', OAK: 'Oak Sage Aura', 98: 'Might', 100: 'Resist Fire',
              101: 'Defiance', 104: 'Cleansing', 105: 'Resist Cold', 108: 'Blessed Aim', 109: 'Concentration',
              110: 'Resist Lightning', 113: 'Vigor', 115: 'Fanaticism', 122: 'Redemption', 124: 'Resist All'}
# stacking auras: all levels add up and ONE aura launches (S6, doc 8.4); the others launch one source per item
STACKING = {THORNS, MEDITATION, BARBS, OAK}

SMITE, STUN, DELIRIUM, BATTLE_ORDERS = 97, 139, 350, 149
NV_JUST_HIT, NV_HOLY_SHIELD = 86, 101    # NV states of a reference funky (stat 98)
DOPPLEZON = 63                      # NV state Dopplezon: item stat 98 (state), param 63, value 1 (reference clone-05)
SOR_FIRST_SKILL = 36                # Sorceress class skills 36..65 (30 bytes of the 'if' section)
TELEKINESIS, WARMTH, ENERGY_SHIELD = 43, 37, 58
CLASS_FIRST_SKILL = (6, 36, 66, 96, 126, 221, 251)
CLASSES = ('Amazon', 'Sorceress', 'Necromancer', 'Paladin', 'Barbarian', 'Druid', 'Assassin')
CHARMS = ('cm1 ', 'cm2 ', 'cm3 ')
# shield base damage used by Smite (armor.txt mindam / maxdam; vanilla 1.10-1.14d)
SHIELD_DMG = {'buc ': (1, 3), 'sml ': (2, 3), 'lrg ': (2, 4), 'kit ': (2, 5), 'tow ': (1, 5), 'gts ': (2, 6),
              'bsh ': (3, 6), 'spk ': (5, 9), 'xuc ': (8, 12), 'xml ': (7, 14), 'xrg ': (11, 15), 'xit ': (15, 24),
              'xow ': (10, 17), 'xts ': (12, 16), 'xsh ': (14, 20), 'xpk ': (18, 35), 'pa1 ': (2, 6), 'pa2 ': (2, 8),
              'pa3 ': (3, 9), 'pa4 ': (4, 10), 'pa5 ': (4, 12), 'uuc ': (16, 30), 'uml ': (17, 29), 'urg ': (14, 32),
              'uit ': (12, 34), 'uow ': (18, 28), 'uts ': (11, 35), 'ush ': (24, 38), 'upk ': (26, 40),
              'pa6 ': (12, 16), 'pa7 ': (15, 20), 'pa8 ': (18, 24), 'pa9 ': (20, 28), 'paa ': (24, 32),
              'pab ': (22, 70), 'pac ': (35, 58), 'pad ': (10, 82), 'pae ': (46, 46), 'paf ': (5, 87)}
SHIELD_DEFAULT = 'tow '              # the plan's shield base (Sigon's Guard's own base); the form may pick another
_SHIELD_TAB = {}                     # data folder -> {code: dict(min, max, cls, field, row)} (armor.bin shields)
_SHIELD_NAMES = {}                   # code -> item name, filled by shield_choices(data=...)


def _data_folder():
    """The selected game folder's extracted tables (the vanilla profile), or None (Median / none: fallback)."""
    try:
        import mxl_profile
        st = mxl_profile.active()
        if st and st.get('data_dir'):
            return st['data_dir']
    except Exception:
        pass
    return None                      # Median XL / no folder profile: never its tables (SHIELD_DMG fallback)


def _bin_rows(folder, name):
    with open(os.path.join(folder, name + '.bin'), 'rb') as f:
        b = f.read()
    n = struct.unpack_from('<I', b)[0]
    rs = (len(b) - 4) // n
    return [b[4 + i * rs:4 + (i + 1) * rs] for i in range(n)]


@lru_cache(maxsize=8)
def _armor_minimums(folder):
    """Base minimum defense by four-character item code from 1.14d armor.bin."""
    try:
        return {row[128:132].decode('latin1'): struct.unpack_from('<i', row, 0xCC)[0]
                for row in _bin_rows(folder, 'armor')}
    except (OSError, ZeroDivisionError, struct.error) as exc:
        raise PlanError('The selected Diablo II folder’s armor table could not be read') from exc


def shield_table(folder=None):
    """{code: dict(min, max, cls, field, row)} of every shield base in the folder's armor.bin (its item type, or a
    type it is equivalent to, is 'shld'): Smite's min / max damage (mindam 0xFE, maxdam 0xFF), the class that may
    use it (itemtypes class 0x21 along the Equiv chain; None = any class) and the socket field the save keeps
    (gemsockets 0x138, at most the type's MaxSock40: the items are item level 90). {} without tables."""
    folder = folder or _data_folder()
    if not folder:
        return {}
    if folder in _SHIELD_TAB:
        return _SHIELD_TAB[folder]
    out = {}
    try:
        types = _bin_rows(folder, 'itemtypes')
        codes = [r[0:4].decode('latin1') for r in types]

        def chain(t, seen=()):
            if not 0 <= t < len(types) or t in seen:
                return []
            r = types[t]
            out_ = [t]
            for e in struct.unpack_from('<2h', r, 4):
                out_ += chain(e, seen + (t,))
            return out_
        for i, r in enumerate(_bin_rows(folder, 'armor')):
            t = struct.unpack_from('<h', r, 0x11E)[0]
            ch = chain(t)
            if 'shld' not in (codes[x] for x in ch):
                continue
            cls = next((types[x][0x21] for x in ch if types[x][0x21] < len(CLASSES)), None)
            code = r[128:132].decode('latin1')
            out.setdefault(code, dict(min=r[0xFE], max=r[0xFF], cls=cls, row=i,
                                      field=min(r[0x138], types[t][0x1C] if 0 <= t < len(types) else r[0x138])))
    except (OSError, ValueError, ZeroDivisionError, IndexError, struct.error):
        out = {}
    _SHIELD_TAB[folder] = out
    return out


def shield_dmg(code):
    """Smite's (min, max) shield damage of a base: the game tables, else the vanilla 1.10-1.14d SHIELD_DMG."""
    s = shield_table().get(code)
    return (s['min'], s['max']) if s else SHIELD_DMG.get(code)


def is_shield(code):
    return code in shield_table() or code in SHIELD_DMG


def shield_bases(cls=1):
    """[(code, min, max)] of the shields a class may use (Smite needs one), in the table's order."""
    tab = shield_table()
    if tab:
        return [(c, s['min'], s['max']) for c, s in sorted(tab.items(), key=lambda x: x[1]['row'])
                if s['cls'] is None or s['cls'] == cls]
    return [(c, a, b) for c, (a, b) in SHIELD_DMG.items() if cls == 3 or not c.startswith('pa')]


def shield_label(code):
    a, b = shield_dmg(code) or (0, 0)
    name = _SHIELD_NAMES.get(code)
    return f"{code.strip()} {a}-{b}" + (f" {name}" if name else '')


def shield_choices(cls=1, data=None):
    """Form labels 'tow 1-5 Tower Shield' of the shields the class may use (names from the editor's tables)."""
    if data is not None:
        for c, _a, _b in shield_bases(cls):
            try:
                _SHIELD_NAMES[c] = data.base(c).name
            except Exception:
                pass
    return tuple(shield_label(c) for c, _a, _b in shield_bases(cls))


def shield_code(label):
    """The base code of a form label (its first word), e.g. 'tow 1-5 Tower Shield' -> 'tow '."""
    w = str(label or '').split()
    return (w[0][:4].ljust(4)) if w else SHIELD_DEFAULT


WEAPON_DEFAULT, ARMOR_DEFAULT = 'crs ', 'gth '      # the plan's weapon / body armor bases; the form may pick another
_GEAR_TAB = {}                       # (data folder, kind) -> {code: dict(cls, field, row, str, dex)}


def _gear_chain(types, t, seen=()):
    if not 0 <= t < len(types) or t in seen:
        return []
    out = [t]
    for e in struct.unpack_from('<2h', types[t], 4):
        out += _gear_chain(types, e, seen + (t,))
    return out


def gear_table(kind, folder=None):
    """{code: dict(cls, field, row, str, dex, stack)} of the bases the generator can put on slot 4 ('weapon': one-handed
    melee and throwing weapons, spawnable; stack = the full stack of a throwing one, else None) or body armor ('armor': item type tors, spawnable) from the folder's tables: the
    class that may use it (itemtypes class along the Equiv chain; None = any), the socket field the save keeps
    (gemsockets 0x138, at most the type's MaxSock40) and the strength / dexterity requirements. {} without tables."""
    folder = folder or _data_folder()
    if not folder:
        return {}
    if (folder, kind) in _GEAR_TAB:
        return _GEAR_TAB[folder, kind]
    out = {}
    try:
        types = _bin_rows(folder, 'itemtypes')
        codes = [r[0:4].decode('latin1').strip() for r in types]
        for i, r in enumerate(_bin_rows(folder, 'weapons' if kind == 'weapon' else 'armor')):
            t = struct.unpack_from('<h', r, 0x11E)[0]
            names = {codes[x] for x in _gear_chain(types, t)}
            if kind == 'weapon':
                # throwing knives / axes and javelins are one-handed melee weapons too (throwing potions are not)
                ok = 'weap' in names and not names & {'miss', 'shld'} and not r[0x11C] \
                    and ('thro' not in names or 'mele' in names)
            else:
                ok = 'tors' in names
            if not ok or not r[0x133]:
                continue
            cls = next((types[x][0x21] for x in _gear_chain(types, t) if types[x][0x21] < len(CLASSES)), None)
            code = r[128:132].decode('latin1')
            out.setdefault(code, dict(cls=cls, row=i, str=struct.unpack_from('<H', r, 0x10A)[0],
                                      dex=struct.unpack_from('<H', r, 0x10C)[0],
                                      stack=min(struct.unpack_from('<I', r, 0xE8)[0], 511) if r[0x132] else None,
                                      field=min(r[0x138], types[t][0x1C] if 0 <= t < len(types) else r[0x138])))
    except (OSError, ValueError, ZeroDivisionError, IndexError, struct.error):
        out = {}
    _GEAR_TAB[folder, kind] = out
    return out


def gear_bases(kind, cls=1):
    """[code] of the weapon / body armor bases a class may use, in the table's order."""
    return [c for c, g in sorted(gear_table(kind).items(), key=lambda x: x[1]['row'])
            if g['cls'] is None or g['cls'] == cls]


def gear_label(kind, code):
    name = _SHIELD_NAMES.get(code)
    return code.strip() + (f' {name}' if name else '')


def gear_choices(kind, cls=1, data=None):
    """Form labels 'crs Crystal Sword' of the bases of that kind the class may use (just the default without tables)."""
    default = WEAPON_DEFAULT if kind == 'weapon' else ARMOR_DEFAULT
    codes = gear_bases(kind, cls) or [default]
    if data is not None:
        for c in codes:
            try:
                _SHIELD_NAMES[c] = data.base(c).name
            except Exception:
                pass
    return tuple(gear_label(kind, c) for c in codes)


def weapon_choices(cls=1, data=None):
    return gear_choices('weapon', cls, data)


def armor_choices(cls=1, data=None):
    return gear_choices('armor', cls, data)


def is_gear_base(code):
    return code in gear_table('weapon') or code in gear_table('armor')
# user (2026-11-20): the smite cap is 8388607 before any penalty / reduction; one point over rolls over and deals 1
# (as bad as no damage), so the analyzer scores > 8388607 BAD. The in-game rounding is unverified (Equilibrium's
# clone notes: 713029.5 PvP is ~113 PvM under our formula), so the generator aims SMITE_SLACK under the cap.
SMITE_SLACK = 100
SMITE_TARGET = ROLL - SMITE_SLACK

# vanilla 1.10-1.14d item save widths (ItemStatCost: save bits, save add, save param bits) of the stats the
# generator writes; the decoder takes the profile's own table (any stat)
VANILLA_ISC = {0: (8, 32, 0), 1: (7, 32, 0), 2: (7, 32, 0), 3: (7, 32, 0), 7: (9, 32, 0), 9: (8, 32, 0),
               21: (6, 0, 0), 22: (7, 0, 0), 27: (8, 0, 0), 34: (6, 0, 0), 36: (8, 0, 0), 39: (8, 50, 0),
               41: (8, 50, 0), 43: (8, 50, 0), 45: (8, 50, 0), 74: (6, 30, 0), 76: (6, 10, 0), 77: (6, 10, 0), 93: (7, 20, 0),
               97: (6, 0, 9), 98: (1, 0, 8), 99: (7, 20, 0), 107: (3, 0, 9), 111: (9, 20, 0), 114: (6, 0, 0),
               135: (7, 0, 0), 136: (7, 0, 0), 142: (7, 0, 0), 144: (7, 0, 0), 148: (7, 0, 0), 151: (5, 0, 9),
               194: (4, 0, 0), 195: (7, 0, 16), 198: (7, 0, 16), 220: (6, 0, 0), 230: (6, 0, 0), 231: (6, 0, 0),
               232: (6, 0, 0), 233: (6, 0, 0), 234: (6, 0, 0), 235: (6, 0, 0), 236: (6, 0, 0),
               288: (22, 0, 0), 289: (22, 0, 0), 290: (22, 0, 0), 329: (9, 50, 0),
               330: (9, 50, 0), 331: (9, 50, 0),
               # the clones' other categories (vanilla ItemStatCost widths, read from the 1.14d tables)
               35: (6, 0, 0), 40: (5, 0, 0), 42: (5, 0, 0), 44: (5, 0, 0), 46: (5, 0, 0), 67: (7, 30, 0), 68: (7, 30, 0),
               96: (7, 20, 0), 99: (7, 20, 0), 105: (7, 20, 0), 109: (9, 0, 0), 115: (1, 0, 0), 116: (7, 0, 0),
               141: (7, 0, 0), 143: (7, 0, 0), 145: (7, 0, 0), 146: (7, 0, 0), 149: (7, 0, 0), 153: (1, 0, 0),
               238: (5, 0, 0), 333: (8, 0, 0), 334: (8, 0, 0), 335: (8, 0, 0), 338: (7, 0, 0), 339: (7, 0, 0),
               340: (7, 0, 0)}
LINE_CAP = 30                       # user: at most 30 lines per stat list (magic, each set list, runeword list)
GROUPS = {17: (18,), 48: (49,), 50: (51,), 52: (53,), 54: (55, 56), 57: (58, 59)}   # written as one line
PER_LEVEL = {216, 217, 220, 221, 222, 223, 224, 230, 231, 232, 233, 234, 235, 236, 238}   # value x clvl / 8


def line_max(sid):
    bits, add, _ = VANILLA_ISC[sid]
    return (1 << bits) - 1 - add


def line_min(sid):
    return -VANILLA_ISC[sid][1]


def line_bits(sid):
    bits, _, par = VANILLA_ISC[sid]
    return 9 + par + bits


# ============================================================================================ bit I/O
class BitWriter:
    def __init__(self):
        self.v = 0
        self.n = 0

    def write(self, n, x):
        if n <= 0:
            return
        if not 0 <= x < (1 << n):
            raise ValueError(f'{x} does not fit in {n} bits')
        self.v |= x << self.n
        self.n += n

    def align(self, pad=0):
        k = (-self.n) % 8
        self.write(k, pad & ((1 << k) - 1))

    def bytes(self):
        return self.v.to_bytes((self.n + 7) // 8, 'little')


class BitReader:
    def __init__(self, b, pos=0):
        self.v = int.from_bytes(b, 'little')
        self.pos = pos
        self.n = len(b) * 8

    def read(self, n):
        if self.pos + n > self.n:
            raise ValueError('read past the end')
        r = (self.v >> self.pos) & ((1 << n) - 1)
        self.pos += n
        return r

    def align(self):
        k = (-self.pos) % 8
        return self.read(k) if k else 0


# ============================================================================================ item codec
FLAG_IDENTIFIED, FLAG_SOCKETED, FLAG_EAR = 0x10, 0x800, 0x10000
FLAG_SIMPLE, FLAG_ETHEREAL, FLAG_PERSONALIZED, FLAG_RUNEWORD = 0x200000, 0x400000, 0x1000000, 0x4000000
FLAG_ALWAYS = 0x800000              # set on every item of the samples
ITEM_VERSION = 100                  # the reference mocks' item version field (10 bits)
DEFENSE_SAVE_ADD = 10               # vanilla ItemStatCost armorclass save offset


class CodecError(Exception):
    pass


def isc_from_data(data):
    """Width lookup (save bits, save add, save param bits) from the editor's tables (data.isc)."""
    def get(sid):
        c = data.isc[sid]
        return c['bits'], c['add'], c['param'] or 0
    return get


def base_from_data(data):
    """Item kind lookup: code -> (kind 'armor' / 'weapons' / 'misc', stackable)."""
    def get(code):
        b = data.base(code)
        return b.kind, b.stack_max is not None
    return get


def _vanilla_isc(sid):
    return VANILLA_ISC[sid]


_KIND = {'ghm ': 'armor', 'gth ': 'armor', 'hgl ': 'armor', 'hbt ': 'armor', 'hbl ': 'armor', 'tow ': 'armor',
         'amu ': 'misc', 'rin ': 'misc', 'jew ': 'misc', 'cm1 ': 'misc', 'cm2 ': 'misc', 'cm3 ': 'misc',
         'crs ': 'weapons'}


def _vanilla_base(code):
    if code not in _KIND and (is_shield(code) or code in gear_table('armor')):
        return 'armor', False
    if code not in _KIND and code in gear_table('weapon'):
        return 'weapons', gear_table('weapon')[code]['stack'] is not None
    return _KIND[code], False


def _read_list(br, isc):
    out = []
    while True:
        sid = br.read(9)
        if sid == 0x1FF:
            return out
        for k in (sid,) + GROUPS.get(sid, ()):
            bits, add, par = isc(k)
            if not bits:
                raise CodecError(f'stat {k} has no save width')
            p = br.read(par) if par else None
            out.append((k, p, br.read(bits) - add))


def _write_list(bw, lines, isc):
    i = 0
    while i < len(lines):
        sid = lines[i][0]
        group = (sid,) + GROUPS.get(sid, ())
        bw.write(9, sid)
        for k in group:
            if i >= len(lines) or lines[i][0] != k:
                raise CodecError(f'stat group {group}: {k} missing')
            _, p, v = lines[i]
            bits, add, par = isc(k)
            if par:
                bw.write(par, p or 0)
            raw = v + add
            if not 0 <= raw < (1 << bits):
                raise CodecError(f'stat {k}: {v} cannot be stored ({-add} to {(1 << bits) - 1 - add})')
            bw.write(bits, raw)
            i += 1
    bw.write(9, 0x1FF)


def decode_item(b, isc, base, pos=0):
    """One item (no socketed children) from b[pos:] ('JM' first): (record, end offset). The record keeps every
    field (and the padding bits) so encode_item gives the same bytes."""
    if b[pos:pos + 2] != b'JM':
        raise CodecError(f'no JM at {pos}')
    br = BitReader(b[pos + 2:])
    r = dict(flags=br.read(32), version=br.read(10), location=br.read(3), equipped=br.read(4), x=br.read(4),
             y=br.read(4), panel=br.read(3))
    f = r['flags']
    if f & FLAG_EAR:
        r['ear_class'], r['ear_level'] = br.read(3), br.read(7)
        nm = []
        while True:
            c = br.read(7)
            nm.append(c)
            if not c:
                break
        r['ear_name'] = nm
        r['pad'] = br.align()
        return r, pos + 2 + br.pos // 8
    r['code'] = code = ''.join(chr(br.read(8)) for _ in range(4))
    if f & FLAG_SIMPLE:
        r['socketed_count'] = br.read(1)
        r['pad'] = br.align()
        return r, pos + 2 + br.pos // 8
    r['socketed_count'] = br.read(3)
    r['id'], r['ilvl'], r['quality'] = br.read(32), br.read(7), br.read(4)
    r['image'] = br.read(3) if br.read(1) else None
    r['auto_affix'] = br.read(11) if br.read(1) else None
    q = r['quality']
    if q in (1, 3):
        r['subquality'] = br.read(3)
    elif q == 4:
        r['prefix'], r['suffix'] = br.read(11), br.read(11)
    elif q in (5, 7):
        r['set_unique_id'] = br.read(12)
    elif q in (6, 8):
        r['rare_names'] = (br.read(8), br.read(8))
        r['rare_affixes'] = [br.read(11) if br.read(1) else None for _ in range(6)]
    if f & FLAG_RUNEWORD:
        r['runeword_id'] = br.read(16)
    if f & FLAG_PERSONALIZED:
        nm = []
        while True:
            c = br.read(7)
            nm.append(c)
            if not c:
                break
        r['personalized'] = nm
    if code in ('tbk ', 'ibk '):
        r['tome_bits'] = br.read(5)
    r['realm_bit'] = br.read(1)
    kind, stack = base(code)
    if kind == 'armor':
        r['defense_raw'] = br.read(11)
    if kind in ('armor', 'weapons'):
        r['max_durability'] = br.read(8)
        if r['max_durability']:
            r['durability'] = br.read(9)
    if stack:
        r['quantity'] = br.read(9)
    if f & FLAG_SOCKETED:
        r['sockets'] = br.read(4)
    mask = br.read(5) if q == 5 else 0
    r['set_mask'] = mask
    r['lists'] = [_read_list(br, isc)]
    r['set_lists'] = [_read_list(br, isc) if mask >> i & 1 else None for i in range(5)]
    if f & FLAG_RUNEWORD:
        r['rw_list'] = _read_list(br, isc)
    r['pad'] = br.align()
    return r, pos + 2 + br.pos // 8


def encode_item(r, isc=_vanilla_isc, base=_vanilla_base):
    """Bytes ('JM' + bits) of one item record (the decode_item layout); lines are written in the given order."""
    bw = BitWriter()
    f = r['flags']
    for n, k in ((32, 'flags'), (10, 'version'), (3, 'location'), (4, 'equipped'), (4, 'x'), (4, 'y'),
                 (3, 'panel')):
        bw.write(n, r.get(k, 0))
    if f & FLAG_EAR:
        bw.write(3, r['ear_class'])
        bw.write(7, r['ear_level'])
        for c in r['ear_name']:
            bw.write(7, c)
        bw.align(r.get('pad', 0))
        return b'JM' + bw.bytes()
    code = r['code']
    for ch in code:
        bw.write(8, ord(ch))
    if f & FLAG_SIMPLE:
        bw.write(1, r.get('socketed_count', 0))
        bw.align(r.get('pad', 0))
        return b'JM' + bw.bytes()
    bw.write(3, r.get('socketed_count', 0))
    bw.write(32, r['id'])
    bw.write(7, r['ilvl'])
    q = r['quality']
    bw.write(4, q)
    for key, n in (('image', 3), ('auto_affix', 11)):
        if r.get(key) is None:
            bw.write(1, 0)
        else:
            bw.write(1, 1)
            bw.write(n, r[key])
    if q in (1, 3):
        bw.write(3, r.get('subquality', 0))
    elif q == 4:
        bw.write(11, r['prefix'])
        bw.write(11, r['suffix'])
    elif q in (5, 7):
        bw.write(12, r['set_unique_id'])
    elif q in (6, 8):
        bw.write(8, r['rare_names'][0])
        bw.write(8, r['rare_names'][1])
        for a in r['rare_affixes']:
            if a is None:
                bw.write(1, 0)
            else:
                bw.write(1, 1)
                bw.write(11, a)
    if f & FLAG_RUNEWORD:
        bw.write(16, r.get('runeword_id', 0xFFFF))
    if f & FLAG_PERSONALIZED:
        for c in r['personalized']:
            bw.write(7, c)
    if code in ('tbk ', 'ibk '):
        bw.write(5, r.get('tome_bits', 0))
    bw.write(1, r.get('realm_bit', 0))
    kind, stack = base(code)
    if kind == 'armor':
        bw.write(11, r.get('defense_raw', DEFENSE_SAVE_ADD))
    if kind in ('armor', 'weapons'):
        bw.write(8, r.get('max_durability', 0))
        if r.get('max_durability'):
            bw.write(9, r.get('durability', 0))
    if stack:
        bw.write(9, r.get('quantity', 1))
    if f & FLAG_SOCKETED:
        bw.write(4, r.get('sockets', 0))
    mask = r.get('set_mask', 0) if q == 5 else 0
    if q == 5:
        bw.write(5, mask)
    lists = r.get('lists') or [[]]
    _write_list(bw, lists[0], isc)
    sl = r.get('set_lists') or [None] * 5
    for i in range(5):
        if mask >> i & 1:
            _write_list(bw, sl[i] or [], isc)
    if f & FLAG_RUNEWORD:
        _write_list(bw, r.get('rw_list') or [], isc)
    bw.align(r.get('pad', 0))
    return b'JM' + bw.bytes()


def decode_blob(blob, isc, base):
    """A top-level item with its socketed children (an Entry.blob of mxl_char): [records]."""
    out, pos = [], 0
    rec, pos = decode_item(blob, isc, base, pos)
    out.append(rec)
    for _ in range(rec.get('socketed_count', 0) if not rec['flags'] & FLAG_SIMPLE else 0):
        ch, pos = decode_item(blob, isc, base, pos)
        out.append(ch)
    if pos != len(blob):
        raise CodecError(f'{len(blob) - pos} bytes left after the item')
    return out


# ============================================================================================ analyzer
class Unit:
    """An item, socket filler, charm or character-level set bonus that can contribute stats."""
    __slots__ = ('kind', 'name', 'lists', 'side', 'ith', 'set_id', 'set_lists')

    def __init__(self, kind, name, lists, side=None, ith=False, *, set_id=None, set_lists=()):
        self.kind, self.name, self.lists, self.side, self.ith = kind, name, lists, side, ith
        self.set_id, self.set_lists = set_id, set_lists

    def lines(self):
        """The stat lines that ADD (an Ith unit vanishes: no levels / stats; its aura sources still count)."""
        if self.ith:
            return
        for L in self.lists:
            yield from L

    def auras(self):
        return {p for L in self.lists for sid, p, v in L if sid == 151 and v > 0}

    def source(self):
        a = self.auras()
        return max(a) if a else None


def thorns_free_max(t):
    """The highest Thorns level that takes no source: lines of at most AURA_LINE_MAX on the stat lists of units
    whose source is Thorns or a higher aura. On a unit meant to source Prayer / Holy Fire a Thorns line (id 103)
    would become its highest aura and replace that source."""
    n = sum(len(u.lists) for u in t['units'] if not u.ith and (u.source() or 0) >= THORNS)
    return AURA_LINE_MAX * n, n


def _side_of_body(body):
    """Weapon side of an equipped body slot: 'A' (4/5, the first pair), 'B' (11/12), None (both)."""
    return 'A' if body in (4, 5) else 'B' if body in (11, 12) else None


def _is_ith(it):
    """Nondescript runeword (Ith): the runeword flag with an EMPTY runeword stat list. A real runeword
    (Grief, Infinity...) has its runeword stats and keeps every stat."""
    rw = it.get('stats_runeword')
    return rw is not None and not rw


_SET_TABLES = {}


def _set_tables(data):
    """_set_tables_, read once per table files (the Mock page asked for it, two files parsed, on every plan / summary)."""
    folder = getattr(data, 'folder', None) if data is not None else None
    if not folder:
        return _set_tables_(data)
    try:
        stamp = tuple((os.stat(os.path.join(folder, n + '.bin')).st_mtime_ns, os.stat(os.path.join(folder, n + '.bin')).st_size)
                      for n in ('setitems', 'sets'))
    except OSError:
        return _set_tables_(data)
    hit = _SET_TABLES.get(folder)
    if hit is None or hit[0] != stamp:
        hit = _SET_TABLES[folder] = (stamp, _set_tables_(data))
    return hit[1]


def _set_tables_(data):
    """Read the selected 1.10+ tables and assign member slots in the game's load order."""
    from mxl_profile_tables import bin_rows

    if data is None or not getattr(data, 'folder', None):
        return {}, {}, ()
    try:
        rows = []
        for name in ('setitems', 'sets'):
            with open(os.path.join(data.folder, name + '.bin'), 'rb') as f:
                rows.append(bin_rows(f.read()))
        items, sets = rows
    except OSError:
        return {}, {}, ()
    if not items or len(items[0]) != 440 or not sets or len(sets[0]) != 296:
        return {}, {}, ()

    members, counts = {}, {}
    for item_id, row in enumerate(items):
        group = struct.unpack_from('<h', row, 0x2C)[0]
        slot = counts.get(group, 0)
        if 0 <= group < len(sets) and slot < 6:
            members[item_id] = group, slot, row[0x87]
            counts[group] = slot + 1
    return members, counts, sets


def _set_effects(model, side):
    """Active member masks and the owner-level set effects for one weapon side."""
    members, counts, sets = model.get('set_tables', ({}, {}, ()))
    if not members:
        return members, {}, [], set()
    masks = {}
    for item_id in model['set_ids'][None] | model['set_ids'][side]:
        if item_id in members:
            group, slot, _ = members[item_id]
            masks[group] = masks.get(group, 0) | (1 << slot)

    if not masks:
        return members, masks, [], set()

    from mxl_rules import mods_stats

    bonuses = []
    complete = set()
    for group, mask in masks.items():
        count = mask.bit_count()
        partial_count = min(count, counts[group] - 1)
        row = sets[group]
        partial_end = 0x10 + 32 * max(0, partial_count - 1)
        mods = [struct.unpack_from('<4i', row, offset) for offset in range(0x10, partial_end, 16)]
        if count == counts[group]:
            complete.add(group)
            for offset in range(0x90, 0x110, 16):
                mod = struct.unpack_from('<4i', row, offset)
                if mod[0] < 0:
                    break
                mods.append(mod)
        data = model['set_data']
        valid = [mod for mod in mods if 0 <= mod[0] < len(data.props)]
        lines = _stat_lines(mods_stats(valid, data, 'min'))
        if lines:
            bonuses.append(Unit('set', f'Set {group}', [lines], side))
    return members, masks, bonuses, complete


def plan_set_bonus():
    """{stat id: value} the game adds from the sets table when the plan's Sigon's items are all worn (the
    partial and full set bonuses of its owner). {} without the tables."""
    folder = getattr(_DATA, 'folder', None)
    if folder in _SET_BONUS_CACHE:
        return dict(_SET_BONUS_CACHE[folder])
    tables = _set_tables(_DATA)
    if not tables[0]:
        return {}
    model = dict(set_tables=tables, set_data=_DATA, set_ids={'A': {g[3] for g in GEAR}, 'B': set(), None: set()})
    out = {}
    for unit in _set_effects(model, 'A')[2]:
        for sid, _, v in unit.lines():
            out[sid] = out.get(sid, 0) + v
    _SET_BONUS_CACHE[folder] = dict(out)
    return out


_SET_BONUS_CACHE = {}


def _stat_lines(rows):
    return [(stat['id'], stat.get('param'), stat['value']) for stat in rows]


def _active_set_lists(unit, members, masks):
    if unit.set_id not in members:
        return []
    group, slot, add_func = members[unit.set_id]
    mask = masks.get(group, 0)
    if add_func == 1:
        other_slots = [i for i in range(6) if i != slot]
        return [lines for i, lines in zip(other_slots, unit.set_lists) if lines is not None and mask & (1 << i)]
    if add_func == 2:
        return [lines for lines in unit.set_lists[:max(0, mask.bit_count() - 1)] if lines is not None]
    return []


def model_from_character(ch, size=None):
    """Neutral model of a mxl_char.Character (any class): header values, character stats, skills, units."""
    head = bytes(ch.head)
    st = {sid: v for sid, p, v in ch.stats}
    cls = head[0x28]
    sk = {sid: level for sid, level in ch.skill_levels().items() if level}
    units = []

    def lists_of(it):
        lists = [_stat_lines(it.get('stats', []))]
        if it.get('stats_runeword') is not None:
            lists.append(_stat_lines(it['stats_runeword']))
        return lists

    data = getattr(ch, 'data', None)
    set_tables = _set_tables(data)
    set_ids = {'A': set(), 'B': set(), None: set()}
    shields = {}
    excess = stash_ith = stash_regular = 0
    stash_units = []
    for e in ch.items:
        it = e.it
        code = it.get('code', '')
        if it.get('location') == 1:
            side = _side_of_body(it.get('equipped'))
            nm = f"{code.strip()}@{it.get('equipped')}"
            is_wpn = it.get('equipped') in (4, 5, 11, 12) and not is_shield(code)
            ith = is_wpn and _is_ith(it)          # nondescript runeword: vanishes, sources stay (a real runeword counts)
            item_id = None
            set_lists = ()
            if it.get('quality') in (5, 'set'):
                raw = getattr(it, '_raw', None)
                flags = struct.unpack_from('<I', raw, 2)[0] if raw and len(raw) >= 6 else it.get('flags', 0)
                if not flags & (0x100 | 0x4000):     # broken or disabled items cannot complete a set
                    item_id = it.get('set_unique_id')
                    set_ids[side].add(item_id)
                    set_lists = tuple(_stat_lines(stats) if stats is not None else None
                                      for stats in (it.get(f'set_stats_{i}') for i in range(5)))
            units.append(Unit('gear', nm, lists_of(it), side, ith, set_id=item_id, set_lists=set_lists))
            if it.get('equipped') in (4, 5, 11, 12) and is_shield(code):
                shields[side] = code
            kids = it.get('socketed') or []
            field = it.get('sockets') or 0
            if code in ('rin ', 'amu '):
                field = 0                            # the game clamps the field to the base's sockets (none here)
            elif code in SOCKET_FIELD:
                field = min(field, SOCKET_FIELD[code])
            cap = max(0, field + sum(s['value'] for s in it.get('stats', []) if s['id'] == 194))
            excess += max(0, len(kids) - cap)
            for j, s in enumerate(kids[:cap]):          # the game drops children beyond the socket count
                units.append(Unit('jewel', f'{nm}/{j}', lists_of(s), side, ith))
        elif it.get('location') == 0 and it.get('panel') in (1, 5) and code in CHARMS:
            ith = _is_ith(it)                                    # Ith charm: a source in the INVENTORY only
            if it.get('panel') == 5:
                if ith:
                    stash_ith += 1
                else:
                    stash_regular += 1
                    stash_units.append(Unit('charm', f"{code.strip()}@stash {it.get('x')},{it.get('y')}", lists_of(it)))
            else:
                units.append(Unit('charm', f"{code.strip()}@{it.get('x')},{it.get('y')}", lists_of(it), None, ith))
    return dict(name=ch.name, cls=cls, level=st.get(12, 0), active_weapon=struct.unpack_from('<I', head, 0x10)[0],
                base_str=st.get(0, 0), base_ene=st.get(1, 0), base_vit=st.get(3, 0),
                base_mana_raw=st.get(9, 0), base_life_raw=st.get(7, 0), stat_points=st.get(4, 0), skills=sk,
                units=units, set_ids=set_ids, set_data=data, set_tables=set_tables,
                shields=shields, size=size if size is not None else len(ch.raw), excess_jewels=excess,
                stash_ith=stash_ith, stash_regular=stash_regular, stash_units=stash_units)


def wrap32(x):
    return ((x + (1 << 31)) % (1 << 32)) - (1 << 31)


def band_info(mana, tk):
    """Mana (Fraction) and hard Telekinesis level -> band facts (doc 2.2 / 8.1)."""
    q = max(32 - tk, 1)
    width = (1 << 19) * q
    m = math.floor(mana * 256)                      # current mana in 1/256 units
    cap = wrap32((m // q) * 16)                     # pct(m, 16, q) = (m / q) x 16 in signed 32-bit
    k = math.floor(mana / width)
    good = k % 2 == 0
    funky = cap == INT_MIN
    top = (k + 1) * width - 1 if good else None
    return dict(q=q, ratio=Fraction(16, q), width=width, band=k, good=good, funky=funky,
                stable=funky and q % 2 == 0, offscreen=Fraction(cap, 256), to_roll=(top - mana) if good else None,
                exact=Fraction(mana) == int(mana))


def mana_ranges(tk, top=1 << 23):
    """Text of the good mana bands and the funky values of a TK, up to top (the Mana field's live range line):
    band width 2^19 x (32 - TK); even bands are good, odd ones negative; a funky zero is an odd band's first
    mana, exactly (no fraction)."""
    w = (1 << 19) * max(32 - int(tk), 1)
    good, funky = [], []
    k = 0
    while k * w < top and len(good) + len(funky) < 12:
        if k % 2 == 0:
            good.append(f'{k * w:,}-{(k + 1) * w - 1:,}')
        else:
            funky.append(f'{k * w:,}.000')
        k += 1
    return (f'TK {tk}: good mana {", ".join(good)}' + (f'; funky (exact) {", ".join(funky)}' if funky else ''))


def regen_cap(mana):
    """Highest mana regen % before the per-frame regen rolls over: floor((8388607 / mana) x 3000 - 100)."""
    return math.floor(Fraction(ROLL) * 3000 / Fraction(mana) - 100) if mana > 0 else 10 ** 9


def warmth_pct(lvl):
    return 30 + 12 * (lvl - 1) if lvl > 0 else 0


def meditation_pct(lvl):
    return 300 + 25 * (lvl - 1) if lvl > 0 else 0


def oak_pct(lvl):
    return 30 + 5 * (lvl - 1) if lvl > 0 else 0


def thorns_pct(lvl):
    return 250 + 40 * (lvl - 1) if lvl > 0 else 0


def barbs_pct(lvl):
    return 50 + 10 * (lvl - 1) if lvl > 0 else 0


def prayer_heal(lvl):
    """Life healed per source every 2 s (doc 2.5, lvl >= 28)."""
    return (lvl - 28) * 3 + 41 if lvl >= 28 else 2 * lvl


def prayer_drain(lvl):
    """Mana drained per Prayer source per pulse: (16 + 3 (lvl - 1)) x 16 / 256 = 1 + 0.1875 (lvl - 1)."""
    return Fraction(16 + 3 * (lvl - 1), 16) if lvl > 0 else 0


HIT_PVP = 1426063                   # the PvP-capped incoming hit (8388607 x 0.17, 1/256 units dropped)
ES_ABSORB = Fraction(95, 100)       # Energy Shield 99: 95% of the damage goes to mana (the default target ES%)
ES_PCT = 95                         # the generator's default Energy Shield % (form field 'es')
TK_DEFAULT = 31                     # the generator's default Telekinesis (form field 'tk')
DR_PCT_CAP = 50                     # damage reduced % caps at 50


# ---- the user's reference formulas (Thorns return, absorb need and fill, overheal-safe mana)
THORNS_HIT = Fraction('1426063.19')  # the capped incoming hit the Thorns return is reckoned on
HELL_RES = -100                      # Hell resistance penalty
MAX_RES, RES_HARD_CAP = 75, 95         # vanilla resistance cap before and after +max resistance
ABS_TIME_MAX = 767                   # absorb by time per line: 10-bit min / max fields stored +256
ABS_LVL_LINE = 63                    # absorb by character level line value (x clvl / 8)
# Absorb by time in game (1.14d duels, 2026-11-22, Holy Freeze attacker ~25 a tick): a 767 line on an equipped
# item's magic list, a socketed jewel's magic list or a jewel's runeword list soaks it all; on an inventory charm it
# soaks nothing (host and joiner). The game does not add the lines: it sums the RAW 22-bit fields of every item
# (1.13c D2Common: the stat getter sums child lists, then op 6 decodes once), so 10 + 10 soaked all (one 10 did
# not) - several lines give one garbled field, not the sum. So: one by-time line per element, on gear / a jewel.
ABS_TIME_KINDS = ('gear', 'jewel', 'set')
# user (2026-12-06), replaces the "one by-time line" rule above: by time is 767 PER list (gear / jewel lists, not
# charms) and the lines add; flat absorb adds too. Order of efficiency: by level, then by time, then flat.
ABS_FLAT_LINE = 127                  # flat absorb (143 / 145 / 149) per line
# per element: (name, flat res, max res, res / lvl, absorb / lvl, absorb by time)
ABS_FLAT_ID = {'cold': 149, 'fire': 143, 'light': 145}   # flat absorb: adds to the by-level and by-time absorb
ELEMENTS = (('cold', 43, 44, 230, 234, 288), ('fire', 39, 40, 231, 235, 289), ('light', 41, 42, 232, 236, 290))
RESISTANCES = tuple(row[:4] for row in ELEMENTS) + (('poison', 45, 46, 233),)
SWITCH_RES_KEYS = {name: f'res_{name}_b' for name, *_ in RESISTANCES}

PIERCE_STATS = {'cold': 335, 'fire': 333, 'light': 334}
ELEMENT_LABELS = {'cold': 'Cold', 'fire': 'Fire', 'light': 'Lightning', 'poison': 'Poison'}


def tk_ratio(tk):
    """Telekinesis mana ratio 1 / (2 - TK / 16) = 16 / (32 - TK), TK counted 0..31."""
    return Fraction(16, 32 - max(0, min(31, int(tk))))


def thorns_dtm(ret_es, es=ES_ABSORB, tk=31):
    """Mana the Thorns return (ES up) takes from the target: return x PvP x ES absorb / TK ratio."""
    return Fraction(ret_es) * PVP * Fraction(es) / tk_ratio(tk)


def absorb_need(res):
    """Absorb that soaks one capped elemental hit: 8388607 x PvP x 0.6 x (100 - res) / 100."""
    return Fraction(ROLL) * PVP * Fraction(6, 10) * (100 - Fraction(res)) / 100


def absorb_layers(amount, clvl, nl, nt, by_time, exact, nf=None):
    """(by-level line values, by-time values, flat values) carrying `amount` (user 2026-12-06: by level first, then
    by time at most 767 per by-time list (nt of them), then flat at most 127 per list), capped at what the lists
    hold. exact: the last by-level line is smaller so the sum lands on the amount; else whole 63 lines (rounded up
    while lists are free) - the need of a capped hit."""
    amount = Fraction(amount)
    if exact or not by_time:
        V = int(amount * 8 // clvl) if exact and by_time else -(-int(math.ceil(amount * 8)) // clvl)
        lvl = split(min(V, ABS_LVL_LINE * nl), ABS_LVL_LINE)
    else:
        lvl = [ABS_LVL_LINE] * max(0, min(nl, math.ceil(amount / Fraction(ABS_LVL_LINE * clvl, 8))))
    rest = amount - Fraction(sum(lvl) * clvl, 8)
    tv, fl = [], []
    if rest > 0 and by_time and nt:
        t = min(math.ceil(rest), ABS_TIME_MAX * nt)
        tv = split(t, ABS_TIME_MAX)
        rest -= t
    if rest > 0:
        fl = split(min(math.ceil(rest), ABS_FLAT_LINE * (nl if nf is None else nf)), ABS_FLAT_LINE)
    return lvl, tv, fl


def absorb_fill(need, clvl, lines):
    """(by-clvl lines, by-time values): absorb by character level lines (63 x clvl / 8 each, at most one per list)
    up to the need (rounded up while lists are free), the rest by time as ONE line of at most 767 (the game sums the raw fields of several lines into
    one, see ABS_TIME_KINDS, so more lines add nothing)."""
    per = Fraction(ABS_LVL_LINE * clvl, 8)
    n = max(0, min(lines, math.ceil(Fraction(need) / per)))      # a by-clvl line beats any by-time line
    rest = max(0, int(Fraction(need) - n * per))
    return n, ([min(ABS_TIME_MAX, rest)] if rest else [])


def absorb_fill_exact(target, clvl, lines):
    """A typed total absorb: by-level lines (63 per line, the last one smaller) carry as much as fits under it, one
    by-time line (the few points left, far under 767) tops it up, so the sum lands on the target.
    Returns (line values, by-time values)."""
    V = min(int(Fraction(target) * 8 // clvl), 63 * lines)
    vals = split(V, ABS_LVL_LINE)
    rest = Fraction(target) - Fraction(V * clvl, 8)
    return vals, ([min(ABS_TIME_MAX, math.ceil(rest))] if rest > 0 else [])


def abs_time_raw(v):
    """The 22-bit by-time field for a constant absorb v (time 3, min = max = v, both stored +256)."""
    u = max(0, min(ABS_TIME_MAX, int(v))) + 256
    return 3 | u << 2 | u << 12


def abs_time_value(raw):
    """The absorb a by-time field always gives (the lower of its min / max)."""
    return max(0, min((raw >> 2) & 1023, (raw >> 12) & 1023) - 256)


def abs_time_game(raws):
    """What the game makes of the by-time lines of one element on gear / jewels: their RAW fields summed, decoded
    once (the lower of min / max; may be negative)."""
    t = sum(raws)
    return min((t >> 2) & 1023, (t >> 12) & 1023) - 256 if raws else 0


def element_res_total(flat, res_lvl, clvl):
    return HELL_RES + flat + res_lvl * clvl // 8


def element_res(flat, res_lvl, clvl, max_res=0):
    """Hell resistance of one element: -100 + flat + res / lvl x clvl / 8, capped at 75 + max resist."""
    return min(MAX_RES + max_res, element_res_total(flat, res_lvl, clvl))


MANA_FLOOR, MANA_FLOOR_LOW = 1280000, 1210000   # the user: never below ~1.28M personally, some go to 1.21M


def res_lvl_for(total, flat, clvl):
    """The per-level resist sum (stats 230-232) whose element_res (no cap) is the TOTAL resist: the smallest sum
    reaching it (the steps are clvl / 8 wide); 0 lines when the flat part already gives the total."""
    need = int(total) - HELL_RES - int(flat)
    return 0 if need <= 0 else -(-need * 8 // int(clvl))


def best_mana(tk, absorb, res=HELL_RES):
    """Highest mana the absorb heal cannot overflow: (8388608 / TK ratio) x 3 - 1 - floor(absorb / ((100 - res)
    / 100) x 0.36), res -100 (Hell)."""
    top = Fraction(1 << 23) / tk_ratio(tk) * 3 - 1
    return int(top - math.floor(Fraction(absorb) * 100 / (100 - Fraction(res)) * Fraction(36, 100)))


def dtm_ceiling(mana, dr, drain=0, tk=31):
    """Highest Damage to Mana % before a capped hit rolls the mana over: (8388607 - mana) / ((1426063 + 2 x
    drain x 16 / (32 - TK) - DR) x 0.5) x 100. drain 0: the HPJ ceiling; the per-pulse Prayer drain: LPJ."""
    den = (HIT_PVP + 2 * Fraction(drain) * Fraction(16, max(32 - tk, 1)) - dr) * Fraction(1, 2)
    return (ROLL - Fraction(mana)) / den * 100 if den > 0 else None


def dtm_need(es, tk, dr, dr_pct):
    """Damage to Mana % that gives back the mana Energy Shield takes from one PvP-capped hit (hol-t63 / hol-t40):
    (1426063 x ES / TK ratio) / G x 100, ratio = 16 / (32 - TK), G = (1426063 x (1 - ES) - DR) x (1 - DR% / 100)."""
    es = Fraction(es)
    g = (HIT_PVP * (1 - es) - dr) * (1 - Fraction(min(DR_PCT_CAP, dr_pct), 100))
    return HIT_PVP * es * max(32 - tk, 1) / 16 / g * 100 if g > 0 else None


def thorns_safe(thorns_lvl, barbs_lvl, dr, dr_pct, es=ES_ABSORB):
    """The return is a positive hit with the target's Energy Shield up (es, under 99% of 8388607) and gone."""
    on = thorns_return(thorns_lvl, barbs_lvl, dr, dr_pct, es)
    return 0 < on < ROLL * Fraction(99, 100) and thorns_return(thorns_lvl, barbs_lvl, dr, dr_pct, 0) > 0


def max_thorns(cap, dr, dr_pct, es=ES_ABSORB):
    """Thorns first (user): the highest Thorns level <= cap whose return alone is safe (thorns_safe, Barbs 0);
    searched downwards (the return wraps, it is not monotone); 0 when none."""
    for lv in range(int(cap), 0, -1):
        if thorns_safe(lv, 0, dr, dr_pct, es):
            return lv
    return 0


def thorns_return(thorns_lvl, barbs_lvl, dr, dr_pct, es=0):
    """Thorns + Barbs damage returned by one capped hit (wrapped to the 24-bit field): (Thorns % + Barbs %) / 100
    x G / 8 = (0.4 Th + 2.1 + 0.1 Ba + 0.4) x G / 8, G = (1426063.19 x (1 - ES absorb) - DR) x (1 - DR% / 100);
    es is the target's Energy Shield absorb (0.95: 5% of the hit stays on life). Negative: the return rolled over."""
    g = (THORNS_HIT * (1 - Fraction(es)) - dr) * (1 - Fraction(min(DR_PCT_CAP, dr_pct), 100))
    v = (Fraction(thorns_pct(thorns_lvl) + barbs_pct(barbs_lvl), 100) * g / 8) % (1 << 24)
    return v - (1 << 24) if v >= 1 << 23 else v


def holy_freeze_dmg(lvl, top=False):
    """Cold damage per source (PvM, before mastery; doc 2.5: (lvl - 28) x 5 + 67 .. 68); top: the maximum."""
    return (lvl - 28) * 5 + (68 if top else 67) if lvl >= 28 else 5 + lvl


_DATA = None                        # the host's Data object (its skills tables): set by the GUI / tests
_DMG_CACHE = {}
MASTERY_STAT = {HOLY_FIRE: 329, HOLY_SHOCK: 330, HOLY_FREEZE: 331}      # fire / lightning / cold mastery


def set_data(data):
    global _DATA
    _DATA = data
    _DMG_CACHE.clear()


def aura_raw_dmg(sid, lvl):
    """(min, max) PvM damage of one aura source at a total level, before mastery, in the game's 1/256 units:
    skills.bin of the selected game (EMin / EMax with their EMinLev1-5 / EMaxLev1-5 level brackets, HitShift and
    the EDmgSymPerCalc synergy, evaluated by mxl_skilldesc.Calc). Kept unrounded: Holy Fire (HitShift 7) has
    half points that its mastery multiplies (a floored base put a max Holy Fire over the roll in game). Holy
    Freeze falls back to its fixed formula without tables; the others need them (PlanError)."""
    key = (id(_DATA), sid, lvl)
    if key in _DMG_CACHE:
        return _DMG_CACHE[key]
    out = None
    if _DATA is not None:
        try:
            import mxl_skilldesc as SD
            c = SD.Calc(SD.tables(_DATA), {sid: lvl}, 127)
            out = (max(c.elem(sid, lvl, shift=False), 0), max(c.elem(sid, lvl, True, shift=False), 0))
        except Exception:
            out = None
    if out is None:
        if sid != HOLY_FREEZE:
            raise PlanError(f'{AURA_NAMES.get(sid, sid)} damage needs the game tables (select a game folder)')
        out = (holy_freeze_dmg(lvl) * 256, holy_freeze_dmg(lvl, True) * 256)
    _DMG_CACHE[key] = out
    return out


def aura_base_dmg(sid, lvl):
    """(min, max) PvM damage per source before mastery, exact (Fractions of a point)."""
    lo, hi = aura_raw_dmg(sid, lvl)
    return Fraction(lo, 256), Fraction(hi, 256)


def aura_damage(sid, lvl, mast=0):
    """(min, max) PvM damage per source at a level with the matching mastery %: the mastery multiplies the
    unrounded 1/256 value, then the whole points count (the roll is at 8388607 whole points)."""
    lo, hi = aura_raw_dmg(sid, lvl)
    return (lo + lo * mast // 100) >> 8, (hi + hi * mast // 100) >> 8


def _solve_thorns_damage(target, max_lines, dr, dr_pct, es):
    """Choose a safe Thorns level for one capped incoming hit with the target's ES up."""
    best = None
    for level in range(1, AURA_LINE_MAX * max_lines + 1):
        damage = thorns_return(level, 0, dr, dr_pct, es)
        if not 0 < damage <= target or not thorns_safe(level, 0, dr, dr_pct, es):
            continue
        bits = -(-level // AURA_LINE_MAX) * line_bits(151)
        gap = target - damage
        near = gap <= Fraction(target, 1000)
        key = (not near, bits if near else gap, gap if near else bits)
        if best is None or key < best[0]:
            best = key, dict(level=level, mast=0, min=damage, max=damage, bits=bits)
    return best[1] if best else None


def solve_aura_dmg(sid, target, max_lines=200, *, dr=0, dr_pct=0, es=ES_ABSORB):
    """The cheapest (fewest bits) aura level + mastery % whose MAX damage per source stays at or under the target
    and is closest to it: for every line count k (levels <= 31 k) the highest level the target allows, the mastery
    that tops it up (lines of at most 461). Thorns instead solves its reflected damage with the target defenses.
    Returns dict(level, mast, min, max, bits) or None."""
    target = min(int(target), ROLL)
    if sid == THORNS:
        return _solve_thorns_damage(target, max_lines, dr, dr_pct, es)
    mid, mline = MASTERY_STAT[sid], line_max(MASTERY_STAT[sid])
    best = None
    for k in range(1, max_lines + 1):
        lo, hi = (k - 1) * AURA_LINE_MAX + 1, k * AURA_LINE_MAX
        if aura_base_dmg(sid, lo)[1] > target:
            break
        while lo < hi:                                   # the highest level of this many lines the target allows
            m = (lo + hi + 1) // 2
            lo, hi = (m, hi) if aura_base_dmg(sid, m)[1] <= target else (lo, m - 1)
        base = aura_base_dmg(sid, lo)[1]
        if not base:
            continue
        tolerance = target // 1000
        max_mast = min(mline * max_lines, ((target + 1) * 100 - 1) // base - 100)
        min_mast = max(0, -(-((target - tolerance) * 100) // base) - 100)
        # Within the tolerance, buy only as many lines as needed and use their spare capacity.
        mast = min(max_mast, -(-min_mast // mline) * mline)
        while mast > 0 and aura_damage(sid, lo, mast)[1] > target:     # exact game rounding has the last word
            mast -= 1
        d = aura_damage(sid, lo, mast)
        bits = k * line_bits(151) + -(-mast // mline) * line_bits(mid)
        gap = target - d[1]
        near = gap <= tolerance
        key = (not near, bits if near else gap, gap if near else bits)
        if best is None or key < best[0]:
            best = (key, dict(level=lo, mast=mast, min=d[0], max=d[1], bits=bits))
    return best[1] if best else None


def active_units(model, side=None):
    """Units that count on a weapon side ('A' / 'B'; default: the side the header says is in use)."""
    if side is None:
        side = 'B' if model['active_weapon'] else 'A'
    return [u for u in model['units'] if u.side in (None, side)], side


_MEMO = [None]                                   # {(what, id(model), side): result} while one summary is built


def totals(model, side=None):
    memo = _MEMO[0]
    if memo is None:
        return _totals(model, side)
    k = ('t', id(model), side)
    r = memo.get(k)
    if r is None:
        r = memo[k] = _totals(model, side)
    return r


def _totals(model, side=None):
    units, side = active_units(model, side)
    T, N = {}, {}
    aura_lv, sources, ctc, nonclass, names = {}, {}, [], {}, {}
    nlists, longest = 0, 0
    members, masks, bonuses, complete = _set_effects(model, side)
    active = []
    for u in units:
        partial = _active_set_lists(u, members, masks)
        active.append(Unit(u.kind, u.name, u.lists + partial, u.side, u.ith) if partial else u)
    active.extend(bonuses)
    for u in active:
        if u.kind != 'set':
            nlists += len(u.lists)
            longest = max([longest] + [len(L) for L in u.lists])
        for sid, p, v in u.lines():
            T[sid] = T.get(sid, 0) + v
            N[sid] = N.get(sid, 0) + 1
            if sid == 151:
                aura_lv[p] = aura_lv.get(p, 0) + v
            elif sid in (195, 198, 201) and p is not None:
                ctc.append((sid, p >> 6, p & 63, v))
            elif sid in (97, 107) and p is not None:
                nonclass[p] = nonclass.get(p, 0) + v
        s = u.source()
        if s is not None:
            sources.setdefault(s, {}).setdefault(u.kind, 0)
            sources[s][u.kind] += 1
            names.setdefault(s, []).append(u.name)
    return dict(units=active, side=side, T=T, N=N, complete_sets=complete, aura_lv=aura_lv, sources=sources, ctc=ctc, nonclass=nonclass,
                lists=nlists, longest=longest, source_units=names)


# in game, before the duel (the clones' "how to use": shift-click the 1023 attributes into Energy, cast BO + ES)
MANA_PER_ENERGY = (Fraction(3, 2), 2, 2, Fraction(3, 2), 1, 2, Fraction(7, 4))   # charstats ManaPerMagic / 4


def bo_pct(model, t):
    """Battle Orders max life / mana %: 35 + 3 per level after the first; the clones2 top-band manas fit an
    effective level of at most 99 (clone-45, clone-67, clone-52: two 63 lines -> 99, not 126)."""
    lv = min(99, t['nonclass'].get(BATTLE_ORDERS, 0) + (model['skills'].get(BATTLE_ORDERS, 0)))
    return 35 + 3 * (lv - 1) if lv else 0


def pct_fp(v, pct):
    """The game's percent step on a 1/256 fixed-point value: v + (v // 100) x pct (the hundredth is truncated
    first). Measured in 1.14d: generated MockHigh 1572480 (the exact product said 1572500.1), FunkyXXX 1048560
    (said 1048576); the v // 100-exact funkies stay at 1048576."""
    return v + (v // 100) * pct


def charm_swap(model):
    """The model after the planned charm swap: the regular stash charms take the places of inventory Ith charms.
    None when there is nothing to swap."""
    stash = model.get('stash_units') or []
    ith = [u for u in model['units'] if u.kind == 'charm' and u.ith]
    n = min(len(stash), len(ith))
    if not n:
        return None
    out = {id(u) for u in ith[:n]}
    return dict(model, units=[u for u in model['units'] if id(u) not in out] + stash[:n], stash_units=[],
                stash_regular=len(stash) - n, stash_ith=model.get('stash_ith', 0) + n)


def mana_of(model, t, bo=False, energy=False):
    complete = len(t.get('complete_sets', ()))
    fallback = 0
    if not model.get('set_tables', (None, None, ()))[2]:
        ids = model['set_ids'][None] | model['set_ids'][t['side']]
        if all(i in ids for i in SIGON_SET_IDS):
            complete = 1
            fallback = SET_BONUS
    v = model['base_mana_raw']
    if energy and model['cls'] < 7:
        v += int(model.get('stat_points', 0) * Fraction(MANA_PER_ENERGY[model['cls']]) * 256)
    v += 256 * (t['T'].get(9, 0) + fallback)
    v = pct_fp(v, t['T'].get(77, 0) + (bo_pct(model, t) if bo else 0))
    if model['cls'] < 7:          # item Energy (stat 1) adds after the % boost (in game: 1000 base, +50%, +90 Energy
        v += int(t['T'].get(1, 0) * Fraction(MANA_PER_ENERGY[model['cls']]) * 256)   # sorceress -> 1680)
    return Fraction(v, 256), bool(complete)


def life_of(model, t, bo=False):
    T = t['T']
    oak = t['aura_lv'].get(OAK, 0)
    vit_life = {0: 3, 1: 2, 2: 2, 3: 3, 4: 4, 5: 2, 6: 3}.get(model['cls'], 2)
    v = pct_fp(model['base_life_raw'] + 256 * T.get(7, 0), T.get(76, 0) + oak_pct(oak) + (bo_pct(model, t) if bo else 0))
    return Fraction(v + 256 * vit_life * T.get(3, 0), 256)   # item Vitality adds after the % (in game, like Energy)


def solve_fp(target, pct, exact):
    """Smallest fixed-point X with pct_fp(X, pct) == 256 x target (exact) or floor(pct_fp / 256) == target."""
    T = 256 * Fraction(target)
    if T.denominator != 1:
        return None
    return _solve_fp_int(int(T), pct, exact)


def _solve_fp_int(T, pct, exact):
    m = 100 + pct
    if m <= 0:
        return None
    q0 = T // m
    for q in (q0 - 1, q0, q0 + 1):                      # pct_fp(100 q + r) = q m + r, 0 <= r < 100
        if q < 0:
            continue
        r = max(0, T - q * m)
        if r > 99:
            continue
        v = q * m + r
        if v == T or (not exact and T <= v < T + 256):
            return 100 * q + r
    return None


HOLY_SHIELD = 117


def holy_shield_dmg(lvl):
    """Holy Shield's Smite damage (min, max) at a skill level, from the 1.14d skills.bin row: MinDam 3 / MaxDam 6 plus
    2 / 3 / 4 / 4 / 4 per level in the level brackets 2-8, 9-16, 17-22, 23-28, 29+ (HitShift 8: whole points).
    Level 1: 3-6, level 20: 57-60. 0: none."""
    if lvl <= 0:
        return 0, 0
    v = 3
    for step, lo, hi in ((2, 1, 8), (3, 8, 16), (4, 16, 22), (4, 22, 28), (4, 28, None)):
        n = (lvl if hi is None else min(lvl, hi)) - lo
        if n > 0:
            v += step * n
    return v, v + 3


def smite_of(model, t):
    """Smite damage (PvM min, max) with the equipped shield: (shield min / max + Holy Shield min / max + Damage) x
    (100 + 15 x slvl + str%) / 100. Only the shield's own range, Holy Shield, +Damage (111), strength and the Smite
    level count (in game; +min / +max lines do not). Holy Shield (cast before the duel, level = hard points + item
    + skills, at most 99): the game's Smite (1.13c D2Game SrvDo150) adds the damage of the skill level stored in
    the holyshield state's own stat list to the shield's range BEFORE the Smite % multiplier; the NV state alone
    (stat 98 = 101 on an item) has no such stat list and adds nothing."""
    T, lvl = t['T'], model['level']
    shield = model['shields'].get(t['side']) or model['shields'].get(None)
    smin, smax = (shield_dmg(shield) if shield else None) or (0, 0)
    # effective level at most 99, like BO (bo_pct): clone-45' two Smite 63 lines give a capped 8382830, not 8462500
    slvl = min(99, t['nonclass'].get(SMITE, 0) + (model['skills'].get(SMITE, 0)))
    # str/lvl counts with its fraction (the game: a floored strength put a max Smite 1 str over the roll)
    strength = model['base_str'] + T.get(0, 0) + Fraction(T.get(220, 0) * lvl, 8)
    mult = 100 + 15 * slvl + strength
    hs_lvl = min(99, t['nonclass'].get(HOLY_SHIELD, 0) + model['skills'].get(HOLY_SHIELD, 0))
    hmin, hmax = holy_shield_dmg(hs_lvl)
    smin, smax = smin + hmin, smax + hmax
    # +min damage (stat 21) does not reach Smite (duel 2026-11-22: hits spread over the whole shield range with it)
    lo = (smin + T.get(111, 0)) * mult // 100
    hi = (smax + T.get(111, 0)) * mult // 100       # +min / +max damage lines do not reach Smite: only +Damage (111)
    lo, hi = int(lo), int(hi)
    return dict(shield=shield, slvl=slvl, strength=float(strength), mult=mult, min=lo, max=hi, hs_lvl=hs_lvl,
                hs_min=hmin, hs_max=hmax)


GOOD, WARN, BAD, INFO = 'good', 'warn', 'bad', 'info'


def defense_targets(plan):
    """The generator's requested totals, including the automatic absorb thresholds."""
    o = plan['o']
    dr = o['dr_total']
    if dr is None:
        dr = len(plan['lists']) * max(0, min(line_max(34), int(o['dr'])))
    targets = {'dr': dr, 'dr_pct': o['dr_pct']}
    for name, *_ in ELEMENTS:
        targets['pierce_' + name] = o['pierce' if name == 'cold' else 'pierce_' + name]
        targets['res_' + name] = o['res_' + name]
        targets['abs_' + name] = o['abs_' + name] or o['absorb'].get(name, {}).get('need', 0)
    targets.update((key, o[key]) for key in SWITCH_RES_KEYS.values() if o.get(key) is not None)
    return targets


def defense_checks(stats, level, absorbs, targets, side=None):
    """Actual versus target on the selected weapon side."""
    def row(key, label, actual, suffix='', detail='', minimum=False):
        target = targets[key]
        ok = actual >= target if minimum else actual == target
        return ('target_' + key, label, f'{_num(actual)}{suffix} / {_num(target)}{suffix} target{detail}',
                GOOD if ok else WARN)

    yield row('dr', 'Flat damage reduction', stats.get(34, 0))
    yield row('dr_pct', 'Physical resist', stats.get(36, 0), '%')
    for name, flat, mx, rl, _, _ in ELEMENTS:
        label = ELEMENT_LABELS[name]
        yield row('pierce_' + name, f'{label} pierce', stats.get(PIERCE_STATS[name], 0), '%')
        raw = element_res_total(stats.get(flat, 0), stats.get(rl, 0), level)
        effective = element_res(stats.get(flat, 0), stats.get(rl, 0), level, stats.get(mx, 0))
        if side != 'B' or SWITCH_RES_KEYS[name] not in targets:
            yield row('res_' + name, f'{label} resist', raw, '%', f' ({effective}% effective in Hell)', minimum=True)
        total = absorbs.get(name, {}).get('total', 0)
        yield row('abs_' + name, f'{label} absorb', total, minimum=True)
    if side == 'B':
        for name, flat, cap, per_level in RESISTANCES:
            key = SWITCH_RES_KEYS[name]
            if key in targets:
                effective = element_res(stats.get(flat, 0), stats.get(per_level, 0), level, stats.get(cap, 0))
                yield row(key, f'{ELEMENT_LABELS[name]} resist', max(HELL_RES, min(RES_HARD_CAP, effective)),
                          '%', ' in Hell')


def open_wounds_damage_per_second(clvl, player_divisor=1):
    """HP/s for an active bleed. Player hits divide fixed-point damage per frame by 4 (melee) or 8 (missile)."""
    for max_level, slope, offset in ((15, 9, 31), (30, 18, -104), (45, 27, -374), (60, 36, -779)):
        if clvl <= max_level:
            damage_per_frame = slope * clvl + offset
            break
    else:
        damage_per_frame = 45 * clvl - 1319
    return Fraction((damage_per_frame // player_divisor) * 25, 256)


def analyze(model, side=None, bo=False, energy=False, *, targets=None):
    """Computed values and colour-coded checks of a character model: dict(values, checks=[(key, label, text,
    status)]). Covers mana band / funky, TK ratio, off-screen, regen vs roll-over, life, smite vs cap, aura
    sources and levels, Prayer heal / drain vs regen, stun vs stability, lists and file size. bo / energy: the
    in-game values after casting Battle Orders / spending the unspent attribute points on Energy."""
    t = totals(model, side)
    T = t['T']
    tk = model['skills'].get(TELEKINESIS, 0) if model['cls'] == 1 else 0
    target_tk = model.get('target_tk', tk if model['cls'] == 1 else TK_DEFAULT)
    mana, full = mana_of(model, t, bo, energy)
    b = band_info(mana, tk)
    warmth = warmth_pct(model['skills'].get(WARMTH, 0) if model['cls'] == 1 else 0)
    med = t['aura_lv'].get(MEDITATION, 0)
    regen = T.get(27, 0) + warmth + (meditation_pct(med) if med and MEDITATION in t['sources'] else 0)
    cap = regen_cap(mana)
    life = life_of(model, t, bo)
    sm = smite_of(model, t)
    pvp = Fraction(sm['max']) * PVP / 2
    prayer_lv = t['aura_lv'].get(PRAYER, 0)
    prayer_src = sum(t['sources'].get(PRAYER, {}).values())
    heal_s = prayer_heal(prayer_lv) * prayer_src / 2 if prayer_src else 0
    drain_s = float(prayer_drain(prayer_lv)) * prayer_src / 2 if prayer_src else 0
    regen_s = float(mana) / 120 * (100 + regen) / 100
    stun = [(k, lv, c) for k, sk, lv, c in t['ctc'] if sk == STUN and k in (195, 198)]
    deli = [(k, lv, c) for k, sk, lv, c in t['ctc'] if sk == DELIRIUM and k in (195, 198)]
    stun_total = sum(c for _, _, c in stun)
    hf_lv = t['aura_lv'].get(HOLY_FREEZE, 0)
    hf_src = sum(t['sources'].get(HOLY_FREEZE, {}).values())
    hf_dmg = holy_freeze_dmg(hf_lv) * (100 + T.get(331, 0)) / 100 if hf_lv else 0
    hf_top = holy_freeze_dmg(hf_lv, True) * (100 + T.get(331, 0)) / 100 if hf_lv else 0
    v = dict(mana=mana, full_set=full, tk=tk, band=b, regen=regen, regen_cap=cap, warmth=warmth, meditation=med,
             life=life, smite=sm, smite_pvp=pvp, prayer_level=prayer_lv, prayer_sources=prayer_src,
             prayer_heal_s=heal_s, prayer_drain_s=drain_s, regen_s=regen_s, stun=stun, stun_total=stun_total,
             delirium=deli, aura_levels={AURA_NAMES.get(k, str(k)): x for k, x in t['aura_lv'].items()},
             sources={AURA_NAMES.get(k, str(k)): dict(x) for k, x in t['sources'].items()},
             hf_per_source=hf_dmg, hf_sources=hf_src, lists=t['lists'], size=model['size'], side=t['side'],
             dtm=T.get(114, 0), dr=T.get(34, 0), dr_pct=T.get(36, 0), units=len(t['units']))
    v['dtm_hpj'] = dtm_ceiling(mana, v['dr'], 0, target_tk)
    v['dtm_lpj'] = dtm_ceiling(mana, v['dr'], prayer_drain(prayer_lv) if prayer_src else 0, target_tk)
    es = Fraction(max(0, min(99, int(model.get('es', ES_PCT)))), 100)     # the target ES% (saves: 95, ES 99)
    v['es'] = es
    v['dtm_need'] = dtm_need(es, target_tk, v['dr'], v['dr_pct'])
    thl, bal = t['aura_lv'].get(THORNS, 0), t['aura_lv'].get(BARBS, 0)
    v['thorns_return'] = thorns_return(thl, bal, v['dr'], v['dr_pct']) if thl or bal else None
    v['thorns_return_es'] = thorns_return(thl, bal, v['dr'], v['dr_pct'], es) if thl or bal else None
    v['thorns_dtm'] = thorns_dtm(v['thorns_return_es'], es, target_tk) if thl or bal else None
    v['absorb_lvl'] = sum(T.get(k, 0) for k in (234, 235, 236))
    clvl = model['level']
    raws, on_charm = {}, 0                      # by time: raw fields summed by the game, nothing from charms
    for u in t['units']:
        for sid, p, x in u.lines():
            if sid in (288, 289, 290):
                if u.kind in ABS_TIME_KINDS:
                    raws.setdefault(sid, []).append(x)
                else:
                    on_charm += 1
    tv = {sid: sum(abs_time_value(x) for x in r) for sid, r in raws.items()}     # the lines add (user 2026-12-06)
    v['absorb_time'] = sum(tv.values())
    v['absorb_time_lines'] = (sum(len(r) for r in raws.values()), on_charm,
                              sum(abs_time_value(x) for r in raws.values() for x in r))
    v['absorb'] = {}
    for name, flat, mx, rl, al, at in ELEMENTS:
        lvl = Fraction(T.get(al, 0) * clvl, 8)
        fa = T.get(ABS_FLAT_ID[name], 0)
        if not lvl and not tv.get(at) and not fa:
            continue
        res = element_res(T.get(flat, 0), T.get(rl, 0), clvl, T.get(mx, 0))
        v['absorb'][name] = dict(res=res, need=absorb_need(res), lvl=lvl, time=tv.get(at, 0), flat=fa,
                                 total=lvl + tv.get(at, 0) + fa)
    ab = max([a['total'] for a in v['absorb'].values()] or [0])
    v['best_mana'] = best_mana(target_tk, ab) if ab else None
    C = list(defense_checks(T, clvl, v['absorb'], targets, t['side'])) if targets is not None else []

    def add(key, label, text, status):
        C.append((key, label, text, status))

    if b['funky']:
        how = 'stable, q even' if b['stable'] else 'UNSTABLE, q odd'
        frac = not b['exact'] and (bo or not bo_pct(model, t))      # a funky must be EXACT (x256 fixed point, low 8 bits 0)
        add('mana', 'Mana', f"{_num(mana) + ('.000' if b['exact'] else '')}  FUNKY zero (k={b['band']}, {how})"
            + (f"  FRACTION .{int(mana % 1 * 1000):03d}: not exact" if frac else ''),
            BAD if frac else GOOD if b['stable'] else WARN)
    elif b['good']:
        add('mana', 'Mana', f"{_num(mana)}  good band {b['band']} ({b['band'] * b['width']}-"
            f"{(b['band'] + 1) * b['width'] - 1}), {_num(b['to_roll'])} below the roll", GOOD)
    else:
        add('mana', 'Mana', f"{_num(mana)}  BAD band {b['band']} (negative capacity: shield gives damage)", BAD)
    add('tk', 'Telekinesis', f"TK {tk} -> q {b['q']}, ratio {float(b['ratio']):.4g}, band width {b['width']}"
        + ('' if model['cls'] == 1 else ' (TK / ES need a Sorceress)'), INFO if model['cls'] == 1 else WARN)
    add('offscreen', 'Off-screen mana', _num(b['offscreen']), GOOD if b['offscreen'] > 0 or b['funky'] else BAD)
    add('setbonus', 'Complete sets', str(len(t['complete_sets']) or int(full)), INFO)
    bp, pts = bo_pct(model, t), model.get('stat_points', 0)
    v.update(bo_pct=bp, stat_points=pts, mana_nobo=mana_of(model, t)[0])
    if (bp and not bo) or (pts and not energy):
        m2, _ = mana_of(model, t, True, True)
        b2 = band_info(m2, tk)
        st2 = 'funky' if b2['funky'] else f"good band {b2['band']}" if b2['good'] else f"BAD band {b2['band']}"
        frac2 = b2['funky'] and not b2['exact']
        add('ingame', 'After BO + Energy', f'{_num(m2)} ({st2}) with BO +{bp}% and {pts} attribute(s) in Energy '
            '(the clones: "cast BO, shift-click the attributes into Energy")' + (' FRACTION: not exact' if frac2 else ''),
            BAD if frac2 else INFO)
    if bo and bp:
        m0, _ = mana_of(model, t)
        add('mana_nobo', 'Mana without BO', f'{_num(m0)} (the mana above counts BO +{bp}%)', INFO)
    st = GOOD if regen <= cap else BAD
    if st == GOOD and cap - regen > max(300, cap // 20):
        st = WARN
    add('regen', 'Mana regen', f"{regen}% of cap {cap}% (Warmth {warmth}%, Meditation lvl {med}"
        f"{', ' + str(sum(t['sources'].get(MEDITATION, {}).values())) + ' source(s)' if med else ''})"
        + ('  ROLL-OVER' if regen > cap else ''), st)
    add('life', 'Life', _num(life), BAD if life >= ROLL else WARN if life > 7900000 else GOOD)
    after = charm_swap(model)
    if after:
        ta = _totals(after, side)
        ma, la = mana_of(after, ta, bo, energy)[0], life_of(after, ta, bo)
        ba = band_info(ma, tk)
        frac = ba['funky'] and not ba['exact'] and (bo or not bo_pct(after, ta))
        add('swap_mana', 'Mana after charm swap', f"{_num(ma)} ("
            + ('funky' if ba['funky'] else f"good band {ba['band']}" if ba['good'] else f"BAD band {ba['band']}")
            + f"), off-screen {_num(ba['offscreen'])}" + (' FRACTION: not exact' if frac else ''),
            BAD if frac or not (ba['funky'] or ba['good']) else GOOD)
        if C[-1][3] == GOOD:                        # the mana now is only the state before the swap: no alarm
            C[:] = [(k, lab, txt + ' - before the charm swap', WARN) if k in ('mana', 'offscreen') and st == BAD
                    else (k, lab, txt, st)
                    for k, lab, txt, st in C]
        add('swap_life', 'Life after charm swap', _num(la), BAD if la >= ROLL else WARN if la > 7900000 else GOOD)
    st = BAD if sm['max'] > ROLL else WARN if sm['max'] < ROLL * 0.95 else GOOD
    hs = f", Holy Shield {sm['hs_lvl']} +{sm['hs_min']}-{sm['hs_max']}" if sm['hs_lvl'] else ''
    add('damage', 'Smite damage', f"PvM {sm['min']}-{sm['max']} (lvl {sm['slvl']}, str {sm['strength']:g}, "
        f"shield {shield_label(sm['shield']) if sm['shield'] else '-'}{hs}); PvP after DR {float(pvp):.0f} / cap "
        f"{float(DMG_CAP_PVP):.0f}; spread {float((sm['max'] - sm['min']) * PVP):.0f} PvP before DR",
        st if sm['slvl'] else INFO)
    ow = min(100, T.get(135, 0))
    if ow > 0:
        pvm_ow, melee_ow, missile_ow = (float(open_wounds_damage_per_second(clvl, d)) for d in (1, 4, 8))
        add('ow_damage', 'Open Wounds damage/s',
            f'{ow}% on hit; {pvm_ow:.2f} PvM, {melee_ow:.2f} melee PvP, {missile_ow:.2f} ranged PvP', INFO)
        add('ow_formula', 'Open Wounds formula', 'community formula, unverified in game', INFO)
    for aid, kinds in sorted(t['sources'].items()):
        n = sum(kinds.values())
        lv = t['aura_lv'].get(aid, 0)
        name = AURA_NAMES.get(aid, str(aid))
        kt = ', '.join(f'{k} {c}' for k, c in sorted(kinds.items()))
        note = ' (stacking: one aura)' if aid in STACKING else ''
        status = INFO
        if aid == PRAYER:
            status = GOOD if set(kinds) == {'charm'} else WARN
        elif aid in (THORNS, MEDITATION):
            status = GOOD if n == 1 else WARN
        elif aid in (HOLY_FREEZE,):
            status = GOOD if 3 <= n <= 7 else INFO
        add(f'aura_{aid}', f'{name} sources', f'{n} ({kt}), level {lv}{note}', status)
    passive = {k: x for k, x in t['aura_lv'].items() if k not in t['sources']}
    if passive:
        add('aura_passive', 'Passive aura levels', ', '.join(f'{AURA_NAMES.get(k, k)} {x}' for k, x in
                                                             sorted(passive.items())), INFO)
    if hf_lv:
        add('hf', 'Holy Freeze per source', f'{hf_dmg:.0f}-{hf_top:.0f} PvM x {hf_src} source(s); PvP max '
            f'{hf_top * 0.17:.0f} of cap {ROLL * 0.17:.0f}',
            BAD if hf_top > ROLL else GOOD)      # user: aura damage caps like smite (x 0.17 PvP, no DR%)
    for aid in (HOLY_FIRE, HOLY_FREEZE, HOLY_SHOCK):             # damage per source and over all sources
        lv, n = t['aura_lv'].get(aid, 0), sum(t['sources'].get(aid, {}).values())
        if not lv or not n:
            continue
        mp = T.get(MASTERY_STAT[aid], 0)
        try:
            lo, hi = aura_damage(aid, lv, mp)
        except PlanError:
            continue
        v.setdefault('aura_damage', {})[AURA_NAMES[aid]] = (lo, hi, n)
        add(f'auradmg_{aid}', f'{AURA_NAMES[aid]} damage', f'{lo}-{hi} PvM per source (level {lv}, mastery {mp}%) x {n} '
            f'source(s) = {hi * n} max in total; per source vs the roll {ROLL}', BAD if hi > ROLL else GOOD)
    thorns_sources = sum(t['sources'].get(THORNS, {}).values())
    if thl and thorns_sources:
        damage = thorns_return(thl, 0, v['dr'], v['dr_pct'], es)
        v.setdefault('aura_damage', {})[AURA_NAMES[THORNS]] = (damage, damage, 1)
        add(f'auradmg_{THORNS}', 'Thorns damage', f'{_num(damage)} returned per source (level {thl}, '
            f'capped incoming hit); {thorns_sources} source(s) stack into one aura',
            GOOD if thorns_safe(thl, 0, v['dr'], v['dr_pct'], es) else WARN)
    if prayer_src:
        add('prayer', 'Prayer per second', f'Prayer {prayer_lv} x {prayer_src} source(s): heal {heal_s:.0f}, drain '
            f'{drain_s:.0f} (1 + 0.1875 (L - 1) per source per 2 s) vs regen {regen_s:.0f} mana/s',
            GOOD if drain_s < regen_s else WARN)
    if v['dtm_lpj'] is not None and v['dtm']:
        nd = v['dtm_need']
        add('dtm_cap', 'Damage to mana ceiling', f"DTM {v['dtm']}% vs max HPJ {float(v['dtm_hpj']):.0f}% / LPJ "
            f"{float(v['dtm_lpj']):.0f}% (a capped hit must not roll the mana over); "
            f"TK {target_tk} refill {float(nd or 0):.0f}%"
            + ('' if v['dtm'] <= v['dtm_lpj'] else ' - TOO HIGH: a capped hit gives back more mana than the room to '
               'the wrap point'), GOOD if v['dtm'] <= v['dtm_lpj'] else BAD)
    if v['thorns_return'] is not None:
        r, re_ = v['thorns_return'], v['thorns_return_es']
        safe = thorns_safe(thl, bal, v['dr'], v['dr_pct'], es)
        alone = bal and thorns_safe(thl, 0, v['dr'], v['dr_pct'], es)
        add('thorns_return', 'Thorns + Barbs return', f"Thorns {thl} + Barbs {bal}: {float(re_):.0f} per capped hit "
            f"(DR {v['dr']}, DR% {min(DR_PCT_CAP, v['dr_pct'])})"
            + ('' if safe else ' ROLLED OVER / NOT SAFE')
            + (' - Thorns alone is safe: Barbs 0 saves the lines' if alone else '')
            + (f"; {float(v['thorns_dtm']):.0f} mana damage per hit on the target (TK {target_tk})"
               if safe else ''), GOOD if safe else WARN)
    n_t, n_c, face = v['absorb_time_lines']
    if n_c:
        add('abs_time', 'Absorb by time', f"{n_c} line(s) on charms absorb nothing in game; put by-time absorb on "
            "gear or a jewel", WARN)
    if v['absorb'] or v['absorb_time']:
        parts, short = [], []
        for name, a in v['absorb'].items():
            if a['res'] <= HELL_RES:
                parts.append(f"{name} {float(a['total']):.0f} (no resist: need {float(a['need']):.0f} out of reach)")
                continue
            ok = a['total'] >= int(a['need'])
            parts.append(f"{name} {float(a['total']):.0f} / need {float(a['need']):.0f} at res {a['res']}"
                         f" (clvl {float(a['lvl']):.0f} + by time {a['time']})")
            if not ok:
                short.append(name)
        add('absorb', 'Absorb', '; '.join(parts) + (f" - SHORT on {', '.join(short)}: add absorb by time"
                                                    if short else ''), WARN if short else GOOD)
    if v['best_mana'] is not None and not b['funky']:
        safe_m = math.floor(mana) <= v['best_mana']
        add('best_mana', 'Overheal-safe mana', f"{_num(mana)} vs {v['best_mana']} (TK {target_tk}, absorb "
            f"{float(ab):.0f} at -100 res): " + ('the absorb heal cannot overflow the mana' if safe_m
                                                 else 'OVER: the absorb heal can overflow the mana'),
            GOOD if safe_m else WARN)
    if not b['funky'] and mana and math.floor(mana) < MANA_FLOOR_LOW:
        add('mana_floor', 'Mana floor', f"{_num(mana)} is below {MANA_FLOOR_LOW:,}: lower than players go "
            f"(most keep {MANA_FLOOR:,}+)", WARN)
    elif not b['funky'] and mana and math.floor(mana) < MANA_FLOOR:
        add('mana_floor', 'Mana floor', f"{_num(mana)} is below {MANA_FLOOR:,} (some go as low as "
            f"{MANA_FLOOR_LOW:,}; typed values are kept)", WARN)
    own = [(sk, lv) for sk, lv in sorted((t.get('nonclass') or {}).items())
           if lv > 3 and model.get('cls', 9) < 7 and CLASS_FIRST_SKILL[model['cls']] <= sk < CLASS_FIRST_SKILL[model['cls']] + 30]
    if own:                                    # in game: an own-class skill given by an item skill line (stat 97) runs
        add('own_class_oskill', 'Own-class item skills',  # at level 3 (Paladin Holy Shield 20 -> 3); hard points count
            f"{len(own)} class skill(s) of this character come from item skill lines (e.g. skill {own[0][0]} at "
            f"{own[0][1]}): the game runs them at level 3 - use hard points", WARN)
    if T.get(136, 0) or T.get(141, 0):
        add('wasted_cb_ds', 'Crushing Blow / Deadly Strike', f"CB {T.get(136, 0)}%, DS {T.get(141, 0)}%: they do nothing "
            'against players - wasted lines and bits', WARN)
    if T.get(3, 0):
        add('vitality', 'Item Vitality', f"+{T[3]}: a waste of file size for life (use +life / Oak Sage lines)", WARN)
    if T.get(1, 0):
        add('energy', 'Item Energy', f"+{T[1]}: only worth it for an exact mana target (prefer +mana / mana% lines)",
            INFO)
    if stun:
        txt = ', '.join(f"{'att' if k == 195 else 'hit'} {c}% L{lv}" for k, lv, c in stun[:6])
        txt += f', ... ({len(stun)} lines)' if len(stun) > 6 else ''
        # never 100% on a line (lag); more than 10/10 only for funky / sStun builds
        add('stun', 'Stun', f'{txt} (total {stun_total}%)',
            WARN if max(c for _, _, c in stun) >= 100 else GOOD if stun_total <= 20 or b['funky'] else WARN)
    else:
        add('stun', 'Stun', 'none (most stable)', GOOD)
    if deli:
        lv = {x[1] for x in deli}
        add('delirium', 'Delirium attack reset', ', '.join(f"{'att' if k == 195 else 'hit'} {c}% L{l}"
                                                            for k, l, c in deli),
            GOOD if len(deli) >= 2 and len(lv) >= 2 else WARN)
    dz = sum(1 for u in t['units'] for sid, p, x in u.lines() if sid == 98 and p == DOPPLEZON and x)
    v['dopplezon'] = dz
    add('dopplezon', 'NV state Dopplezon (state 63)', f'{dz} line(s)' if dz else 'missing (needed with the '
        'Delirium attack reset)', GOOD if dz else WARN)
    ex = model.get('excess_jewels', 0)
    v['excess_jewels'] = ex
    if ex:
        add('sockets', 'Socketed jewels', f'{ex} jewel(s) beyond the socket count (save field + item_numsockets): '
            'the game drops them, their stats are not counted', BAD)
    if model.get('stash_ith'):
        add('ith_stash', 'Ith charms in the stash', f"{model['stash_ith']}: no effect there, NOT counted - move them into "
            'the inventory by hand', WARN)
    if model.get('stash_regular'):
        add('regular_stash', 'Regular charms in the stash',
            f"{model['stash_regular']}: move into the inventory by hand to apply their stats", INFO)
    add('lists', 'Stat lists', str(t['lists']), GOOD if t['lists'] <= 198 else WARN)
    v['longest'] = t['longest']
    add('lines', 'Lines per list', f"at most {t['longest']} of {LINE_CAP}",
        GOOD if t['longest'] <= LINE_CAP else BAD)       # user: more than 30 lines in one list crash on hover
    add('size', 'File size', f"{model['size']} bytes", GOOD if model['size'] < FILE_LIMIT else BAD)
    return dict(values=v, checks=C)


def _num(x):
    x = Fraction(x)
    if x.denominator == 1:
        return str(x.numerator)
    return f'{float(x):.2f}'


def sides(model):
    """The weapon sides that differ ('A', 'B'), the active one first."""
    have = {u.side for u in model['units'] if u.side}
    act = 'B' if model['active_weapon'] else 'A'
    return [act] + [s for s in ('A', 'B') if s != act and s in have]


# ============================================================================================ generator
# Presets (doc 9.2 + the user's notes). mana: the target; exact: funky (the product must hit it exactly).
# a reference funky: stun 90% at level 63 (never 100: it crashes the game, only by hand), NV states Just Hit + Holy Shield;
# speeds are the DEFAULTS for every preset (IAS -121, FRW 107, FHR -36, FCR -121, NV IAS 0, NV FRW 97)
_FUNKY = dict(stun_lvl=63, holy_shield=True, just_hit=True)
# Thorns / Barbs (user, 2026-11-22): Thorns first - plan() solves the highest Thorns the non-charm lists take (31 per
# list: 4278 on 138 lists, 4898 with the weapon) whose return alone stays a positive hit with the target's ES (form
# 'es', 95%) up and gone (max_thorns); Barbs only when Thorns alone is not safe (pick_barbs), else 0. Neither is a
# preset constant: both follow the DR, DR%, ES% and the list budget. Every preset (funkies and the Aura Killer
# included, user 2026-11-24) defaults to a Thorns setup for max smite.
PRESETS = {
    # TK31 mocks (clones2: clone-02 A / clone-80 B / clone-79 B high, clone-70 / clone-90 B mid, clone-12 /
    # Beginner B low): 7 Holy Freeze sources capped by cold mastery, Thorns + Barbs return, resist by level
    'mock_high': dict(label='Mock High', role='mock', tk=31, mana=1572500, hf_sources=7, hf_level=3100,
                      res_cold=3528, res_fire=3339,
                      note='TK31 high mana in good band 2 (1048576-1572863), capped at the overheal-safe mana: 7 capped '
                           'Holy Freeze, Thorns first (Barbs only if needed), cold / fire resist by level, absorb to need'),
    'mock_mid': dict(label='Mock Mid', role='mock', tk=31, mana=1310719, hf_sources=7, hf_level=3100,
                     res_cold=3528, res_fire=3528, note='TK31 "1.31" mana (off-screen 4194288), 7 capped Holy Freeze'),
    'mock_low': dict(label='Mock Low', role='mock', tk=31, mana=1211974, hf_sources=7, hf_level=3100,
                     res_cold=4158, res_fire=4158, note='TK31 low mana 1.21M, 7 capped Holy Freeze, more resist'),
    # P/T (clone-76, clone-104, clone-87): no holy aura, no stun, high return, all three res/lvl
    'prayer_thorner': dict(label='Prayer/Thorner', role='pt', tk=31, mana=1572863, hf_sources=0, hf_level=0,
                           stun=0, res_cold=3780, res_fire=3780, res_light=3780,
                           target_def=762, itd=True,
                           note='P/T: 1572863 (the PT mana: no enemy aura) capped at the overheal-safe mana, Thorns '
                                'first (Barbs only if needed), no holy aura, no stun, absorb to need'),
    'aura_killer': dict(label='Aura Killer', role='ak', tk=31, mana=1211974, hf_sources=28, hf_level=3100,
                        hf_target=8320000, res_cold=4725, res_fire=4725, res_light=4725,
                        target_def=762, pierce=45390, note='reference clone-05 layout: 28 Holy Freeze sources on '
                                                        'gear jewels at ~8.32M per source, all 40 charms Prayer'),
    # funkies: a reference funky (speeds -121 / -164, FHR -36, stun 90 L63, Delirium, curse res, NV
    # states Just Hit + Holy Shield) on the tested aura plan
    'funky': dict(label='Funky (TK30)', role='funky', tk=30, mana=1048576, exact=True, hf_sources=7, hf_level=3100,
                  stun=90, stun_pct=90, **_FUNKY, note='perfect funky: exactly 1048576.000 at TK30 (q even: stable)'),
    'funky28': dict(label='Funky TK28', role='funky', tk=28, mana=2097152, exact=True, hf_sources=7, hf_level=3100,
                    stun=90, stun_pct=90, **_FUNKY, note='funky zero 2097152 at TK28 (q 4, stable)'),
    'funky26': dict(label='Funky TK26', role='funky', tk=26, mana=3145728, exact=True, hf_sources=7, hf_level=3100,
                    stun=90, stun_pct=90, **_FUNKY, note='funky zero 3145728 at TK26 (q 6, stable)'),
    'funky24': dict(label='Funky TK24', role='funky', tk=24, mana=4194304, exact=True, hf_sources=7, hf_level=3100,
                    stun=90, stun_pct=90, **_FUNKY, weapon=True, dex_bug=True, note='funky zero 4194304 at TK24 (q 8); needs a dex-bug (requirements unmet) socketed '
                                                             'weapon (198 lists) for the exact product'),
    'balance_switch': dict(label='Balance switch', role='mock', tk=31, mana=1572500, mana_b=1211974, hf_sources=7,
                           hf_level=3100, switch='balance', res_cold=3528,
                           note='side A High 1.5725M (capped at the overheal-safe mana, stun shield), weapon switch to side B '
                                'Low 1.21M (no stun)'),
    # clones2: clone-104 / clone-87 "mid mana" P/T 1377236 (TK31): 40 Prayer charms, Thorns
    # 4278 + Barbs 4154 (ours: Thorns first, Barbs only if needed), no holy aura, no stun
    'pt_mid': dict(label='P/T Mid', role='pt', tk=31, mana=1377236, hf_sources=0, hf_level=0,
                   stun=0, res_cold=2898, res_fire=2898, res_light=2898, target_def=762, itd=True,
                   note='clone-104 mid-mana Prayer/Thorner: 1377236, Thorns first, no holy aura, '
                        'no stun'),
    # clone-45 / clone-09 / clone-32 hosts: high mana, Host position (DTM 500, no stun), Thorns first
    'host': dict(label='Host', role='host', tk=31, mana=1572500, position='Host', hf_sources=7, hf_level=3100,
                 res_cold=5166, res_fire=5166, cbf=True,
                 note='Host (clone-45 / clone-09 / clone-32): high mana (overheal-safe cap), no stun, 7 capped Holy Freeze, '
                      'Thorns first, resist by level (no absorb by time)'),
}
PRESET_ORDER = ('mock_high', 'mock_mid', 'mock_low', 'prayer_thorner', 'aura_killer', 'funky', 'funky28',
                'funky26', 'funky24', 'balance_switch', 'pt_mid', 'host')
# user (2026-11-20): TK31 mocks sit between 1.21M and 1.57M; the mana is picked by the enemy's aura: high aura ->
# low mana, low aura -> high mana (to push the enemy's mana to the zero), no aura (a PT, not PTA) -> 1572863
ENEMY_AURA_MANA = {'none': 1572863, 'low': 1572500, 'mid': 1310719, 'high': 1211974}
TK31_RANGE = (1210000, 1572863)
# reference clone-05 / clone-41: Holy Freeze ~8.31-8.32M PvM per source (never at the roll point itself)
HF_SOURCE_TARGET = 8320000
# clones2 7-source mocks: 8384065 (clone-90) .. 8389231 per source (cold mastery 43k-82k); the generator aims just
# under the roll (over 8388607 PvM = BAD, the analyzer's rule)
HF_MOCK_TARGET = 8384000
POSITIONS = {'Host': dict(dtm=500, stun=0), 'HPJ': dict(dtm=420, stun=11), 'LPJ': dict(dtm=330, stun=11)}
# level 127: every well-described clones2 mock (per-level stats give 127/8 per point)
# the generator fills the file with target-neutral bulk lines up to FILE_LIMIT - 1 - SIZE_MARGIN bytes
SIZE_MARGIN = 200
DEFAULTS = dict(cls=1, level=127, position='LPJ', life=7300000, damage=Fraction(SMITE_TARGET) * PVP / 2,
                size_budget=FILE_LIMIT - 1 - SIZE_MARGIN,
                # every category the proven clones carry (docs/review/mock-pi-data/clone-profile.txt, CLONE_PROFILE):
                # the clone median unless a preset says otherwise
                thorns=None, thorns_target=0, barbs=None, dtm=None, es=ES_PCT, tk=TK_DEFAULT, holy_shield_cast=0,   # None: solved
                hf_cap=True, hf_target=HF_MOCK_TARGET, thorns_lvl=0, hsk_level=0, hsk_sources=0, hfire_level=0, hfire_sources=0, hfire_target=0, hsk_target=0, hf_mast_pct=0, hsk_mast_pct=0, hfire_mast_pct=0, abs_cold=0, abs_fire=0, abs_light=0, hf_solve=False,
                ias=-121, frw=107, fhr=-36, fcr=-121, nv_ias=0, nv_frw=97,      # IAS 93, FRW 96, FHR 99, FCR 105, 68, 67
                curse_res=511, target_def=381, dodge=127, ow=127,
                 itd=False, cbf=False,
                dr=63, dr_total=None, dr_pct=255, mdr=0, abs_pct=127, abs_flat=0, abs_lvl=True, abs_time=True, replenish=True,
                res_cold=HELL_RES, res_fire=HELL_RES, res_light=HELL_RES, res_flat=0, pierce=0, pierce_fire=0, pierce_light=0,
                stun_lvl=1, holy_shield=False, just_hit=False)

# item skeleton: (role, body, code, Sigon's set item id, socketed with 7 jewels)
GEAR = (('helm', 1, 'ghm ', 36, True), ('armor', 3, 'gth ', 37, True), ('shield', 5, 'tow ', 40, True),
        ('amulet', 2, 'amu ', 35, True), ('ring1', 6, 'rin ', 38, True), ('ring2', 7, 'rin ', 39, True),
        ('gloves', 10, 'hgl ', 35, False), ('boots', 9, 'hbt ', 38, False), ('belt', 8, 'hbl ', 39, False))
WEAPON = ('weapon', 4, 'crs ', 36, True)


def weapon_gear(code):
    """The weapon's skeleton row. A throwing weapon (javelin, throwing knife / axe) has no jewels: the game keeps its
    stack but drops every socketed item (checked in 1.14d, 2026-12-04: Javelin with 7 jewels saved back with 0)."""
    g = gear_table('weapon').get(code)
    return WEAPON[:4] + (not (g and g['stack'] is not None),)


SOCKET_FIELD = {'ghm ': 2, 'gth ': 3, 'tow ': 3, 'crs ': 6}


def socket_field(code):
    """The socket field the save keeps for a gear base: SOCKET_FIELD, else the shield table's (gemsockets capped
    by the type's MaxSock40), else None (unknown base)."""
    if code in SOCKET_FIELD:
        return SOCKET_FIELD[code]
    s = shield_table().get(code) or gear_table('weapon').get(code) or gear_table('armor').get(code)
    return s['field'] if s else None
# the game only keeps as many socketed children as the item has sockets: the save field PLUS item_numsockets (194)
# lines. Every reference mock writes 194 = 8 on the first list of each socketed item (amulet / rings: field 0-1);
# without it the 7 jewels of the amulet / rings (and 4-5 of helm / armor / shield) were lost in game.
SOCKET_STAT = 8
# user (2026-11-20): D2 supports up to 7 sockets without crashing on weapons, shields, body armor, helms, rings and
# amulets (not boots / belts / gloves). The game clamps the save's socket field to the base item's sockets (rings /
# amulets: 0; in game a field of 7 lost the jewels: max mana 438311 instead of 1048576), so the field keeps the base
# count and stat 194 adds the rest up to 7 in total (the clones' "194 = 7 - field")
MAX_SOCKETS = 7
JEWELS = 7
CHARM_COUNT = 40
# Prayer sources the layout can hold: every charm, every gear item and every socketed jewel (a source per unit)
PRAYER_SOURCE_MAX = CHARM_COUNT + len(GEAR) + 1 + JEWELS * (sum(g[4] for g in GEAR) + 1)
ITH_STASH_MAX = 100                  # the form's limit of extra Ith charms; stash_grid() limits the plan


def stash_grid():
    """(columns, rows) of the character's stash from the selected game's tables; 1.14d: 6 x 8."""
    try:
        import mxl_profile
        g = (mxl_profile.active() or {}).get('grids') or mxl_profile.grid_sizes(_data_folder() or '')
        return g['stash']
    except Exception:
        return 6, 8


WEAPON_REQ = {'crs ': (43, 27)}      # str / dex requirement of the weapon base (weapons.txt)
# size tricks of the reference clones (docs/review/mock-pi-data/editor-tricks.txt): socketed jewels are NORMAL
# quality (q2: no 3-bit sub-quality; clone-09, clone-32, Cold, clone-23, clone-52, Prototype) and every
# jewel / charm has no picture field ("no img": 1 flag bit instead of 4; clone-32's 40 charms, clone-83's
# jewel; our rings / amulets already load in game without it). Charms stay superior (no sample has a q2 charm).
JEWEL_QUALITY = 2
CHARM_QUALITY = 3
# target-neutral bulk lines of the clones, written into the room left under the size budget (charms first, then
# jewels, then gear; one line per stat per list): replenish life 33 (the field max: the reference funky / clone notes "replenish
# and DR on almost everything"); the clones' by-time absorb (4194303 = 767 / 767: clone-28, Cold, Assault, clone-52,
# TryToKill*) is now planned to the need (below), Hosts included; in game it works on gear / jewels only, and
# several lines do not add (see ABS_TIME_KINDS): a
# Host gets resist by level first (fire, lightning, cold 63: clone-45 82/82/54 lines, clone-32, clone-64; doc S4 "hosts 66k resist").
# user (2026-11-22): absorb is target-driven (absorb_plan): the need of each element at its Hell resistance, filled
# with absorb by character level (234-236) first, then absorb by time (288-290, one line of at most 767, on gear /
# a jewel) for the rest - "you need by time for absorb to hit the minimum".
# Life, mana, regen, smite, aura and mastery stats stay off: they would move a target.
BULK_REPLENISH = (74, 33)
BULK_HOST_RES = ((230, 63), (231, 63), (232, 63))
DELIRIUM_CHANCE = 127               # chance % of both Delirium lines (attack reset)
AURA_LINE_MAX = 31


class PlanError(Exception):
    """A target the plan cannot reach; key: the form field it belongs to (None: the whole form); limit: the highest
    value of that field the free stat lists hold (None: not known), see fit()."""

    def __init__(self, msg='', key=None, limit=None):
        super().__init__(msg)
        self.key = key
        self.limit = limit


class Slot:
    """One stat list of a unit."""
    __slots__ = ('unit', 'idx', 'lines')

    def __init__(self, unit, idx):
        self.unit, self.idx, self.lines = unit, idx, []

    def has(self, sid, param=None):
        for s, p, _ in self.lines:
            if s == sid and p == param:
                return True
        return False

    def count(self):
        """Lines in the saved list: a socketed gear item's first list also carries the item_numsockets line."""
        return len(self.lines) + (1 if self.idx == 0 and self.unit.socketed else 0)

    def room(self):
        return LINE_CAP - self.count()

    def ok(self, sid, param=None):
        lines = self.lines
        if len(lines) + (1 if self.idx == 0 and self.unit.socketed else 0) >= LINE_CAP:
            return False
        for s, p, _ in lines:
            if s == sid and p == param:
                return False
        return True

    def add(self, sid, value, param=None):
        self.lines.append((sid, param, value))


class PUnit:
    """A unit of the plan: a gear item, a jewel or a charm, with its role for the aura plan."""

    def __init__(self, kind, name, nlists, role='cover', body=None, code=None, set_id=None, parent=None, side=None):
        self.kind, self.name, self.role = kind, name, role
        self.body, self.code, self.set_id, self.parent, self.side = body, code, set_id, parent, side
        self.slots = [Slot(self, i) for i in range(nlists)]
        self.socketed = False
        self.ethereal = False
        self.ith = False
        self.stash = False


# ---------------------------------------------------------------------------------- integer solvers
def solve_mana(target, exact, max_lines, base_lo=4096, base_hi_raw=(1 << 21) - 1, extra_pct=0):
    """Mana = pct_fp(B + 256 (F + 20), P) / 256 with base B in 1/256 steps (<= 8191.996), F = sum of +mana lines
    (<= 223 each), P = sum of mana% lines (<= 53 each), at most max_lines lines of each. exact: the product hits
    the target exactly with an integer base (funky); else floor(mana) == target. Fewest bits, then the base
    nearest 8190. Returns dict(base_raw, flat, pct, mana) or None."""
    best = None
    T256 = 256 * Fraction(target)
    if T256.denominator != 1:
        return None
    T256 = int(T256)
    for P in range(0, 53 * max_lines + 1):
        X = _solve_fp_int(T256, P + extra_pct, exact)      # extra: the Battle Orders %
        if X is None or exact and X % 256:
            continue
        rest = X - 256 * SET_BONUS                          # B_raw + 256 F
        F = max(0, -(-(rest - base_hi_raw) // 256))
        B = rest - 256 * F
        if B < 256 * base_lo:
            continue
        if exact and B % 256:
            continue
        if F > 223 * max_lines:
            continue
        cost = 17 * -(-F // 223) + 15 * -(-P // 53)
        key = (cost, abs(B - 8190 * 256))
        if best is None or key < best[0]:
            best = (key, dict(base_raw=B, flat=F, pct=P, mana=Fraction(pct_fp(X, P + extra_pct), 256)))
    return best[1] if best else None


def solve_regen(mana, warmth_lvl):
    """Single Meditation source as high as possible + one regen% remainder line: total = the roll-over cap."""
    cap = regen_cap(mana)
    w = warmth_pct(warmth_lvl)
    room = cap - w
    if room < 300:
        r = max(0, min(255, room))
        return dict(cap=cap, med=0, pct=r, total=w + r)
    med = (room - 275) // 25
    r = room - meditation_pct(med)
    while r > 255:
        med += 1
        r = room - meditation_pct(med)
    return dict(cap=cap, med=med, pct=r, total=w + meditation_pct(med) + r)


def solve_life(target, base_raw, oak_min, oak_max, max_lines, extra_pct=0, allow_zero=False, seeds=0):
    """Life = (base + sum(+life lines <= 479)) x (100 + Oak Sage %) / 100, never over the target. Oak Sage levels
    are preferred (fewest +life lines first, then the nearest life); L = 0 (no Oak Sage) only when allow_zero and
    nothing else fits, or when oak_max is 0 (the user set Oak Sage to 0)."""
    best = None
    tnum, tden = Fraction(target).numerator, Fraction(target).denominator
    for L in ([0] if allow_zero else []) + list(range(oak_min, oak_max + 1)):
        pct = 100 + oak_pct(L) + extra_pct
        x = (tnum * 256 * 100 - base_raw * pct * tden) // (tden * 256 * pct)       # floor(target 100 / pct - base)
        if x < 0:
            continue
        a = -(-x // 479)
        if a > max_lines:
            continue
        life = Fraction(pct_fp(base_raw + 256 * x, pct - 100), 256)       # the game's percent step
        gap = target - life
        bits = a * line_bits(7) + (max(seeds, -(-L // AURA_LINE_MAX)) * line_bits(151) if L else 0)
        key = (gap >= 1, bits if gap < 1 else float(gap), float(gap) if gap < 1 else bits)   # cheapest exact, else closest
        if best is None or key < best[0]:
            best = (key, dict(oak=L, flat=x, life=life))
    return best[1] if best else None


def solve_smite(target_pvm, level, shield, max_lines, base_str=1023, slvl=63, mode='efficient', hs_lvl=0):
    """Max Smite damage = (shield max + Holy Shield max + sum(+damage lines <= 491)) x (100 + 15 slvl + str%) / 100
    <= target, str = base + sum(str/lvl lines <= 63) x clvl / 8 (with its fraction, like the game and the
    community calculators). Smallest gap, then fewest bits. hs_lvl:
    the Holy Shield level cast before the duel (its damage adds to the shield's range, see smite_of)."""
    smin, smax = shield_dmg(shield)
    hmin, hmax = holy_shield_dmg(hs_lvl)
    smin, smax = smin + hmin, smax + hmax
    cands = []
    tnum = Fraction((target_pvm + 1) * 100) * 8                # mult = M8 / 8 (integers: no Fraction in the loop)
    tn, td = tnum.numerator, tnum.denominator
    m8 = 8 * (100 + 15 * slvl + base_str)
    for S in range(0, 63 * max_lines + 1):
        M8 = m8 + S * level
        D = -(-tn // (td * M8)) - 1 - smax                     # (smax + D) x mult / 100 < target + 1
        if D < 0:
            break
        m = -(-D // 491)
        if m > max_lines:
            continue
        hi = int((smax + D) * M8 // 800)
        cost = 15 * -(-S // 63) + 18 * m
        cands.append((target_pvm - hi, cost, S, D, hi, M8))
    if not cands:
        return None
    if mode == 'max':
        # the largest max under the target, then fewest bits; the min stays the shield's min (+min damage does
        # not reach Smite in game), so hits spread over (smax - smin) x mult / 100 below the max
        gap, cost, S, D, hi, mult = min(cands, key=lambda c: (c[0], c[1]))
        mult = Fraction(mult, 8)
        return dict(str_points=S, dmg=D, max=hi, min=int((smin + D) * mult // 100), mult=mult, min_add=0)
    # efficient: fewest bits among the plans within 0.1% of the target, then the closest
    near = [c for c in cands if c[4] * 1000 >= target_pvm * 999] or cands
    gap, cost, S, D, hi, mult = min(near, key=lambda c: (c[1], c[0]))
    mult = Fraction(mult, 8)
    return dict(str_points=S, dmg=D, max=hi, min=int((smin + D) * mult // 100), mult=mult, min_add=0)


def split(total, per_line):
    """[per_line, per_line, ..., remainder] summing to total (no zero lines)."""
    out = [per_line] * (total // per_line)
    if total % per_line:
        out.append(total % per_line)
    return out


def spread(total, n):
    """total over n lines as evenly as possible (each >= 1 when total >= n)."""
    if n <= 0:
        return []
    b, e = divmod(total, n)
    return [b + 1] * e + [b] * (n - e)


# ---------------------------------------------------------------------------------- the plan
def options(preset='mock_high', **over):
    """Preset values with the user's overrides (None = keep the preset / default)."""
    if preset not in PRESETS:
        raise PlanError(f'unknown preset {preset!r}')
    o = dict(DEFAULTS)
    o.update(PRESETS[preset])
    o['preset'] = preset
    pos = over.get('position') or o['position']
    o['position'] = pos
    o['dtm_position'] = POSITIONS[pos]['dtm']              # the position's DTM floor (plan() solves 'dtm')
    o.setdefault('stun', POSITIONS[pos]['stun'])
    for k, v in over.items():
        if v is not None:
            o[k] = v
    # a mana the user did not type is re-solved by plan(): capped at the overheal-safe mana, re-solved for a TK
    o['mana_auto'] = over.get('mana') is None
    o['mana_b_auto'] = over.get('mana_b') is None
    o['es'] = max(0, min(99, int(o['es'])))
    if PRESETS[preset].get('exact') and over.get('tk') is not None and over.get('mana') is None:
        o['mana'] = (1 << 19) * max(32 - int(o['tk']), 1)     # a funky at another TK: that TK's first funky zero
    o.setdefault('exact', False)
    o.setdefault('dex_bug', False)
    o.setdefault('ith_weapon', False)
    # user: no Prayer aura on a Funky (its mana drain can kill it) - unless a Prayer level or sources are typed by hand
    o['no_prayer'] = o.get('role') == 'funky' and not any(int(over.get(k) or 0) > 0 for k in ('prayer', 'prayer_sources'))
    o['ith_charms'] = max(0, min(ITH_STASH_MAX, int(o.get('ith_charms') or 0)))
    o['ith_inv'] = max(0, min(CHARM_COUNT, int(o.get('ith_inv') or 0)))
    cols, rows = stash_grid()
    if o['ith_inv'] + o['ith_charms'] > cols * rows:
        raise PlanError(f"Stash is full: {o['ith_inv']} regular charms are already there, so at most "
                        f"{max(0, cols * rows - o['ith_inv'])} extra Ith charms fit ({cols} x {rows} cells)",
                        key='ith_charms', limit=max(0, cols * rows - o['ith_inv']))
    if o['ith_weapon']:
        o['weapon'] = True
    o.setdefault('weapon', False)
    o.setdefault('dopplezon', True)
    # Dopplezon morph: a weapon vanishes in the morph, so none is equipped unless the build is a dex-bug build or
    # the weapon is Ith (user rule)
    if o['dopplezon'] and o['weapon'] and over.get('weapon') and not o['ith_weapon']:
        o['dex_bug'] = True         # a weapon asked for by hand in a Dopplezon build: a dex-bug one (requirements
                                    # stay unmet, Smite still works) instead of none (tester: 178 lists for 5242880)
    if o['dopplezon'] and not (o['dex_bug'] or o['ith_weapon']):
        o['weapon'] = False
    o.setdefault('switch', None)
    o['smite_max'] = bool(o.get('smite_max', False))
    o['no_med_weapon'] = bool(o.get('no_med_weapon', False))
    o['ignore_fs'] = bool(o.get('ignore_fs', False))
    o['holy_shield_cast'] = max(0, min(99, int(o.get('holy_shield_cast') or 0)))
    o['shield'] = shield_code(o.get('shield')) if o.get('shield') else SHIELD_DEFAULT
    if o['shield'] != SHIELD_DEFAULT and o['shield'] not in {c for c, _a, _b in shield_bases(int(o['cls']))}:
        raise PlanError(f"shield {o['shield'].strip()}: not a shield {CLASSES[int(o['cls'])]} can use", key='shield')
    for key, kind, default in (('weapon_base', 'weapon', WEAPON_DEFAULT), ('armor_base', 'armor', ARMOR_DEFAULT)):
        o[key] = shield_code(o.get(key)) if o.get(key) else default
        if o[key] != default and o[key] not in gear_bases(kind, int(o['cls'])):
            raise PlanError(f"{kind} {o[key].strip()}: not a {'weapon' if kind == 'weapon' else 'body armor'} "
                            f"{CLASSES[int(o['cls'])]} can use", key=key)
    for k in ('prayer', 'prayer_sources', 'oak', 'med', 'regen'):
        o.setdefault(k, None)                               # None: solved by plan()
    o.setdefault('deli_attack', 63)
    o.setdefault('deli_strike', 62)
    o.setdefault('dopplezon', True)
    o['stun'] = max(0, min(100, int(o['stun'])))
    if over.get('stun') is not None and over.get('stun_pct') is None:
        o['stun_pct'] = None                                # a moved slider replaces the preset's own line %
    o['stun_pct'] = None if o.get('stun_pct') is None else max(0, min(100, int(o['stun_pct'])))
    o['stun_lvl'] = max(0, min(63, int(o['stun_lvl'])))
    for k in ('itd', 'cbf', 'abs_lvl', 'abs_time', 'replenish', 'holy_shield', 'just_hit', 'hf_cap'):
        o[k] = bool(o[k])
    o['level'] = max(99, min(127, int(o['level'])))
    o['tk'] = max(0, min(99, int(o['tk'])))
    o['cls'] = int(o['cls'])
    ea = o.get('enemy_aura')
    if ea:
        if ea not in ENEMY_AURA_MANA:
            raise PlanError(f'enemy aura {ea!r}: one of {", ".join(ENEMY_AURA_MANA)}')
        if o['tk'] >= 31 and not o['exact']:
            o['mana'] = ENEMY_AURA_MANA[ea]
    w = (1 << 19) * max(32 - o['tk'], 1)
    if Fraction(o['mana']).denominator == 1 and o['mana'] % w == 0 and (o['mana'] // w) % 2 == 1:
        o['exact'] = True                                   # a funky zero needs the exact product
    # Battle Orders cast before the duel (clones2 convention: BO 63 + 36 = 99, mana tuned WITH BO): mana and life
    # targets are the BO'd values; 0 = no BO line. Funkies (exact product) default to no BO, like the four TK30
    # reference funkies: their exactness must not hang on the fitted BO % (35 + 3 per level)
    o['bo'] = max(0, min(99, int(o['bo'] if o.get('bo') is not None else 99)))
    o['bo_pct'] = 35 + 3 * (o['bo'] - 1) if o['bo'] else 0
    return o


def _stun_from_slider(s):
    """Stun <-> Stability slider (0 = most stable .. 100 = most stun): % per ctc line (attack and hit)."""
    return 0 if s <= 0 else max(5, min(90, round(s * 0.9)))


def _damage_from_slider(s, target):
    """High stun trades smite damage (community notes: capped smite -> stun <= 10%; <= 600k smite -> 15/15+)."""
    if s <= 30:
        return target
    lo = min(Fraction(target), Fraction(600000) / 2)          # 600k PvP smite, after 50% DR
    return target - (target - lo) * (s - 30) / 70


# stats the proven clones keep on a gear item's own (magic) list or on a charm, never on a set list or a jewel
# (where.py survey of 29 clones: OW / CB / DS, DR%, absorb %, curse res, dodge, CBF, ITD, NV IAS 100% there; IAS,
# FRW, FHR, target defense mostly there); the user: "some stats do not function on set or runeword lists"
MAGIC_ONLY = {93, 96, 99, 105, 67, 68, 109, 116, 135, 136, 141, 35, 36, 142, 143, 144, 145, 146, 147, 148, 149, 338,
              339, 340, 153, 115, 238, 39, 41, 43, 45}
# the form field of a stat total (its highest value comes from the free lists)
STAT_FIELD = {93: 'ias', 96: 'frw', 99: 'fhr', 105: 'fcr', 68: 'nv_ias', 67: 'nv_frw', 109: 'curse_res', 116: 'target_def',
              338: 'dodge', 339: 'dodge', 340: 'dodge', 135: 'ow', 36: 'dr_pct', 35: 'mdr', 142: 'abs_pct', 144: 'abs_pct',
              148: 'abs_pct', 143: 'abs_flat', 145: 'abs_flat', 149: 'abs_flat', 238: 'thorns_lvl', 114: 'dtm',
              331: 'hf_mast_pct', 330: 'hsk_mast_pct', 329: 'hfire_mast_pct', 335: 'pierce', 333: 'pierce_fire',
              334: 'pierce_light', 39: 'res_flat', 41: 'res_flat', 43: 'res_flat', 45: 'res_flat'}
_AURA_KEY = {OAK: 'oak', BARBS: 'barbs', MEDITATION: 'med', HOLY_FREEZE: 'hf_level', HOLY_SHOCK: 'hsk_level',
            THORNS: 'thorns', HOLY_FIRE: 'hfire_level'}


# Source counts are for weapon set I. A switch removes those sources from set II.
SWITCH_AURAS = ((HOLY_FREEZE, 'hf'), (HOLY_SHOCK, 'hsk'), (HOLY_FIRE, 'hfire'), (PRAYER, 'prayer'))
AURA_SWITCH_RULE = ("For competing auras of the same skill, the highest level wins. "
                    "Mock item aura lines supply the equipped level, and source counts track the items that pulse.")


def _aura_roles(o, jewels, counts, reserve=0):
    """Reserve the requested shield jewels before placing any of the shared sources."""
    shield = [u for u in jewels if u.parent.name == 'shield']
    shared = [u for u in jewels if u.side is None]
    custom = {}
    for aid, role in SWITCH_AURAS:
        key = role + '_shield_sources'
        count = o.get(key)
        level = int(o.get(role + '_level_b') or 0)
        if count is None and not level:
            continue
        n = int(count or 0)
        if not o['switch']:
            raise PlanError('Enable the weapon switch to change its auras', key=key if count is not None else role + '_level_b')
        if aid == PRAYER and o['no_prayer']:
            raise PlanError('Funky builds cannot use a Prayer aura', key=key if count is not None else role + '_level_b')
        if not 0 <= n <= min(counts[role], len(shield)):
            raise PlanError(f'{AURA_NAMES[aid]} needs 0–{min(counts[role], len(shield))} shield sources', key=key,
                            limit=min(counts[role], len(shield)))
        for u in shield[:n]:
            u.role = role
        del shield[:n]
        custom[aid] = n, level

    for aid, role in sorted(SWITCH_AURAS[:-1], key=lambda aura: aura[0] not in custom):
        shield_count, _ = custom.get(aid, (0, 0))
        if aid in custom:
            candidates = shared
        else:
            # Keep room for passive Meditation on the switch without moving explicitly assigned sources.
            candidates = [u for u in jewels if u not in shield[:reserve]] + shield[:reserve]
        pool = [u for u in candidates if u.role == 'cover']
        n = counts[role] - shield_count
        if n > len(pool):
            where = 'shared' if aid in custom else 'gear'
            raise PlanError(f'{AURA_NAMES[aid]} needs {n} {where} jewels, {len(pool)} available', key=role + '_sources',
                            limit=shield_count + len(pool))
        for u in pool[:n]:
            u.role = role
    return custom


def _place_aura(aid, total, seeds, pool, level_b=0):
    """Fit an equipped aura into the stat lists while keeping one line per requested source."""
    key = _AURA_KEY.get(aid, 'prayer')
    if total < len(seeds):
        raise PlanError(f'{AURA_NAMES[aid]}: {total} levels for {len(seeds)} sources', key=key)
    targets = seeds + pool
    if level_b:
        shared = [s for s in targets if s.unit.side is None and not s.unit.stash]
        exclusive = [s for s in targets if s not in shared]
        shared_seeds = sum(s in shared for s in seeds)
        lo = max(shared_seeds, total - AURA_LINE_MAX * len(exclusive))
        hi = min(AURA_LINE_MAX * len(shared), total - (len(seeds) - shared_seeds))
        if lo <= hi:
            level = max(lo, min(level_b, hi))
            _place_aura(aid, level, shared[:shared_seeds], shared[shared_seeds:])
            n = len(seeds) - shared_seeds
            _place_aura(aid, total - level, exclusive[:n], exclusive[n:])
            return
    n = max(len(seeds), -(-total // AURA_LINE_MAX))
    if len(targets) < n:
        raise PlanError(f'{AURA_NAMES[aid]}: {total} levels need {n} lists, {len(targets)} free', key=key,
                        limit=AURA_LINE_MAX * len(targets))
    for s, v in zip(targets, spread(total, n)):
        s.add(151, v, aid)


_PLAN_MEMO = {}


def plan(preset='mock_high', name='Mock', **over):
    """_plan, remembered for the same inputs (the page build asks prefill, then Check asks validate: one plan each
    used to be solved twice). A copy is returned, so callers may change it."""
    try:
        import mxl_legit
        tables = bool(mxl_legit.enabled())
    except Exception:
        tables = None
    try:
        key = (preset, name, tables, tuple(sorted((k, repr(v)) for k, v in over.items())))
    except Exception:
        return _plan(preset, name, **over)
    hit = _PLAN_MEMO.get(key)
    if hit is None:
        hit = _plan(preset, name, **over)               # (raises PlanError: nothing is remembered then)
        if len(_PLAN_MEMO) >= 4:
            _PLAN_MEMO.pop(next(iter(_PLAN_MEMO)))
        _PLAN_MEMO[key] = hit
    return copy.deepcopy(hit)


def _plan(preset='mock_high', name='Mock', **over):
    """The whole character as data: units with their stat lists, header values, targets and the expected
    analyzer results. Raises PlanError when a target cannot be hit on the list budget."""
    o = options(preset, **over)
    switch_res = {name: int(o[key]) for name, key in SWITCH_RES_KEYS.items() if o.get(key) is not None}
    for name, target in switch_res.items():
        key = SWITCH_RES_KEYS[name]
        if not o['switch']:
            raise PlanError('Enable the weapon switch to set its resistances', key=key)
        if not HELL_RES <= target <= RES_HARD_CAP:
            raise PlanError(f'Weapon set II resistance must be {HELL_RES}–{RES_HARD_CAP}', key=key)
        o[key] = target
    # damage targets per aura source (user): the level + mastery that reach it with the fewest bits
    o['aura_mast'] = {}
    # one switch per aura ('<aura>_auto'): the level AND mastery that reach the damage per source with the fewest
    # bits, filled in by the solver; off: the level and mastery % as typed (the user: one check box, not two)
    if o.get('hf_auto') is None:                          # older inputs: hf_solve / a typed HF target; the presets
        o['hf_auto'] = bool(o.get('hf_solve') or over.get('hf_target') is not None)   # keep their HF level (cap)
    for k in ('hsk_auto', 'hfire_auto'):
        if o.get(k) is None:
            o[k] = True
    for lk, mk, ak in (('hf_level', 'hf_mast_pct', 'hf_auto'), ('hsk_level', 'hsk_mast_pct', 'hsk_auto'),
                       ('hfire_level', 'hfire_mast_pct', 'hfire_auto')):
        if ak not in over and (over.get(lk) is not None or over.get(mk) is not None):
            o[ak] = False                                 # a level / mastery typed by hand: by hand
    for lk, aid, tk, ak, mk in (('hfire_level', HOLY_FIRE, 'hfire_target', 'hfire_auto', 'hfire_mast_pct'),
                                ('hsk_level', HOLY_SHOCK, 'hsk_target', 'hsk_auto', 'hsk_mast_pct'),
                                ('hf_level', HOLY_FREEZE, 'hf_target', 'hf_auto', 'hf_mast_pct')):
        if o[ak] and int(o[tk] or 0) > 0:
            r = solve_aura_dmg(aid, int(o[tk]))
            if r is None:
                raise PlanError(f'{AURA_NAMES[aid]}: no level reaches a damage of {o[tk]} per source', key=tk)
            if aid == HOLY_FREEZE and not o['hf_sources']:
                o['hf_sources'] = 1
            o[lk] = r['level']
            o['aura_mast'][aid] = r['mast']
            o[mk] = r['mast']                             # shown in the mastery box
        elif not o[ak] and int(o.get(mk) or 0) > 0:       # by hand: the typed mastery %
            o['aura_mast'][aid] = int(o[mk])
    nl_est = sum(6 + (2 * JEWELS if g[4] else 0) for g in list(GEAR)
                 + ([weapon_gear(o['weapon_base'])] if o['weapon'] and not o['ith_weapon'] else [])) \
        + CHARM_COUNT
    for el in ('cold', 'fire', 'light'):                # the typed TOTAL resist -> the per-level sum
        o['rl_' + el] = res_lvl_for(o['res_' + el], o['res_flat'], o['level'])
    gear_a = list(GEAR) + ([weapon_gear(o['weapon_base'])] if o['weapon'] and not o['ith_weapon'] else [])
    nt_est = len(gear_a) + sum(2 * JEWELS for g in gear_a if g[4])      # by time: each item's own list, every jewel list
    o['absorb'] = absorb_plan(o, nl_est, nt_est)
    abs_max = max([a['total'] for a in o['absorb'].values()] or [0])
    if not o['exact']:
        # the overheal-safe mana (absorb heal cannot overflow it): the cap of an auto mana, and the new target when
        # the TK ratio changed (the preset's mana belongs to its own TK)
        best = best_mana(o['tk'], abs_max)
        o['best_mana'] = best
        if best > ROLL:
            raise PlanError(f"TK {o['tk']}: the overheal-safe mana {best} is over the roll point {ROLL}", key='tk')
        moved = tk_ratio(o['tk']) != tk_ratio(PRESETS[preset]['tk'])
        for key in ('mana',) + (('mana_b',) if o['switch'] else ()):
            if o.get(key) is not None and o[key + '_auto']:
                # the default is the mathematically best mana for the absorb / res (the high-mana presets land on
                # it); presets that deliberately run lower (enemy aura mid / high) keep theirs; a typed mana is kept
                o[key] = best if moved else min(o[key], best)
    else:
        o['best_mana'] = None
    if not o['exact']:
        for key in ('mana',) + (('mana_b',) if o['switch'] else ()):
            m = o.get(key)
            if m is None:
                continue
            if o['tk'] >= 31 and not TK31_RANGE[0] <= m <= TK31_RANGE[1]:
                raise PlanError(f'{key} {m}: TK31 mocks sit in {TK31_RANGE[0]}-{TK31_RANGE[1]}', key=key)
            if o['tk'] == 30 and m < 2097153:
                raise PlanError(f'{key} {m}: at TK30 skip the first negative band (the rolling zero 1048576 is '
                                'a protective barrier): use 2097153-3145727', key=key)
    _defaults = (("shield", SHIELD_DEFAULT), ("weapon_base", WEAPON_DEFAULT), ("armor_base", ARMOR_DEFAULT),
                 ("ignore_fs", False), ("ignore_fs", True),
                 ("no_prayer", False), ("no_prayer", True))     # never part of the save
    rng = random.Random(f'{name}/{preset}/{sorted((k, str(v)) for k, v in o.items() if (k, v) not in _defaults)}')
    units = []
    gear = list(GEAR) + ([weapon_gear(o['weapon_base'])] if o['weapon'] else [])
    for role, body, code, sid, sock in gear:
        if role == 'shield':
            code = o['shield']                              # the form's base (Sigon's Guard on it, same lists)
        elif role in ('weapon', 'armor'):
            code = o[f'{role}_base']
        g = PUnit('gear', role, 6, 'cover', body, code, sid, side='A' if body in (4, 5) else None)
        g.ith = role == 'weapon' and bool(o['ith_weapon'])
        units.append(g)
        if sock:
            g.socketed = True
            for j in range(JEWELS):
                k = PUnit('jewel', f'{role}/{j}', 2, 'cover', parent=g, side=g.side)
                k.ith = g.ith
                units.append(k)
    if o['no_prayer']:                  # a Funky's mana drain from a Prayer aura can kill it: no aura sources
        o['prayer_sources'] = 0
    want = CHARM_COUNT if o['prayer_sources'] is None else max(0, int(o['prayer_sources']))
    nps = min(CHARM_COUNT, want)
    extra_src = want - nps                              # the rest sit on gear items and jewels (cover units)
    n_norm = CHARM_COUNT - o['ith_inv']
    charms = [PUnit('charm', f'charm{i}', 1, 'prayer' if i < nps else 'cover') for i in range(CHARM_COUNT)]
    for c in charms[n_norm:]:
        c.stash = True
    ith_charms = [PUnit('charm', f'ith{i}', 1, 'ith') for i in range(o['ith_inv'])]
    stash_ith = [PUnit('charm', f'ithstash{i}', 1, 'ith') for i in range(o['ith_charms'])]
    for c in ith_charms + stash_ith:
        c.ith = True
    for c in stash_ith:
        c.stash = True
    for u in units:
        if u.ith:
            u.role = 'ith'
    units += charms[:n_norm] + ith_charms + charms[n_norm:] + stash_ith       # the stash: regular charms first
    ith_units = [u for u in units if u.ith]
    U = {u.name: u for u in units}
    lists = [s for u in units if not u.ith for s in u.slots]
    nl = len(lists)
    # ---- mana
    mana = solve_mana(o['mana'], o['exact'], nl, extra_pct=o['bo_pct'])
    if mana is None:
        why = []
        if not o['exact'] and o.get('best_mana') and o['mana'] == o['best_mana']:
            why.append('the overheal-safe mana for your absorb values: lower the absorb')
        raise PlanError(f"mana {o['mana']} cannot be hit {'exactly ' if o['exact'] else ''}on {nl} lists"
                        + (f" ({'; '.join(why)})" if why else ''),
                        key='mana')
    # the bulk lines (mana, life, str/lvl, damage: totals fixed by the targets) go on the charms first, then the
    # jewels, then the gear, like the clones (user: "build the bulk from mana% balanced with +223 mana lines" and
    # "you're not adding bulk stats to jewels/charms"); a weapon switch keeps the mana on the shield and its jewels
    # first (side B re-tunes the shield copy)
    pref = sorted(lists, key=lambda s: {'charm': 0, 'jewel': 1}.get(s.unit.kind, 2))
    order = pref if not o['switch'] else sorted(
        lists, key=lambda s: (s.unit.name.rstrip("'") != 'shield'
                              and (s.unit.parent is None or s.unit.parent.name.rstrip("'") != 'shield'),
                              s.unit.kind == 'charm'))      # the shield and its jewels first
    for s, v in zip(order, split(mana['flat'], 223)):
        s.add(9, v)
    for s, v in zip(order, split(mana['pct'], 53)):
        s.add(77, v)
    # ---- regen: Warmth 99, one Meditation source, and a regen% remainder
    warmth = 99 if o['cls'] == 1 else 0
    # against the mana the mock fights with (BO'd): the highest mana has the lowest roll-over cap, so the regen
    # stays under the cap before BO is cast too
    rg = solve_regen(mana['mana'], warmth)
    if o['med'] is not None or o['regen'] is not None:     # the user's Meditation level / regen% line
        room = max(0, rg['cap'] - warmth_pct(warmth))
        if o['med'] is not None:
            med = max(0, int(o['med']))
        elif o['regen'] is None:
            med = rg['med']
        else:                                  # a typed regen line: Meditation fills the rest of the room
            med = max(0, (room - int(o['regen']) - 275) // 25)
            while med and meditation_pct(med) > room - int(o['regen']):
                med -= 1
        if o['regen'] is not None:
            pct = max(0, min(255, int(o['regen'])))
        else:                                  # a typed Meditation: the regen line tops up to the roll-over cap
            pct = max(0, min(255, room - (meditation_pct(med) if med else 0)))
        rg = dict(rg, med=med, pct=pct, total=warmth_pct(warmth) + (meditation_pct(med) if med else 0) + pct)
        if rg['total'] > rg['cap']:
            raise PlanError(f"regen {rg['total']}% is over the roll-over cap {rg['cap']}% (mana would wrap to 0)",
                            key='med' if o['med'] is not None else 'regen',
                            limit=max(0, int(o['med']) + (int(rg['cap']) - int(rg['total'])) // 25) if o['med'] is not None else None)
    shield = U['shield']
    switch_mana = regen_b = None
    shared_med = rg['med']
    if o['switch']:
        shield_lists = [s for s in lists if s.unit is shield or s.unit.parent is shield]
        switch_mana = _solve_switch_mana(o, mana, shield_lists)
        regen_b = solve_regen(switch_mana[2], warmth)
        shared_med = min(shared_med, regen_b['med'])
        if o['no_med_weapon']:
            # no Meditation on the weapon / shield of either set: only the shared source stays, each side makes up
            # the rest of its roll-over cap with mana regen % lines
            for r in (rg, regen_b):
                r.update(med=shared_med, pct=r['total'] - warmth_pct(warmth) - (meditation_pct(shared_med) if shared_med else 0))
    # ---- aura roles: Holy Freeze sources on the shield's jewels (then charms), one Meditation, one Thorns,
    # one Barbs source; every other gear item / jewel is an Oak Sage "cover" (stacking: one aura)
    H = max(0, int(o['hf_sources'])) if o['hf_level'] else 0
    # Holy Freeze sources on gear jewels (shield first), like the reference clone-05; charms stay Prayer
    hf_jewels = [u for r in ('shield', 'helm', 'armor', 'amulet', 'ring1', 'ring2', 'weapon')
                 for u in units if u.kind == 'jewel' and u.parent.name == r and not u.ith]
    HS = max(1, int(o['hsk_sources'] or 0)) if o['hsk_level'] else 0
    HFI = max(1, int(o['hfire_sources'] or 0)) if o['hfire_level'] else 0
    reserve = 0
    if regen_b:
        extra = max(rg['med'], regen_b['med']) - shared_med
        reserve = max(0, -(-extra // AURA_LINE_MAX) - len(shield.slots))
        reserve = -(-reserve // 2)  # Two stat lists per jewel.
    aura_switch = _aura_roles(o, hf_jewels, dict(hf=H, hsk=HS, hfire=HFI, prayer=want), reserve)
    if regen_b and shared_med == 0 and (rg['med'] or regen_b['med']):
        # Keep one source available when only one set should have Meditation.
        seed = next((u for u in hf_jewels if u.parent is shield and u.role == 'cover'), shield)
        seed.role = 'switch_med'
    n_prayer_shield = aura_switch.get(PRAYER, (0, 0))[0]
    for c in charms[:n_prayer_shield]:
        c.role = 'cover'
    if extra_src:               # Prayer beyond the charms: jewels first, then gear items (weapon set I / shared)
        free_src = [u for u in units if u.role == 'cover' and u.name not in ('gloves', 'boots', 'belt') and not u.ith and not u.stash and u.side in (None, 'A')]
        free_src.sort(key=lambda u: u.kind != 'jewel')   # jewels first: they have the fewest lists
        if extra_src > len(free_src):
            raise PlanError(f'Prayer sources {want}: the layout holds {nps + len(free_src)} (the charms plus '
                            f'{len(free_src)} free gear items and jewels)', key='prayer_sources', limit=nps + len(free_src))
        for u in free_src[:extra_src]:
            u.role = 'prayer'
    # ---- Thorns first, Barbs only if still needed (user): against the flat DR the plan writes (one line per list)
    # and the target ES% of the form; a user's Thorns / Barbs stay as typed (the analyzer warns)
    es = Fraction(o['es'], 100)
    n_all = nl
    th_cap = AURA_LINE_MAX * sum(len(u.slots) for u in units if u.kind != 'charm' and not u.ith
                                 and u.role not in ('hsk', 'hfire', 'switch_med', 'prayer'))  # Preserve reserved aura sources.
    dr_per = max(0, min(63, int(o['dr'])))
    # DR (user, 2026-11-24): every list carries the per-list value only at the full 63 (11221 DR); a lower total
    # target ('dr_total') puts lines on just the lists it needs
    set_bonus = plan_set_bonus()
    dr_total = n_all * dr_per if o['dr_total'] is None else int(o['dr_total'])
    if not 0 <= dr_total <= n_all * line_max(34):
        raise PlanError(f'DR total {dr_total}: at most {n_all * line_max(34)} fits on the active lists', key='dr_total',
                        limit=n_all * line_max(34))
    dr_est = dr_total
    if o['thorns_target']:
        result = solve_aura_dmg(THORNS, o['thorns_target'], th_cap // AURA_LINE_MAX,
                                dr=dr_est, dr_pct=int(o['dr_pct']), es=es)
        if result is None:
            raise PlanError(f"Thorns: no safe level returns up to {o['thorns_target']} per source",
                            key='thorns_target')
        o['thorns'] = result['level']
    elif o['thorns'] is None:
        o['thorns'] = max_thorns(th_cap, dr_est, int(o['dr_pct']), es)
    if o['barbs'] is None:
        o['barbs'] = pick_barbs(int(o['thorns']), th_cap, dr_est, int(o['dr_pct']), es)
    U['gloves'].role = 'med'
    if o['thorns']:
        U['boots'].role = 'thorns'
    if o['barbs']:
        U['belt'].role = 'barbs'
    if not o['no_prayer']:        # Ith items vanish: no levels, one Prayer line each keeps their source
        for u in ith_units:
            u.slots[0].add(151, AURA_LINE_MAX, PRAYER)
    by_role = lambda *roles: [s for s in lists if s.unit.role in roles]
    cover_units = [u for u in units if u.role == 'cover']
    # ---- life: +479 lines + Oak Sage on the cover units
    oak_lists = by_role('cover')
    oak_lo, oak_hi = len(cover_units), len(oak_lists) * AURA_LINE_MAX
    oak_zero = False
    if o['oak'] is not None:
        if int(o['oak']) == 0:                 # 0 = no Oak Sage source at all
            oak_lo = oak_hi = 0
        elif not oak_lo <= int(o['oak']) <= oak_hi:
            raise PlanError(f"Oak Sage {o['oak']}: 0 or {oak_lo}-{oak_hi} on {len(cover_units)} sources", key='oak', limit=oak_hi)
        else:
            oak_lo = oak_hi = int(o['oak'])
    else:
        oak_zero = True                        # auto: no Oak Sage only when the (lower) life target needs none
    life_base = (1 << 21) - 1
    life = solve_life(o['life'], life_base, oak_lo, oak_hi, nl, extra_pct=o['bo_pct'], allow_zero=oak_zero,
                      seeds=len(cover_units))
    if life is None and o['life'] < 8191:              # a low target: lower the character's base life (no negative lines)
        pc, lim = (0 if oak_zero else oak_pct(oak_lo)) + o['bo_pct'], int(Fraction(o['life']) * 256)
        lo_b, hi_b = 256, max(256, lim)
        while lo_b < hi_b:                             # the largest base whose percent step stays within the target
            mid = (lo_b + hi_b + 1) // 2
            lo_b, hi_b = (mid, hi_b) if pct_fp(mid, pc) <= lim else (lo_b, mid - 1)
        life_base = max(256, lo_b - 256)                  # one life under: the +life step and the refinement finish it
        oak_hi = oak_lo                                # the base life carries the target; one Oak Sage level
        life = solve_life(o['life'], life_base, oak_lo, oak_hi, nl, extra_pct=o['bo_pct'], allow_zero=oak_zero,
                      seeds=len(cover_units))
    if life is not None and life_base != (1 << 21) - 1:    # low target: the base soaks up what the +life step left over
        pc, lim = oak_pct(life['oak']) + o['bo_pct'], int(Fraction(o['life']) * 256)
        lo_b, hi_b = life_base, max(life_base, lim)
        while lo_b < hi_b:
            mid = (lo_b + hi_b + 1) // 2
            lo_b, hi_b = (mid, hi_b) if pct_fp(mid + 256 * life['flat'], pc) <= lim else (lo_b, mid - 1)
        life_base = lo_b
        life['life'] = Fraction(pct_fp(life_base + 256 * life['flat'], pc), 256)
    if life is not None:
        life['base_raw'] = life_base
    if life is None:
        top = min(ROLL - 1, pct_fp(life_base + 256 * 479 * nl, oak_pct(oak_hi) + o['bo_pct']) // 256)
        if o['life'] > top:
            raise PlanError(f"at most {top}" + (f" with Oak Sage {o['oak']}" if o['oak'] is not None else '')
                            + f' ({nl} stat lists)', key='life', limit=top)
        raise PlanError(f"life {o['life']} cannot be reached", key='life')
    for s, v in zip(pref, split(life['flat'], 479)):
        s.add(7, v)
    # ---- aura levels
    plan_auras = [(OAK, life['oak'], 'cover', ('cover',))] if life['oak'] else []
    if o['barbs']:
        plan_auras.append((BARBS, int(o['barbs']), 'barbs', ('barbs', 'cover')))
    if shared_med:
        plan_auras.append((MEDITATION, shared_med, 'med', ('med', 'barbs', 'cover')))
    hf_mast = 0
    if H:
        plan_auras.append((HOLY_FREEZE, int(o['hf_level']), 'hf', ('hf', 'med', 'barbs', 'cover')))
        if HOLY_FREEZE in o['aura_mast']:
            hf_mast = o['aura_mast'][HOLY_FREEZE]
        elif o['hf_cap']:
            base = Fraction(holy_freeze_dmg(int(o['hf_level']), True))
            tgt = min(ROLL, int(o['hf_target']))
            hf_mast = max(0, math.floor((Fraction(tgt) / base - 1) * 100))
            while base * (100 + hf_mast) / 100 > tgt:
                hf_mast -= 1
            o['hf_mast_pct'] = hf_mast                    # shown in the mastery box
    if HS:
        plan_auras.append((HOLY_SHOCK, int(o['hsk_level']), 'hsk', ('hsk', 'med', 'barbs', 'cover')))
    if o['thorns']:
        plan_auras.append((THORNS, int(o['thorns']), 'thorns', ('thorns', 'hsk', 'hf', 'med', 'barbs', 'cover')))
    if HFI:             # Holy Fire (id 102) sits under every other aura: any of their units hosts its extra levels
        plan_auras.append((HOLY_FIRE, int(o['hfire_level']), 'hfire',
                           ('hfire', 'thorns', 'hsk', 'hf', 'med', 'barbs', 'cover')))
    expect_src = {}
    for aid, total, src_role, allowed in plan_auras:
        seeds = [u for u in units if u.role == src_role]
        if not seeds:
            continue
        expect_src[aid] = len(seeds)
        first = [u.slots[0] for u in seeds]
        pool = [s for s in lists if s.unit.role in allowed and s not in first and s.room() > 0
                and (s.unit.kind != 'charm' or s.unit.role == src_role)]
        if aid == MEDITATION and regen_b:
            pool = [s for s in pool if s.unit.side is None and not s.unit.stash]
        pool.sort(key=lambda s: (s.unit.role != src_role, len(s.lines)))
        _place_aura(aid, total, first, pool, aura_switch.get(aid, (0, 0))[1])
    # A unit's highest aura id supplies its source. Put passive Prayer levels
    # on units already carrying a higher aura to preserve the requested Prayer sources.
    prayer_units = {u for u in units if u.role == 'prayer'
                    or any(sid == 151 and aid > PRAYER for s in u.slots for sid, aid, _ in s.lines)}
    seeds = [u.slots[0] for u in units if u.role == 'prayer']
    prayer_slots = [s for s in lists if s.unit in prayer_units and s not in seeds and s.ok(151, PRAYER)]
    prayer_slots = seeds + prayer_slots
    pr_lv = 0
    if not o['no_prayer']:
        pr_lv = AURA_LINE_MAX * len(prayer_slots) if o['prayer'] is None else int(o['prayer'])
        if not len(seeds) <= pr_lv <= AURA_LINE_MAX * len(prayer_slots):
            raise PlanError(f'Prayer {pr_lv}: {len(seeds)} sources need {len(seeds)}-'
                            f'{AURA_LINE_MAX * len(prayer_slots)} levels', key='prayer', limit=AURA_LINE_MAX * len(prayer_slots))
        _place_aura(PRAYER, pr_lv, seeds, prayer_slots[len(seeds):], aura_switch.get(PRAYER, (0, 0))[1])
    ith_sources = [u for u in ith_units if u.slots[0].lines and not u.stash]
    expect_src[PRAYER] = sum(not s.unit.stash for s in seeds) + len(ith_sources)
    # ---- Prayer drain vs regen (1 + 0.1875 (L - 1) per source per 2 s pulse) and the DTM: at least the position's
    # DTM and the refill the target ES% / TK need (dtm_need), never over the LPJ ceiling (dtm_ceiling with the drain)
    # The drain budget uses the planned loadout after the regular charms are swapped back in.
    nps_all = len(seeds) + sum(u.kind != 'charm' for u in ith_sources)
    drain = prayer_drain(pr_lv) if nps_all else 0
    drain_s = drain * nps_all / 2
    regen_s = mana['mana'] / 120 * (100 + rg['total']) / 100
    if drain_s >= regen_s:
        raise PlanError(f'Prayer {pr_lv} x {nps_all} sources drains {float(drain_s):.0f} mana/s, regen only '
                        f'{float(regen_s):.0f}', key='prayer')
    need = dtm_need(es, o['tk'], dr_est, int(o['dr_pct']))
    ceil = dtm_ceiling(mana['mana'], dr_est, drain, o['tk'])
    if o['dtm'] is None:
        d = max(int(o['dtm_position']), math.ceil(need) if need is not None else 0)
        o['dtm'] = min(d, math.floor(ceil)) if ceil is not None else d
    th_ret = thorns_return(int(o['thorns']), int(o['barbs']), dr_est, int(o['dr_pct']), es) \
        if o['thorns'] or o['barbs'] else None
    dtm_info = dict(need=need, hpj=dtm_ceiling(mana['mana'], dr_est, 0, o['tk']), lpj=ceil,
                    drain_s=drain_s, regen_s=regen_s, prayer_level=pr_lv, prayer_sources=nps_all, thorns_return=th_ret,
                    thorns_dtm=thorns_dtm(th_ret, es, o['tk']) if th_ret is not None else None)
    # ---- regen % remainder on the shield (switch builds tune their two shields below)
    if rg['pct'] and not regen_b:
        tgt = next((s for s in U['shield'].slots if s.ok(27)), None) or U['gloves'].slots[1]
        tgt.add(27, rg['pct'])
    # ---- smite: non-class Smite 63 on the shield + str/lvl + damage lines
    slider = int(o['stun'])
    # the slider trades smite damage only when the user moved it (presets keep the capped smite)
    dmg_target = Fraction(o['damage'])
    if over.get('stun') is not None and over.get('damage') is None:
        dmg_target = _damage_from_slider(slider, dmg_target)
    pvm = min(ROLL, math.floor(dmg_target * 2 / PVP))
    if o.get('smite_max') and over.get('damage') is None:
        pvm = ROLL                                          # max damage: the exact cap, no safety margin
    hs_cast = o['holy_shield_cast']
    sm = solve_smite(pvm, o['level'], o['shield'], nl, mode='max' if o.get('smite_max') else 'efficient', hs_lvl=hs_cast)
    if sm is None:
        raise PlanError('smite target cannot be reached', key='damage')
    sh = U['shield']
    sh.slots[0].add(97, 63, SMITE)
    if not o['no_prayer']:
        sh.slots[1].add(97, 63, PRAYER)
    for i, v in enumerate(split(o['bo'], 63)):              # non-class BO (cast before the duel)
        sh.slots[2 + 3 * i].add(97, v, BATTLE_ORDERS)
    for v in split(hs_cast, 63):                            # non-class Holy Shield (cast before the duel)
        next(s for s in sh.slots if s.ok(97, HOLY_SHIELD)).add(97, v, HOLY_SHIELD)

    def free(sid, param=None):
        return [s for s in pref if s.ok(sid, param)]

    def put(sid, values, param=None, gear_first=True):
        """values over the lists without that line, the least full first (gear and jewels before charms); the
        clones' one-line stats (MAGIC_ONLY) only on a gear item's own (magic) list or a charm."""
        avail = None                                         # the lists without that line: scanned once (only the
        for v in values:                                     # list that takes a value changes between two values)
            if avail is None:
                avail = free(sid, param)
            c = avail
            if sid in MAGIC_ONLY:
                c = [x for x in c if x.unit.kind == 'charm' or x.unit.kind == 'gear' and x.idx == 0]
            else:
                c = list(c)
            if not c:
                raise PlanError(f'stat {sid}: no list with room ({LINE_CAP} lines each)')
            c.sort(key=lambda x: ((x.unit.kind == 'charm') if gear_first else 0, x.count()))
            c[0].add(sid, v, param)
            avail.remove(c[0])

    def room(sid):
        """The lists that can still take one line of that stat (put()'s choice)."""
        return sum(sid not in MAGIC_ONLY or x.unit.kind == 'charm' or x.unit.kind == 'gear' and x.idx == 0 for x in free(sid))

    def capped(sid, total, key, shift=0):
        """A total the free lists cannot hold is refused with the field's highest value (one line of a stat per list)."""
        n, m = room(sid), line_max(sid)
        if total > n * m:
            raise PlanError(f'at most {n * m + shift} ({m} on each of the {n} stat lists with room)', key=key, limit=n * m + shift)

    def signed(total, sid):
        """total over lines within the stat's save range (negative values down to -save add)."""
        if total >= 0:
            return split(total, line_max(sid))
        return [-x for x in split(-total, -line_min(sid))] if line_min(sid) < 0 else []

    for s, v in zip(free(220), split(sm['str_points'], 63)):
        s.add(220, v)
    for s, v in zip(free(111), split(sm['dmg'], 491)):
        s.add(111, v)
    # ---- attack reset: Delirium on attack and on strike at two different levels; stun per the slider
    sh.slots[3].add(195, DELIRIUM_CHANCE, (DELIRIUM << 6) | max(1, min(63, int(o['deli_attack']))))
    sh.slots[3].add(198, DELIRIUM_CHANCE, (DELIRIUM << 6) | max(1, min(63, int(o['deli_strike']))))
    stun = o['stun_pct'] if o['stun_pct'] is not None else _stun_from_slider(slider)   # 100 only when typed
    if stun:                    # clones: one low line on attack and on strike (5-30% at level 0-2; a funky 90% L63)
        sh.slots[4].add(195, stun, (STUN << 6) | o['stun_lvl'])
        sh.slots[4].add(198, stun, (STUN << 6) | o['stun_lvl'])
    # ---- the categories every proven clone carries (CLONE_PROFILE): speeds, NV speeds, curse resist, target
    # defense, dodge / avoid / evade, OW, DR, absorb %, flat absorb, DTM, holy aura mastery
    fixed = [(93, o['ias']), (96, o['frw']), (99, o['fhr']), (105, o['fcr']), (68, o['nv_ias']), (67, o['nv_frw']),
             (109, o['curse_res']), (116, o['target_def']), (338, o['dodge']), (339, o['dodge']), (340, o['dodge']),
             (135, o['ow']), (36, o['dr_pct']), (35, o['mdr']),
             (142, o['abs_pct']), (144, o['abs_pct']), (148, o['abs_pct']),
             (143, o['abs_flat']), (145, o['abs_flat']), (149, o['abs_flat']), (238, o['thorns_lvl']),
             (114, int(o['dtm'])), (331, hf_mast), (335, o['pierce']),
             (333, o['pierce_fire']), (334, o['pierce_light']),
             (329, o['aura_mast'].get(HOLY_FIRE, 0)), (330, o['aura_mast'].get(HOLY_SHOCK, 0))]
    # the set bonus resists come on top in game: offset them so the element lands on the target
    fixed += [(sid, int(o['res_flat']) - set_bonus.get(sid, 0)) for sid in (39, 41, 43, 45)]
    fixed += [(sid, 1) for sid, on in ((115, o['itd']), (153, o['cbf'])) if on]
    for sid, total in fixed:
        if int(total):
            if sid in STAT_FIELD:
                capped(sid, int(total), STAT_FIELD[sid], set_bonus.get(sid, 0) if STAT_FIELD[sid] == 'res_flat' else 0)
            put(sid, signed(int(total), sid))
    if dr_total:
        vals = [dr_per] * n_all if o['dr_total'] is None else split(dr_total, line_max(34))
        slots = [s for s in pref if s.ok(34)]
        if len(vals) > len(slots):
            raise PlanError(f'DR total {dr_total} needs {len(vals)} lists, {len(slots)} free', key='dr_total',
                            limit=line_max(34) * len(slots))
        for s, v in zip(slots, vals):
            s.add(34, v)
    # ---- NV states on one charm: Dopplezon (with the Delirium reset it steadies and speeds the attack), Just Hit
    # and Holy Shield (reference funky)
    nv = [st for st, on in ((DOPPLEZON, o['dopplezon']), (NV_JUST_HIT, o['just_hit']),
                            (NV_HOLY_SHIELD, o['holy_shield'])) if on]
    for st in nv:
        charms[0].slots[0].add(98, 1, st)
    # ---- resist by level per element (sum of the 230 / 231 / 232 values; x clvl / 8 in game)
    for sid, key in ((230, 'rl_cold'), (231, 'rl_fire'), (232, 'rl_light')):
        if int(o[key]) > 0:
            n = room(sid)
            if int(o[key]) > 63 * n:
                top = int(o['res_flat']) + HELL_RES + 63 * n * int(o['level']) // 8
                raise PlanError(f'at most {top} ({n} stat lists with room)', key=key.replace('rl_', 'res_'), limit=top)
            put(sid, split(int(o[key]), 63), gear_first=False)
    if o['weapon'] and o['dopplezon'] and not o['ith_weapon']:
        # Dopplezon morph: a weapon the character can wield blocks Smite; only a dex-bug weapon whose requirements
        # stay unmet (strength / dexterity below the base's) is allowed
        wb = gear_table('weapon').get(o['weapon_base'])
        rs, rd = WEAPON_REQ.get(o['weapon_base']) or ((wb['str'], wb['dex']) if wb else (0, 0))
        dex = 1 + sum(v for u in units for sid, _p, v in (l for sl in u.slots for l in sl.lines) if sid == 2)
        strn = 1023 + sum(v for u in units for sid, _p, v in (l for sl in u.slots for l in sl.lines) if sid == 0)
        if not (dex < rd or strn < rs):
            raise PlanError('Dopplezon: the weapon\'s requirements are met and would block Smite; use no weapon, '
                            'an Ith weapon or a dex-bug weapon with unmet requirements', key='weapon')
    P = dict(o=o, units=units, lists=lists, U=U, mana=mana, regen=rg, life=life, smite=sm, stun=stun,
             hf_mastery=hf_mast, expect_sources=expect_src, name=name, rng_seed=rng.getrandbits(64),
             dmg_target=dmg_target, pvm=pvm, balance=dtm_info, aura_switch=aura_switch, side_b=None)
    if regen_b:
        copies = _switch(P, switch_mana)
        original = [u for u in units if u is shield or u.parent is shield]
        for gear, regen in ((original, rg), (copies, regen_b)):
            _switch_regen(gear, regen, shared_med, warmth,
                          manual=gear is original and (o['med'] is not None or o['regen'] is not None),
                          no_med=o['no_med_weapon'])
        _switch_resistances(P, original, copies, switch_res)
        P['side_b']['regen'] = regen_b
        if rg['med']:
            expect_src[MEDITATION] = 1
    _fill_absorb(P)
    over_cap = [f'{s.unit.name}#{s.idx}' for u in P['units'] for s in u.slots if s.count() > LINE_CAP]
    if over_cap:
        raise PlanError(f"more than {LINE_CAP} lines in {', '.join(over_cap[:4])}")
    return P


def _switch_auras(P, copies):
    """Write the switch shield's aura lines. Passive lines change the level without adding a pulse source."""
    custom = P['aura_switch']
    if not custom:
        return
    for u in copies:
        source = Unit(u.kind, u.name, [s.lines for s in u.slots]).source()
        if source in custom:
            for s in u.slots:
                # Clearing the source also clears its passive lines, which could otherwise become sources.
                s.lines = [line for line in s.lines if line[0] != 151]

    # An explicit level replaces the copied shield's contribution. Read the shared baseline through the
    # Analyzer so stash charms, Ith items, and inactive set lists are treated exactly as in a reopened save.
    configured = {aid: level for aid, (_, level) in custom.items() if level}
    if not configured:
        return
    for u in copies:
        for s in u.slots:
            s.lines = [line for line in s.lines if not (line[0] == 151 and line[1] in configured)]
    shared = totals(model_from_plan(P), 'B')
    for aid, role in SWITCH_AURAS:
        if aid not in configured:
            continue
        level = configured[aid]
        base = shared['aura_lv'].get(aid, 0)
        key = role + '_level_b'
        if not shared['sources'].get(aid):
            raise PlanError(f'{AURA_NAMES[aid]} needs a shared source for a weapon set II level', key=key)
        slots = [s for u in copies for s in u.slots
                 if (u.kind == 'jewel' or s.idx == 0) and s.ok(151, aid)
                 and any(stat == 151 and skill > aid for stat, skill, _ in
                         (line for slot in (u.slots if u.kind == 'jewel' else u.slots[:1]) for line in slot.lines))]
        capacity = AURA_LINE_MAX * len(slots)
        if not base <= level <= base + capacity:
            raise PlanError(f'Weapon set II level must be {base}–{base + capacity} with this loadout', key=key, limit=base + capacity)
        for s, value in zip(slots, split(level - base, AURA_LINE_MAX)):
            s.add(151, value, aid)


def _solve_switch_mana(o, m, cl):
    """Resolve the mana lines for the copied shield and its jewels."""
    Fs = sum(v for s in cl for a, p, v in s.lines if a == 9)
    Ps = sum(v for s in cl for a, p, v in s.lines if a == 77)
    X0 = m['base_raw'] + 256 * (m['flat'] - Fs + SET_BONUS)
    P0 = m['pct'] - Ps
    tgt = Fraction(o['mana_b'])
    best = None
    for Pb in range(-10 * len(cl), 53 * len(cl) + 1):
        mult = 100 + P0 + Pb + o['bo_pct']
        if mult <= 0:
            continue
        X = solve_fp(tgt, mult - 100, False)
        if X is None:
            continue
        Fb = max(0, -(-(X - X0) // 256))
        if Fb > 223 * len(cl):
            continue
        mb = Fraction(pct_fp(X0 + 256 * Fb, mult - 100), 256)
        if math.floor(mb) != tgt:
            continue
        key = -(-Fb // 223) * 17 + -(-abs(Pb) // (53 if Pb >= 0 else 10)) * 15
        if best is None or key < best[0]:
            best = (key, Fb, Pb, mb)
    if best is None:
        raise PlanError(f"side B mana {o['mana_b']} cannot be hit on the switch shield", key='mana_b')
    return best[1:]


def _switch(P, switch_mana):
    """Weapon switch side B: a copy of the shield and its jewels in the second weapon pair (body 12)."""
    sh = P['U']['shield']
    group = [sh] + [u for u in P['units'] if u.parent is sh]
    copy = PUnit('gear', "shield'", 6, sh.role, 12, sh.code, sh.set_id, side='B')
    copy.socketed = sh.socketed
    copy.ethereal = sh.ethereal
    copies = [copy]
    for u in group[1:]:
        copies.append(PUnit('jewel', u.name + "'", 2, u.role, parent=copy, side='B'))
    for u, c in zip(group, copies):
        for s, cs in zip(u.slots, c.slots):
            cs.lines = list(s.lines)
    cl = [s for u in copies for s in u.slots]
    # side B: other +mana / mana% on the copy (its 20 lists) so floor(mana B) == mana_b; no stun lines
    for s in cl:
        s.lines = [x for x in s.lines if not (x[0] in (195, 198) and x[1] >> 6 == STUN)]
    Fb, Pb, mb = switch_mana
    for s in cl:
        s.lines = [x for x in s.lines if x[0] not in (9, 77)]
    for s, v in zip(cl, split(Fb, 223)):
        s.lines.append((9, None, v))
    vals = split(Pb, 53) if Pb >= 0 else [-x for x in split(-Pb, 10)]
    for s, v in zip(cl, vals):
        s.lines.append((77, None, v))
    P['side_b'] = dict(mana=mb)
    P['side_a_mana'] = P['mana']['mana']
    P['units'] += copies
    _switch_auras(P, copies)
    return copies


def _switch_resistances(P, original, copies, targets):
    if not targets:
        return
    # Flat resistance fits on the shield's magic list and on its socketed jewels. Large
    # shared per-level stacks may also need to move onto set I to leave room for a low set II target.
    slots_a = [s for u in original for s in u.slots]
    slots_b = [s for u in copies for s in u.slots]
    shared = [s for s in P['lists'] if s.unit.side is None and not s.unit.ith and not s.unit.stash]
    level = P['o']['level']
    for name, flat, cap, per_level in RESISTANCES:
        if name not in targets:
            continue
        for s in slots_b:
            s.lines = [line for line in s.lines if line[0] not in (flat, per_level)]
        flat_slots = [s for s in slots_b if s.idx == 0 and s.ok(flat)]
        base = totals(model_from_plan(P), 'B')['T']
        flat_base, level_base = base.get(flat, 0), base.get(per_level, 0)
        target = targets[name]
        min_flat, max_flat = line_min(flat), line_max(flat)
        # Move only enough shared points to bring the correction within the shield group's negative range.
        level_limit = ((target - HELL_RES - flat_base - min_flat * len(flat_slots) + 1) * 8 - 1) // level
        if per_level in VANILLA_ISC and level_base > level_limit:
            left = level_base - max(0, level_limit)
            room = iter(s for s in slots_a if s.ok(per_level))
            for s in shared:
                if not left:
                    break
                for idx, (sid, param, value) in enumerate(s.lines):
                    if sid != per_level:
                        continue
                    removed = min(left, value)
                    dest = next(room, None)
                    if dest is not None:
                        dest.add(sid, removed)
                    # A very large stack can exceed the shield's list budget. Keep
                    # the set I stack that fits and free the rest for the set II target.
                    if removed == value:
                        del s.lines[idx]
                    else:
                        s.lines[idx] = (sid, param, value - removed)
                    left -= removed
                    level_base -= removed
                    break
        delta = target - element_res_total(flat_base, level_base, level)
        if not min_flat * len(flat_slots) <= delta <= max_flat * len(flat_slots):
            raise PlanError('Weapon set II shield has too few lists for this resistance target',
                            key=SWITCH_RES_KEYS[name])
        sign = -1 if delta < 0 else 1
        for s, value in zip(flat_slots, split(abs(delta), -min_flat if delta < 0 else max_flat)):
            s.add(flat, sign * value)
        cap_bonus = target - MAX_RES - base.get(cap, 0)
        if cap_bonus > 0:
            slot = next((s for s in slots_b if s.idx == 0 and s.ok(cap)), None)
            if slot is None:
                raise PlanError('Weapon set II shield has no room to raise the resistance cap',
                                key=SWITCH_RES_KEYS[name])
            slot.add(cap, cap_bonus)


def _switch_regen(gear, regen, shared_med, warmth, *, manual, no_med=False):
    """Fit one set's remaining Meditation levels and regen into its shield group."""
    slots = [s for u in gear for s in u.slots]
    sources = {u: Unit(u.kind, u.name, [s.lines for s in u.slots]).source() for u in gear}
    passive = [s for s in slots if (sources[s.unit] or 0) > MEDITATION and s.ok(151, MEDITATION)]
    if no_med:
        passive = []
    elif shared_med == 0:
        # An unused jewel or the shield's own magic list can supply the pulse on this side.
        seed = next((s for s in slots if sources[s.unit] is None and s.idx == 0 and s.ok(151, MEDITATION)), None)
        passive = ([s for s in seed.unit.slots if s.ok(151, MEDITATION)] + passive) if seed else []
    med = min(regen['med'], shared_med + len(passive) * AURA_LINE_MAX)
    if manual and med != regen['med']:
        raise PlanError(f'Meditation needs more room on weapon set I for level {regen["med"]}', key='med')
    for s, value in zip(passive, split(med - shared_med, AURA_LINE_MAX)):
        s.add(151, value, MEDITATION)
    # If lower-ID aura sources occupy the shield's jewels, make up the difference with regen lines.
    pct = regen['total'] - warmth_pct(warmth) - meditation_pct(med)
    free = [s for s in slots if s.ok(27)]
    max_pct = line_max(27)
    if pct > max_pct * len(free):
        raise PlanError('Too few shield lists for the switch mana regen target', key='mana_b')
    for s, value in zip(free, split(pct, max_pct)):
        s.add(27, value)
    regen.update(med=med, pct=min(pct, max_pct))


def absorb_plan(o, nl, nt=1):
    """{element: dict(res, need, lvl (by-clvl lines), time (by-time values), total)} of the plan: the Hell
    resistance the options give, the absorb that soaks a capped hit at that resistance, filled with absorb by
    character level first (one 63 line per list) and the rest by time (one line of at most 767). A TYPED total
    (user 2026-12-06): by level, then by time 767 per gear / jewel list (nt), then flat 127 per list. By time
    only where the form allows it and the need is in reach of the lists; an element without
    resistance (-100) gets the by-clvl lines only (its need is out of reach)."""
    out = {}
    if not o['abs_lvl']:
        return out
    clvl = int(o['level'])
    by_time = o['abs_time']        # Hosts too: the server sums by-time stats the same for host and joiners (1.13c
                                   # code, D2Game per-client loop); the old 'not as host' note had no code behind it
    for name, _, _, _, _, _ in ELEMENTS:
        res = element_res(int(o['res_flat']), int(o['rl_' + name]), clvl)
        need = absorb_need(res)
        typed = int(o.get('abs_' + name) or 0)         # a typed TOTAL absorb for this element replaces the need
        fa = max(0, int(o.get('abs_flat') or 0)) if typed else 0      # the flat absorb lines count in that total
        fl = []
        if typed and typed <= fa:
            vals, tv = [], []
        elif typed:
            typed_flat = max(0, int(o.get('abs_flat') or 0))          # the flat field's own lines take lists too
            nf = max(0, nl - -(-typed_flat // ABS_FLAT_LINE))
            vals, tv, fl = absorb_layers(typed - fa, clvl, nl, nt, by_time, exact=True, nf=nf)
        elif res <= HELL_RES:                           # no resist: the need is out of reach, by-clvl lines only
            vals, tv = [ABS_LVL_LINE] * nl, []
        else:                                           # the preset's own need: one by-time line, no flat (the
            vals, tv, _ = absorb_layers(need, clvl, nl, 1, by_time, exact=False)   # 8 KB budget); typed totals use them all
        out[name] = dict(res=res, need=need, lvl=len(vals), time=tv, vals=vals, flat=fa, flat_vals=fl,
                         total=Fraction(sum(vals) * clvl, 8) + sum(tv) + sum(fl) + fa)
    return out


def _fill_absorb(P):
    """The planned absorb (absorb_plan: by-clvl lines on the first lists, the by-time line on a jewel, else a gear
    item's magic list - never a charm; a switch shield copy mirrors its original's by-clvl lines), then the clones' bulk lines (BULK_REPLENISH,
    or BULK_HOST_RES first on a Host) while the file stays within the size budget."""
    budget = P['o']['size_budget']
    lists = [s for u in P['units'] if not u.ith for s in u.slots]       # with the switch side B copies
    order = sorted(lists, key=lambda s: {'charm': 0, 'jewel': 1}.get(s.unit.kind, 2))
    o = P['o']
    side_a = [s for s in order if s.unit.side != 'B']
    copies = [s for s in lists if s.unit.side == 'B']
    for name, _, _, _, sid_l, sid_t in ELEMENTS:
        a = o['absorb'].get(name)
        if not a:
            continue
        lv = [s for s in P['lists'] if s.ok(sid_l)][:a['lvl']]
        vals = a.get('vals') or []
        value = {}
        for k, s in enumerate(lv):
            value[(s.unit.name, s.idx)] = vals[k] if k < len(vals) else ABS_LVL_LINE
            s.add(sid_l, value[(s.unit.name, s.idx)])
        if a['lvl'] >= len(P['lists']):           # the switch copies mirror their original's line (the owner's
            for s in copies:                       # zip: one value per original list, the copies ran past them)
                if s.ok(sid_l):
                    s.add(sid_l, value.get((s.unit.name.rstrip("'"), s.idx), vals[-1] if vals else ABS_LVL_LINE))
        # by time only where the game applies it (ABS_TIME_KINDS): a jewel, else a gear item's own magic list
        free = iter([s for s in side_a if s.ok(sid_t) and (s.unit.kind == 'jewel' or
                                                             s.unit.kind == 'gear' and s.idx == 0)])
        free = list(free)
        if len(a['time']) > len(free):
            raise PlanError(f"{name} absorb by time: {len(a['time'])} lines, {len(free)} gear / jewel lists free",
                            key='abs_' + name)
        for v, s in zip(a['time'], free):
            s.add(sid_t, abs_time_raw(v))
        sid_f = ABS_FLAT_ID[name]
        room = [s for s in side_a if s.ok(sid_f)]
        if len(a.get('flat_vals') or ()) > len(room):
            raise PlanError(f"{name} flat absorb: {len(a['flat_vals'])} lines, {len(room)} lists free", key='abs_' + name)
        for v, s in zip(a.get('flat_vals') or (), room):
            s.add(sid_f, v)
    # the role's bulk (clone profile): replenish life (reference funky: on every list), a Host resist by level
    rep = [BULK_REPLENISH] if o['replenish'] else []
    bulk = (list(BULK_HOST_RES) if o['position'] == 'Host' else []) + rep
    tuned = {sid for name, _, _, sid in RESISTANCES if o.get(SWITCH_RES_KEYS[name]) is not None}
    steps = [(s, sid, v) for sid, v in bulk for s in order if sid not in tuned or s.unit.side == 'A']
    room = (budget - len(build(P))) * 8
    added = []
    for s, sid, v in steps:
        per = line_bits(sid)
        if room < per + 64:
            break
        if s.ok(sid):
            s.add(sid, v)
            added.append(s)
            room -= per
    while added and len(build(P)) > budget:         # byte padding per item: trim the estimate's overshoot
        added.pop().lines.pop()
    P['bulk_lines'] = len(added)


# ---------------------------------------------------------------------------------- the file
_QUESTS = bytes.fromhex('0100fd9ffd9ffd9ffd9ffd9ffd9f010001001d90791cfd9ffd9ffd9fe51f01000100fd9ffd9ffd9ffd9ffd9f'
                        'fd9f01000100fd9ffd9ffd9f0100000000000000010000000000fd9fed9ffd9ffd9ffd9ffd9f000000000000'
                        '0000000000000000')   # quest words of one difficulty: every quest done (reference mock)
_WAYPOINTS = bytes.fromhex('0201ffffffff7f') + bytes(17)


SAVE_STAMP = 1767225600                                 # 2026-01-01 UTC, the 'last saved' time of every generated save


def _header(P):
    o = P['o']
    name = P['name'].encode('latin1')[:15]
    h = bytearray(0x14F)
    struct.pack_into('<IIIII', h, 0, 0xAA55AA55, 96, 0, 0, 0)
    h[0x14:0x14 + len(name)] = name
    h[0x24] = 0x20                                      # expansion
    h[0x25] = 15                                        # every act of every difficulty done
    h[0x28] = o['cls']
    h[0x29], h[0x2A], h[0x2B] = 0x10, 0x1E, o['level']
    struct.pack_into('<III', h, 0x2C, 0, SAVE_STAMP, 0xFFFFFFFF)   # fixed: same inputs, same bytes
    keys = [ENERGY_SHIELD, PRAYER, BATTLE_ORDERS, SMITE] + [0xFFFF] * 12
    struct.pack_into('<16I', h, 0x38, *keys)
    struct.pack_into('<4I', h, 0x78, SMITE, PRAYER, SMITE, PRAYER)
    h[0x88:0xA8] = b'\xff' * 32
    h[0xA8:0xAB] = b'\x00\x00\x80'                      # Hell, act 1
    out = bytes(h) + b'Woo!' + struct.pack('<IH', 6, 298) + _QUESTS * 3
    out += b'WS' + struct.pack('<IH', 1, 80) + _WAYPOINTS * 3
    out += b'\x01w' + struct.pack('<H', 52) + bytes(48)
    return out


CHAR_STAT_BITS = {0: 10, 1: 10, 2: 10, 3: 10, 4: 10, 5: 8, 6: 21, 7: 21, 8: 21, 9: 21, 10: 21, 11: 21, 12: 7,
                  13: 32, 14: 25, 15: 25}


def _stats(P):
    o = P['o']
    life = P['life'].get('base_raw', (1 << 21) - 1)
    st = [(0, 1023), (2, 1), (6, life), (7, life), (8, P['mana']['base_raw']), (9, P['mana']['base_raw']),
          (10, 8000 * 256), (11, 8000 * 256), (12, o['level']), (13, 3520485254)]
    bw = BitWriter()
    for sid, v in st:
        bw.write(9, sid)
        bw.write(CHAR_STAT_BITS[sid], v)
    bw.write(9, 0x1FF)
    return b'gf' + bw.bytes()


def _skills(P):
    o = P['o']
    sk = bytearray(30)
    if o['cls'] == 1:
        for sid, lv in ((WARMTH, 99), (40, 99), (TELEKINESIS, o['tk']), (50, 99), (54, 1), (ENERGY_SHIELD, 99),
                        (60, 99), (61, 99), (63, 99), (65, 99)):
            sk[sid - SOR_FIRST_SKILL] = lv
    return b'if' + bytes(sk)


def _item_records(P):
    """Item records (encode_item layout) of the plan: [top-level item, its socketed children...] per item."""
    rng = random.Random(P['rng_seed'])
    out = []
    units = P['units']
    for u in units:
        if u.kind != 'gear':
            continue
        kids = [k for k in units if k.parent is u]
        f = FLAG_IDENTIFIED | FLAG_ALWAYS | (FLAG_SOCKETED if kids else 0) | (FLAG_RUNEWORD if u.ith else 0)
        if u.ethereal:
            f |= FLAG_ETHEREAL
        rec = dict(flags=f, version=ITEM_VERSION, location=1, equipped=u.body, x=0, y=0, panel=0, code=u.code,
                   socketed_count=len(kids), id=rng.getrandbits(32), ilvl=90, quality=5, image=None,
                   auto_affix=None, set_unique_id=u.set_id, realm_bit=0, max_durability=0,
                   sockets=socket_field(u.code) or 0, set_mask=31,
                   lists=[([(194, None, MAX_SOCKETS - (socket_field(u.code) or 0))] if kids else []) + u.slots[0].lines],
                   set_lists=[s.lines for s in u.slots[1:6]])
        kind, stack = _vanilla_base(u.code)
        if kind == 'armor':
            rec['defense_raw'] = 0              # the lowest value the field holds: -DEFENSE_SAVE_ADD defense
        if stack:
            rec['quantity'] = gear_table('weapon')[u.code]['stack']         # a full stack of javelins / knives / axes
        if u.ith:                       # nondescript runeword: flag set, id 0xFFFF, empty runeword list
            rec.update(runeword_id=0xFFFF, rw_list=[])
        grp = [rec]
        for j, k in enumerate(kids):
            grp.append(dict(flags=FLAG_IDENTIFIED | FLAG_ALWAYS | FLAG_RUNEWORD, version=ITEM_VERSION,
                            location=6, equipped=0, x=j, y=0, panel=0, code='jew ', socketed_count=0,
                            id=rng.getrandbits(32), ilvl=90, quality=JEWEL_QUALITY, image=None, auto_affix=None,
                            subquality=1, runeword_id=0xFFFF, realm_bit=0, lists=[k.slots[0].lines],
                            rw_list=k.slots[1].lines))
        out.append(grp)
    cols = stash_grid()[0]
    for i, u in enumerate(x for x in units if x.kind == 'charm'):
        j, w = (i - CHARM_COUNT, cols) if u.stash else (i, 10)
        out.append([dict(flags=FLAG_IDENTIFIED | FLAG_ALWAYS | (FLAG_RUNEWORD if u.ith else 0), version=ITEM_VERSION,
                         location=0, equipped=0, runeword_id=0xFFFF, rw_list=[] if u.ith else None,
                         x=j % w, y=j // w, panel=5 if u.stash else 1, code='cm1 ', socketed_count=0, id=rng.getrandbits(32),
                         ilvl=90, quality=CHARM_QUALITY, image=None, auto_affix=None, subquality=1, realm_bit=0,
                         lists=[u.slots[0].lines])])
    return out


def checksum(buf):
    c = 0
    for i, b in enumerate(buf):
        if 12 <= i < 16:
            b = 0
        c = (((c << 1) | (c >> 31)) + b) & 0xFFFFFFFF
    return c


def build(P):
    """The .d2s bytes of a plan (size and checksum filled in)."""
    items = _item_records(P)
    body = b''.join(encode_item(r) for grp in items for r in grp)
    out = bytearray(_header(P) + _stats(P) + _skills(P))
    out += b'JM' + struct.pack('<H', len(items)) + body
    out += b'JM\x00\x00' + b'jf' + b'kf\x00'
    struct.pack_into('<I', out, 8, len(out))
    struct.pack_into('<I', out, 12, checksum(out))
    return bytes(out)


def safe_barbs(thorns_lvl, cap, dr, dr_pct, es=ES_ABSORB):
    """Highest Barbs level <= cap whose Thorns + Barbs return stays a positive hit both with the target's Energy
    Shield up (es) and gone (ES 0), and under 99% of 8388607 with ES up; 0 when none."""
    for lv in range(int(cap), 0, -1):
        if thorns_safe(thorns_lvl, lv, dr, dr_pct, es):
            return lv
    return 0


def pick_barbs(thorns_lvl, cap, dr, dr_pct, es=ES_ABSORB):
    """Barbs only when still needed (user): 0 when Thorns alone is safe, else the highest safe Barbs <= cap."""
    return 0 if thorns_safe(thorns_lvl, 0, dr, dr_pct, es) else safe_barbs(thorns_lvl, cap, dr, dr_pct, es)


def barbs_plan(preset, **over):
    """(Barbs level, flat DR) the preset can carry: the most Barbs the free stat lists take (one aura line per
    list, generate() succeeds), then the highest safe level under it (safe_barbs, against the plan's own DR)."""
    def ok(lv):
        try:
            generate(preset, 'Barbs', **dict(over, barbs=lv))
            return True
        except PlanError:
            return False
    lo, hi = 1, AURA_LINE_MAX * 400
    if not ok(lo):
        return 0, 0
    while lo < hi:                                     # the most Barbs the lists take
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if ok(mid) else (lo, mid - 1)
    P = plan(preset, 'Barbs', **dict(over, barbs=lo))
    o = P['o']
    dr = totals(model_from_plan(P))['T'].get(34, 0)
    return safe_barbs(int(o['thorns']), lo, dr, int(o['dr_pct']), Fraction(o['es'], 100)), dr


def generate(preset='mock_high', name='Mock', *, allow_invalid_name=False, **over):
    """(bytes, plan) of a new mock character."""
    _check_save_name(name, allow_invalid_name=allow_invalid_name)
    P = plan(preset, name, **over)
    o = P['o']
    if over.get('barbs') is None and (o['thorns'] or o['barbs']):
        # Barbs left to the plan (a build without Thorns and Barbs - funkies, Aura Killer - stays without): re-check the solved Thorns / Barbs against the DR actually written (the plan
        # solved them on its estimate) and re-pick Barbs (0 when Thorns alone is safe) if the return is not safe
        dr = totals(model_from_plan(P))['T'].get(34, 0)
        th, ba, pct, es = int(o['thorns']), int(o['barbs']), int(o['dr_pct']), Fraction(o['es'], 100)
        if not thorns_safe(th, ba, dr, pct, es) or (ba and thorns_safe(th, 0, dr, pct, es)):
            cap = AURA_LINE_MAX * sum(1 for s in P['lists'] if s.unit.kind != 'charm')
            P = plan(preset, name, **dict(over, thorns=th, barbs=pick_barbs(th, max(ba, cap), dr, pct, es)))
    raw = build(P)
    if len(raw) >= FILE_LIMIT and not o['ignore_fs']:
        hint = ' (includes the stashed regular swap charms)' if o['ith_inv'] else ''
        raise PlanError(f'{len(raw)} bytes: over the 8 KB save limit{hint}')
    return raw, P


def expected(P):
    """What the analyzer should report for the generated file (the plan's targets)."""
    o = P['o']
    mana = P.get('side_a_mana', P['mana']['mana'])
    return dict(mana=mana, exact=o['exact'],
                tk=o['tk'], regen=P['regen']['total'], regen_cap=regen_cap(mana), life=P['life']['life'],
                smite_max=P['smite']['max'], pvm=P['pvm'], sources=dict(P['expect_sources']),
                side_b=P.get('side_b'), stun=P['stun'], es=o['es'], thorns=o['thorns'], barbs=o['barbs'],
                dtm=o['dtm'], dtm_need=P['balance']['need'], dtm_lpj=P['balance']['lpj'],
                prayer_drain_s=P['balance']['drain_s'], prayer_regen_s=P['balance']['regen_s'],
                thorns_dtm=P['balance']['thorns_dtm'], best_mana=o['best_mana'],
                absorb={k: a['total'] for k, a in o['absorb'].items()})


def summary(P, raw=None):
    """Short text lines about a plan (shown after Generate)."""
    o, m, e = P['o'], P['mana'], expected(P)
    out = [f"{o['label']}: TK {o['tk']}, mana {_num(e['mana'])} (base {_num(Fraction(m['base_raw'], 256))}, "
           f"+{m['flat']} flat, +{m['pct']}%)",
           f"regen {e['regen']}% / cap {e['regen_cap']}% (Meditation {P['regen']['med']}), life {_num(e['life'])}",
           f"smite max {e['smite_max']} PvM (target {e['pvm']}), stun {P['stun']}%",
           f"Thorns {o['thorns']} + Barbs {o['barbs']}, DTM {o['dtm']}% (refill "
           f"{float(e['dtm_need'] or 0):.0f}%, LPJ ceiling {float(e['dtm_lpj'] or 0):.0f}%)",
           f"Prayer drain {float(e['prayer_drain_s']):.0f} vs regen {float(e['prayer_regen_s']):.0f} mana/s"]
    if e['thorns_dtm'] is not None:
        out.append(f"Thorns return {float(P['balance']['thorns_return']):.0f}: "
                   f"{float(e['thorns_dtm']):.0f} mana damage per hit on the target")
    if o['absorb']:
        out.append('absorb ' + ', '.join(f"{k} {float(a['total']):.0f}/{float(a['need']):.0f} ({a['lvl']} clvl + "
                                         f"{len(a['time'])} by time)" for k, a in o['absorb'].items()))
    if o['best_mana'] is not None:
        out.append(f"overheal-safe mana {o['best_mana']}")
    if P.get('side_b'):
        b = P['side_b']
        out.append(f"side B mana {_num(b['mana'])}, regen {b['regen']['total']}% / cap {b['regen']['cap']}%"
                   f" (Meditation {b['regen']['med']})")
        out.extend(f'{name}: {text}' for _, name, text, _ in aura_switch_rows(model_from_plan(P, raw)))
    if raw is not None:
        out.append(f'{len(raw)} bytes')
    return out


def model_from_plan(P, raw=None):
    """The analyzer model of a plan without writing a file (the same keys as model_from_character): the summary
    panel of the generator; analyze(model_from_plan(P)) == analyze(model_from_character(the written file))."""
    o = P['o']
    set_tables = _set_tables(_DATA)
    units, set_ids, shields = [], {'A': set(), 'B': set(), None: set()}, {}
    stash_ith = stash_regular = charm_index = 0
    stash_units = []
    for u in P['units']:
        if u.stash:
            if u.ith:
                stash_ith += 1
            else:
                stash_regular += 1
                stash_units.append(Unit('charm', f'cm1@stash {u.name}', [list(s.lines) for s in u.slots]))
            continue
        L = [list(s.lines) for s in u.slots]
        if u.ith and u.kind != 'jewel':
            L.append([])                                   # the Ith item's empty runeword list
        if u.kind == 'gear':
            kids = [k for k in P['units'] if k.parent is u]
            if kids:
                L[0] = [(194, None, MAX_SOCKETS - (socket_field(u.code) or 0))] + L[0]
            set_ids[u.side].add(u.set_id)
            if is_shield(u.code):
                shields[u.side] = u.code
            nm = f'{u.code.strip()}@{u.body}'
        elif u.kind == 'jewel':
            nm = f'{u.parent.code.strip()}@{u.parent.body}/{[k for k in P["units"] if k.parent is u.parent].index(u)}'
        else:
            nm = f"cm1@{charm_index % 10},{charm_index // 10}"
            charm_index += 1
        if u.kind == 'gear' and set_tables[0]:
            main = L[:1] + L[6:]
            units.append(Unit(u.kind, nm, main, u.side, u.ith, set_id=u.set_id, set_lists=L[1:6]))
        else:
            units.append(Unit(u.kind, nm, L, u.side, u.ith))
    sk = _skills(P)[2:]
    first = CLASS_FIRST_SKILL[o['cls']] if o['cls'] < 7 else 0
    return dict(name=P['name'], cls=o['cls'], level=o['level'], active_weapon=0, base_str=1023, base_ene=0,
                base_vit=0, base_mana_raw=P['mana']['base_raw'], base_life_raw=P['life'].get('base_raw', (1 << 21) - 1), stat_points=0,
                skills={first + i: lv for i, lv in enumerate(sk) if lv}, units=units, set_ids=set_ids, set_data=_DATA, set_tables=set_tables,
                shields=shields, size=len(raw) if raw is not None else len(build(P)), excess_jewels=0, es=o['es'],
                target_tk=o['tk'],
                stash_ith=stash_ith, stash_regular=stash_regular, stash_units=stash_units)


# ---------------------------------------------------------------------------------- categories and the profile
# (category, [(key, label, stat ids)]) of the summary panel; ids summed over the active units ('lvl': x clvl / 8)
CATEGORIES = (
    ('Defenses', (('dr', 'DR flat', (34,)), ('dr_pct', 'DR %', (36,)), ('mdr', 'Magic DR', (35,)),
                  ('abs_pct', 'Absorb % (c/f/l/m)', (148, 142, 144, 146)),
                  ('abs_flat', 'Absorb flat', (149, 143, 145, 147)),
                  ('abs_lvl', 'Absorb / lvl (c/f/l)', (234, 235, 236)),
                  ('abs_time', 'Absorb by time (c/f/l)', (288, 289, 290)),
                  ('res_lvl', 'Resist / lvl (c/f/l)', (230, 231, 232)), ('res_flat', 'Resist (c/f/l/p)', (43, 39, 41, 45)),
                  ('max_res', 'Max resist (c/f/l)', (44, 40, 42)), ('curse_res', 'Curse resist', (109,)),
                  ('dodge', 'Dodge / avoid / evade', (338, 339, 340)), ('cbf', 'Cannot be frozen', (153,)))),
    ('Speeds', (('ias', 'IAS', (93,)), ('frw', 'FRW', (96,)), ('fhr', 'FHR', (99,)), ('fcr', 'FCR', (105,)),
                ('nv_ias', 'NV IAS', (68,)), ('nv_frw', 'NV FRW', (67,)))),
    ('Damage', (('str_lvl', 'Str / lvl', (220,)), ('damage', '+Damage (max, min)', (111, 21)),
                ('ow', 'Open wounds', (135,)), ('cb', 'Crushing blow', (136,)), ('ds', 'Deadly strike', (141,)),
                ('itd', 'Ignore target defense', (115,)), ('target_def', '-% Target defense', (116,)),
                ('dtm', 'Damage to mana', (114,)), ('mastery', 'Mastery (c/f/l)', (331, 329, 330)),
                ('pierce', 'Pierce (c/f/l)', (335, 333, 334)), ('thorns_lvl', 'Thorns / lvl', (238,)))),
    ('Life / mana', (('life', '+Life', (7,)), ('life_pct', 'Life %', (76,)), ('mana', '+Mana', (9,)),
                     ('mana_pct', 'Mana %', (77,)), ('regen', 'Mana regen %', (27,)), ('replenish', 'Replenish life', (74,)))),
)
# skills, charges and states by parameter: key -> (stat, param, or a ctc skill)
SPECIAL = {'smite': ('skill', SMITE), 'bo': ('skill', BATTLE_ORDERS), 'prayer_skill': ('skill', PRAYER),
           'delirium': ('ctc', DELIRIUM), 'stun': ('ctc', STUN), 'dopplezon': ('state', DOPPLEZON),
           'prayer': ('aura', PRAYER), 'thorns': ('aura', THORNS), 'barbs': ('aura', BARBS), 'oak': ('aura', OAK),
           'meditation': ('aura', MEDITATION), 'holy_aura': ('aura', (HOLY_FREEZE, HOLY_FIRE, HOLY_SHOCK))}


def category_totals(model, side=None):
    """{key: (total, lines)} of every CATEGORIES / SPECIAL key on a weapon side (an inactive switch counts nothing)."""
    memo = _MEMO[0]
    k = ('c', id(model), side)
    if memo is not None and k in memo:
        return memo[k]
    t = totals(model, side)
    out = {}
    for _, rows in CATEGORIES:
        for key, _, ids in rows:
            out[key] = (sum(t['T'].get(i, 0) for i in ids), sum(t['N'].get(i, 0) for i in ids))
    out['abs_time'] = (sum(abs_time_value(x) for u in t['units'] for sid, _, x in u.lines() if sid in (288, 289, 290)),
                       out['abs_time'][1])
    for key, (kind, p) in SPECIAL.items():
        ps = p if isinstance(p, tuple) else (p,)
        tot = n = 0
        for u in t['units']:
            for sid, par, v in u.lines():
                hit = (kind == 'skill' and sid in (97, 107) and par in ps
                       or kind == 'aura' and sid == 151 and par in ps
                       or kind == 'state' and sid == 98 and par in ps and v
                       or kind == 'ctc' and sid in (195, 198) and par is not None and par >> 6 in ps)
                if hit:
                    tot += v
                    n += 1
        out[key] = (tot, n)
    if memo is not None:
        memo[k] = out
    return out


# the clone profile (docs/review/mock-pi-data/clone-profile.txt): the categories that (nearly) every proven clone
# of a role carries, and their typical totals (median of the role; line-value sums, per-level stats before x clvl/8)
_BASE = ('dr', 'dr_pct', 'abs_pct', 'abs_lvl', 'str_lvl', 'damage', 'dtm', 'smite', 'prayer_skill', 'dopplezon',
         'prayer', 'thorns', 'oak', 'meditation', 'life', 'mana', 'mana_pct', 'regen')
# no 'barbs': the clones carry it, but the user's rule is Thorns first, Barbs only when Thorns alone is not safe
# 'always': carried by >= 2/3 of the role's proven clones (clones2 + clones; the reference clones weighted);
# 'typical': the role's median total
CLONE_PROFILE = {
    'mock': dict(always=_BASE + ('curse_res', 'dodge', 'ias', 'fhr', 'target_def', 'res_lvl',
                                 'mastery', 'holy_aura', 'delirium', 'bo'),
                 typical=dict(dr=9717, dr_pct=255, abs_pct=381, abs_lvl=29862, res_lvl=9576, curse_res=511,
                              dodge=381, ias=-121, frw=107, fhr=-36, nv_frw=97, str_lvl=2520, damage=22095,
                              ow=127, target_def=381, dtm=472, mastery=71548, prayer=5518, thorns=4278,
                              barbs=3240, oak=2480, meditation=576, holy_aura=2418, delirium=254, stun=20, bo=99)),
    'host': dict(always=_BASE + ('res_lvl', 'curse_res', 'dodge', 'cbf', 'ias', 'ow', 'target_def', 'bo'),
                 typical=dict(dr=8860, dr_pct=227, abs_pct=381, abs_lvl=28570, res_lvl=6552, curse_res=511, dodge=381,
                              cbf=1, ias=-121, fhr=-38, str_lvl=2520, damage=18591, ow=127, target_def=381,
                              dtm=504, prayer=5456, thorns=3984, barbs=3488, oak=2449, meditation=576, bo=99)),
    'pt': dict(always=_BASE + ('res_lvl', 'ias', 'frw', 'fhr', 'nv_frw'),
               typical=dict(dr=11214, dr_pct=255, abs_pct=381, abs_lvl=33170, res_lvl=11340, ias=-121, frw=71,
                            fhr=-38, nv_frw=97, str_lvl=2394, damage=19117, dtm=378, prayer=5440, thorns=4278,
                            barbs=3828, oak=1876, meditation=579, target_def=1524)),
    'ak': dict(always=('dr_pct', 'abs_pct', 'abs_lvl', 'res_lvl', 'curse_res', 'dodge', 'str_lvl', 'mastery', 'pierce',
                       'life', 'mana', 'mana_pct', 'regen', 'smite', 'delirium', 'holy_aura'),
               typical=dict(abs_lvl=17577, res_lvl=14175, curse_res=511, dodge=381, mastery=81812, pierce=45390,
                            holy_aura=4248, target_def=759, delirium=200)),
    'funky': dict(always=('frw', 'fhr', 'str_lvl', 'damage', 'mana', 'mana_pct', 'regen', 'stun', 'dodge',
                          'replenish'),
                  typical=dict(ias=-121, frw=-164, fhr=-121, fcr=-121, curse_res=511, dodge=381, replenish=2541,
                               str_lvl=3434, damage=25778, mana=17410, mana_pct=3996, stun=180)),
}


def profile_missing(model, role, side=None):
    """The categories every clone of the role carries that this character lacks on that side."""
    ct = category_totals(model, side)
    return [k for k in CLONE_PROFILE[role]['always'] if not ct.get(k, (0, 0))[1]]


def source_groups(names):
    """Source unit names grouped by item: [(item, short text, [every unit name])]; the charms as one group."""
    out = {}
    for nm in names:
        g = 'charms' if nm.startswith('cm') else nm.split('/')[0]
        out.setdefault(g, []).append(nm)
    res = []
    for g, L in out.items():
        if g == 'charms':
            res.append((f'{len(L)} charm(s)', '', L))
            continue
        jw = [x for x in L if '/' in x]
        txt = ('(item' + (f' + {len(jw)} jewel(s))' if jw else ')')) if g in L else f'({len(jw)} jewel(s))'
        res.append((g, txt, L))
    return res


def aura_switch_rows(model):
    """Both weapon sets' equipped aura levels and pulse source counts."""
    if not (model['active_weapon'] or any(u.side == 'B' for u in model['units'])):
        return []
    a, b = (totals(model, side) for side in ('A', 'B'))
    rows = []
    for aid in sorted(set(a['aura_lv']) | set(b['aura_lv']) | set(a['sources']) | set(b['sources'])):
        values = []
        for label, t in (('I', a), ('II', b)):
            n = sum(t['sources'].get(aid, {}).values())
            values.append(f"{label} L{t['aura_lv'].get(aid, 0)} ×{n}")
        rows.append(('Weapon set auras', AURA_NAMES.get(aid, str(aid)), ' / '.join(values), INFO))
    return rows


def summary_rows(model, side=None, bo=False, role=None):
    """summary_rows_, with the weapon side's totals computed once (they were five times: caps, auras, categories,
    clone profile)."""
    outer = _MEMO[0]
    if outer is None:
        _MEMO[0] = {}
    try:
        return _summary_rows(model, side, bo, role)
    finally:
        if outer is None:
            _MEMO[0] = None


def _summary_rows(model, side=None, bo=False, role=None):
    """The summary panel: [(section, label, text, status)] for one weapon side (only its active items count):
    caps (mana band, off-screen, regen, smite, aura damage, size, lines), every active aura with its level and
    number of sources and the units that are its sources, the category totals, and the clone-profile check."""
    a = analyze(model, side, bo=bo)
    t = totals(model, side)
    v = a['values']
    rows = []
    status = {k: (lab, txt, st) for k, lab, txt, st in a['checks']}
    for k in ('mana', 'swap_mana', 'offscreen', 'regen', 'life', 'swap_life', 'damage', 'hf', 'stun', 'delirium', 'size', 'lines', 'lists',
              'ith_stash', 'regular_stash'):
        if k in status:
            lab, txt, st = status[k]
            rows.append(('Caps', lab, txt, st))
    thorns = status.get(f'auradmg_{THORNS}')
    if thorns:
        rows.append(('Damage', *thorns))
    for aid in sorted(set(t['aura_lv']) | set(t['sources'])):
        n = sum(t['sources'].get(aid, {}).values())
        groups = source_groups(t['source_units'].get(aid, []))
        rows.append(('Auras', AURA_NAMES.get(aid, str(aid)), f"level {t['aura_lv'].get(aid, 0)}, {n} source(s)"
                     + (': ' + ', '.join(f'{g} {d}'.strip() for g, d, _ in groups) if groups else
                        ' (passive levels only)'), status.get(f'aura_{aid}', (0, 0, INFO))[2] if n else INFO,
                     tuple((g, ', '.join(x)) for g, _, x in groups)))
    free, free_n = thorns_free_max(t)
    if free_n:
        rows.append(('Auras', 'Thorns max without taking sources',
                     f"{free} ({AURA_LINE_MAX} per list x {free_n} lists on units whose source is Thorns or higher)", INFO))
    rows.extend(aura_switch_rows(model))
    lvl = model['level']
    for name, flat, cap, per_level in RESISTANCES:
        effective = element_res(t['T'].get(flat, 0), t['T'].get(per_level, 0), lvl, t['T'].get(cap, 0))
        rows.append(('Defenses', f'{ELEMENT_LABELS[name]} resistance',
                     f'{max(HELL_RES, min(RES_HARD_CAP, effective))}% in Hell', INFO))
    ct = category_totals(model, side)
    for cat, items in CATEGORIES:
        for key, label, ids in items:
            tot, n = ct[key]
            if not n:
                continue
            parts = [t['T'].get(i, 0) for i in ids if t['N'].get(i)]
            txt = '/'.join(str(x) for x in parts) if len(ids) > 1 else str(tot)
            if ids[0] in PER_LEVEL:
                txt += f' (x {lvl}/8 = {"/".join(str(x * lvl // 8) for x in parts)})'
            rows.append((cat, label, f'{txt}  [{n} line(s)]', INFO))
    sk = ', '.join(f"{AURA_NAMES.get(p, SKILL_NAMES.get(p, p))} {lv}" for p, lv in sorted(t['nonclass'].items()))
    if sk:
        rows.append(('Skills / states', 'Item skills', sk, INFO))
    st = sorted({p for u in t['units'] for sid, p, x in u.lines() if sid == 98 and x})
    if st:
        rows.append(('Skills / states', 'NV states', ', '.join(STATE_NAMES.get(p, str(p)) for p in st), INFO))
    if role in CLONE_PROFILE:
        miss = profile_missing(model, role, side)
        rows.append(('Clone profile', f'vs {role} clones', 'every category present' if not miss else
                     'missing: ' + ', '.join(miss), GOOD if not miss else WARN))
    return rows


SKILL_NAMES = {SMITE: 'Smite', BATTLE_ORDERS: 'Battle Orders', TELEKINESIS: 'Telekinesis', 8: 'Inner Sight',
               273: 'Mind Blast', 235: 'Cyclone Armor'}
STATE_NAMES = {DOPPLEZON: 'Dopplezon', NV_JUST_HIT: 'Just Hit', NV_HOLY_SHIELD: 'Holy Shield'}
for _p in PRESETS.values():                 # the presets' resist by level -> the element's total resist
    for _k in ('res_cold', 'res_fire', 'res_light'):
        if _k in _p:
            _p[_k] = HELL_RES + _p.get('res_flat', 0) + math.floor(Fraction(_p[_k] * _p.get('level', DEFAULTS['level']), 8))
PRESET_ROLE = {k: p.get('role', 'mock') for k, p in PRESETS.items()}


# ---------------------------------------------------------------------------------- generator form fields
# (group, [(key, label, kind, extra)]): kind 'int' = a spin box (extra = (lo, hi)), 'bool' = a check box, 'choice' =
# a combo box (extra = the values); every key is an options() key. 'src' after an aura: its source count (shown).
SWITCHES = ('none', 'balance')
# stat totals have no made-up upper limit: the file size is the limit (size_estimate); only the bit fields keep theirs
UNCAPPED = 10 ** 9
FIELDS = (
    ('Mana / TK', (('tk', 'TK level', 'int', (0, 99)), ('es', 'Energy Shield %', 'int', (0, 99)),
                   ('mana', 'Mana (with BO)', 'int', (1, 16777215)),
                   ('bo', 'BO level', 'int', (0, 99)), ('level', 'Character level', 'int', (99, 127)),
                   ('cls', 'Class', 'choice', CLASSES), ('position', 'Position', 'choice', tuple(POSITIONS)),
                   ('enemy_aura', 'Enemy aura', 'choice', ('preset',) + tuple(ENEMY_AURA_MANA)),
                   ('ignore_fs', 'Ignore FS Checks', 'bool', None))),
    ('Life / regen', (('life', 'Life (with BO)', 'int', (1, ROLL - 1)), ('med', 'Meditation level', 'int', (0, UNCAPPED)),
                      ('regen', 'Mana regen % per line', 'int', (0, 255)),
                      ('replenish', 'Replenish life (bulk lines)', 'bool', None),
                      ('no_med_weapon', 'No Meditation on weapon/shield', 'bool', None))),
    ('Auras', (('prayer', 'Prayer level', 'int', (0, UNCAPPED)),
               ('prayer_sources', 'Prayer sources', 'int', (0, PRAYER_SOURCE_MAX)),
               ('ith_inv', 'Ith charms (inventory)', 'int', (0, CHARM_COUNT)),
               ('ith_charms', 'Extra Ith charms (stash)', 'int', (0, ITH_STASH_MAX)),
               ('oak', 'Oak Sage level', 'int', (0, UNCAPPED)),
               ('thorns', 'Thorns level', 'int', (0, UNCAPPED)),
               ('thorns_target', 'Thorns damage per source', 'int', (0, ROLL)),
               ('thorns_lvl', 'Thorns damage per character level', 'int', (0, UNCAPPED)),
               ('barbs', 'Barbs level', 'int', (0, UNCAPPED)),
               ('hf_level', 'Holy Freeze level', 'int', (0, UNCAPPED)),
               ('hf_sources', 'Holy Freeze sources', 'int', (0, 49)),
               ('hf_target', 'Holy Freeze damage per source', 'int', (0, ROLL)),
               ('hf_auto', 'Holy Freeze: best level + mastery from damage', 'bool', None),
               ('hf_mast_pct', 'Holy Freeze mastery %', 'int', (0, UNCAPPED)),
               ('hsk_level', 'Holy Shock level', 'int', (0, UNCAPPED)),
               ('hsk_sources', 'Holy Shock sources', 'int', (0, 49)),
               ('hsk_target', 'Holy Shock damage per source', 'int', (0, ROLL)),
               ('hsk_auto', 'Holy Shock: best level + mastery from damage', 'bool', None),
               ('hsk_mast_pct', 'Holy Shock mastery %', 'int', (0, UNCAPPED)),
               ('hfire_level', 'Holy Fire level', 'int', (0, UNCAPPED)),
               ('hfire_sources', 'Holy Fire sources', 'int', (0, 49)),
               ('hfire_target', 'Holy Fire damage per source', 'int', (0, ROLL)),
               ('hfire_auto', 'Holy Fire: best level + mastery from damage', 'bool', None),
               ('hfire_mast_pct', 'Holy Fire mastery %', 'int', (0, UNCAPPED)))),
    ('Damage', (('damage', 'Smite PvP damage', 'int', (0, int(DMG_CAP_PVP))), ('smite_max', 'Max Smite', 'bool', None),
                ('shield', 'Smite shield', 'choice', shield_choices),
                ('holy_shield_cast', 'Holy Shield level', 'int', (0, 99)),
                ('ow', 'Open Wounds', 'int', (0, UNCAPPED)), ('target_def', '-% Target defense', 'int', (0, UNCAPPED)),
                ('dtm', 'Damage to mana %', 'int', (0, UNCAPPED)), ('pierce', 'Cold pierce %', 'int', (0, UNCAPPED)),
                ('pierce_fire', 'Fire pierce %', 'int', (0, UNCAPPED)),
                ('pierce_light', 'Lightning pierce %', 'int', (0, UNCAPPED)),
                ('itd', 'Ignore target defense', 'bool', None),
                ('weapon', 'Socketed weapon', 'bool', None),
                ('weapon_base', 'Weapon base', 'choice', weapon_choices),
                ('armor_base', 'Body armor base', 'choice', armor_choices),
                ('ith_weapon', 'Ith weapon (vanishes, sources only)', 'bool', None))),
    ('Stun / Delirium', (('stun', 'Stun slider', 'int', (0, 100)), ('stun_pct', 'Stun % per line', 'int', (0, 100)),
                         ('stun_lvl', 'Stun level', 'int', (0, 63)),
                         ('deli_attack', f'Delirium on attack level ({DELIRIUM_CHANCE}%)', 'int', (1, 63)),
                         ('deli_strike', f'Delirium on hit level ({DELIRIUM_CHANCE}%)', 'int', (1, 63)))),
    ('Defenses', (('dr', 'DR per list', 'int', (0, 63)), ('dr_total', 'DR total', 'int', (0, UNCAPPED)),
                  ('dr_pct', 'DR %', 'int', (0, UNCAPPED)), ('mdr', 'Magic DR', 'int', (0, UNCAPPED)),
                  ('abs_pct', 'Absorb %', 'int', (0, UNCAPPED)), ('abs_flat', 'Absorb flat (each element)', 'int', (0, UNCAPPED)),
                  ('abs_cold', 'Cold absorb (total)', 'int', (0, UNCAPPED)), ('abs_fire', 'Fire absorb (total)', 'int', (0, UNCAPPED)),
                  ('abs_light', 'Lightning absorb (total)', 'int', (0, UNCAPPED)),
                  ('res_cold', 'Cold resist (total)', 'int', (-200, UNCAPPED)),
                  ('res_fire', 'Fire resist (total)', 'int', (-200, UNCAPPED)),
                  ('res_light', 'Lightning resist (total)', 'int', (-200, UNCAPPED)),
                  ('res_flat', 'All resist', 'int', (-200, UNCAPPED)), ('curse_res', 'Curse resist', 'int', (0, UNCAPPED)),
                  ('dodge', 'Dodge / avoid / evade %', 'int', (0, UNCAPPED)), ('abs_lvl', 'Absorb by character level', 'bool', None),
                  ('abs_time', 'Absorb by time', 'bool', None), ('cbf', 'Cannot be frozen', 'bool', None))),
    ('Speeds', (('ias', 'IAS', 'int', (-200, 1000)), ('frw', 'FRW', 'int', (-200, 1000)),
                ('fhr', 'FHR', 'int', (-200, 1000)), ('fcr', 'FCR', 'int', (-200, 1000)),
                ('nv_ias', 'NV IAS', 'int', (-300, 1000)), ('nv_frw', 'NV FRW', 'int', (-300, 1000)))),
    ('NV / switch', (('dopplezon', 'Dopplezon', 'bool', None), ('just_hit', 'Just Hit', 'bool', None),
                     ('holy_shield', 'Holy Shield', 'bool', None), ('switch', 'Weapon switch', 'choice', SWITCHES),
                     ('mana_b', 'Side B mana (with BO)', 'int', (0, 16777215)))
     + tuple((key, f'Set II {ELEMENT_LABELS[name].lower()} resistance', 'int', (HELL_RES, RES_HARD_CAP))
             for name, key in SWITCH_RES_KEYS.items())
     + tuple(field for aid, role in SWITCH_AURAS for field in (
         (role + '_shield_sources', f'{AURA_NAMES[aid]} sources on shield I', 'int', (0, JEWELS)),
         (role + '_level_b', f'{AURA_NAMES[aid]} level on set II', 'int', (0, UNCAPPED))))),
)
FIELD_KEYS = tuple(f[0] for _, fs in FIELDS for f in fs)
FIELD_KIND = {f[0]: f[2] for _, fs in FIELDS for f in fs}
FIELD_EXTRA = {f[0]: f[3] for _, fs in FIELDS for f in fs}
# the aura fields with the source count shown next to them (the plan's expected sources)
AURA_FIELD_SOURCE = dict(prayer=PRAYER, thorns=THORNS, barbs=BARBS, oak=OAK, med=MEDITATION, hf_level=HOLY_FREEZE,
                     hsk_level=HOLY_SHOCK, hfire_level=HOLY_FIRE)
# a short hint per field: unit and range
HINTS = dict(tk='hard TK points 0-99 (default 31; 31: band 524288, 30: funky 1048576); changing it re-solves the '
             'DTM, its ceilings and a funky\'s mana',
             es='Energy Shield % of the damage that goes to mana (default 95, ES 99): the Thorns / Barbs safety '
                '(ES up and gone), the DTM refill and the solved Thorns / Barbs / DTM follow it', mana='max mana after BO; the good ranges and funky values of the TK are shown under the Mana / TK fields', bo='BO level cast before the duel, 0-99 (0 = none; % = 35 + 3 per level)',
             level='character level 99-127', cls='character class (TK / ES need a Sorceress)',
             position='Host: DTM 500, no stun; HPJ / LPJ: high / low ping joiner (DTM 420 / 330, stun)',
             enemy_aura='TK31 mana by the enemy aura: high -> 1211974, mid -> 1310719, low -> 1572500, none -> 1572863',
             life='max life after BO, under 8388607', oak='Oak Sage total level (life %), one source per gear item',
             prayer='total Prayer level (31 per list = 5518); its drain (1 + 0.1875 (L - 1) per source per 2 s) '
                    'must stay under the mana regen', prayer_sources=f'Prayer sources 0-{PRAYER_SOURCE_MAX}: the charms first, then gear items and jewels',
             ith_inv='Each inventory Ith charm sends a regular charm to the stash. Swap it back in to apply its stats. 40 = all 40 regular charms are in the stash; the extra Ith charms box can stay 0.',
             thorns='Thorns total level (one source); solved first: the most the lists take whose return stays '
                    'safe with ES up and gone', barbs='Barbs total level (one source); 0 unless Thorns alone is '
                    'not safe',
             med='Meditation level (one source: mana regen to the cap)',
             hf_mast_pct='cold mastery % (0: solved from the Holy Freeze damage per source / the mastery cap)',
             hsk_mast_pct='lightning mastery % (0: solved from the Holy Shock damage per source)',
             hfire_mast_pct='fire mastery % (0: solved from the Holy Fire damage per source)',
             regen='mana regen % line 0-255', hf_level='Holy Freeze total level',
             hf_sources='Holy Freeze sources 0-42 (gear jewels)',
             hsk_level='Holy Shock total level', hsk_sources='Holy Shock sources (gear jewels after the Holy Freeze ones; 1 when a level is set)',
             hfire_level='Holy Fire total level', hfire_sources='Holy Fire sources (gear jewels after the Holy Shock ones; 1 when a level is set)',
             hfire_target='damage per Holy Fire source (PvM) to reach: the solver picks the level and fire mastery with the fewest bits (0 = off, the level field rules)',
             hsk_target='damage per Holy Shock source (PvM): the solver picks the level and lightning mastery with the fewest bits (0 = off)',
             hf_solve='solve the Holy Freeze level AND cold mastery for the Holy Freeze damage per source (instead of the level field)',
             hf_auto='ticked: the level and cold mastery that reach the damage per source with the fewest bits are filled in',
             hsk_auto='ticked: the level and lightning mastery that reach the damage per source with the fewest bits are filled in',
             hfire_auto='ticked: the level and fire mastery that reach the damage per source with the fewest bits are filled in',
             hf_target='Holy Freeze damage per source (PvM), solves level and mastery; cap 8388607 (x 0.17 PvP)',
             hf_cap='cold mastery up to the per-source target (the clones: 43k-82k%)',
             thorns_target='Thorns return from a capped incoming hit, with the target ES up; '
                           '0 keeps level-based planning',
             thorns_lvl='attacker takes damage per level (sum of the lines)',
             damage='smite PvP damage, at most 713031', stun='0-100: more stun, less smite (the line % tops out at 90)',
             stun_pct='stun % of each attack / strike line; defaults to 90 at most. 100 crashes the game: allowed only when typed',
             stun_lvl='stun skill level of the attack / strike lines (clones: 0-2; funkies up to 63)',
             deli_attack='Delirium on attack, level 1-63',
             deli_strike='Delirium on strike, level 1-63 (not the attack level)',
             shield='the shield base Smite uses (its own min-max damage from the game tables); max smite sits at the '
                    'cap and the hits spread down by (max - min) x the Smite multiplier: Tower Shield 1-5 ~306 PvP, '
                    'a narrower base less. The base does not change the lists or the file size',
             weapon_base='the one-handed weapon base (from the game tables; the class may use it). Throwing weapons (javelins, throwing knives and axes) hold no jewels: the game deletes them, so they give 6 stat lists instead of 20',
             armor_base='the body armor base (from the game tables; the class may use it); its defense is the table minimum',
             smite_max='on: the max smite exactly at the cap (min lower by the shield spread); off: within 0.1% of the cap for the fewest bits',
             ow='Open Wounds chance on hit %; the Analyzer estimates bleed damage from character level',
             target_def='-% target defense (clones 254-1016)',
             dtm='damage taken goes to mana %: solved as the position\'s (Host 500 / HPJ 420 / LPJ 330) or the ES refill '
                 '(ES% / TK), whichever is higher, never over the LPJ ceiling (mana, DR, Prayer drain, TK)',
             itd="ignore target's defense", pierce='-% enemy cold resist (clone-05: 255 on every list)', weapon='a socketed weapon: 20 more stat lists (198 in all); with Dopplezon it is a dex-bug weapon (requirements stay unmet, so Smite still works)',
             dr='flat damage reduced on every list (63 max per line)', abs_cold='TOTAL absorb of the element (by level lines + one by-time line); 0 = the need at its resist', abs_fire='total fire absorb', abs_light='total lightning absorb',
             dr_total='total flat DR: the full 63 on every list gives 11221; lower puts lines only on the lists it needs', dr_pct='damage reduced %',
             mdr='magic damage reduced', abs_pct='absorb % per element (cold, fire, lightning)',
             abs_flat='flat absorb per element', res_cold='total cold resist (-100 Hell + flat + per-level lines x clvl / 8; the per-level lines are solved)',
             res_fire='fire resist by level', res_light='lightning resist by level',
             res_flat='flat resist, every element (-100: the "-100 res" mocks)', curse_res='curse resistance (511)',
             dodge='dodge / avoid / evade % each', abs_lvl='absorb: the need per element (8388607 x 0.17 x 0.6 x (100 - res) / 100), by character level first',
             abs_time='absorb by time: one line (at most 767) per element for the rest of the need after 63 x clvl / 8 per list, on a jewel or gear (charms: no effect in game; several lines do not add)', cbf='cannot be frozen',
             ias='increased attack speed', frw='faster run / walk', fhr='faster hit recovery (clones -36)',
             fcr='faster cast rate', nv_ias='non-visible attack rate (stat 68, 97 per line)',
             nv_frw='non-visible velocity (stat 67, 97 per line)', dopplezon='NV state Dopplezon on a charm',
             ignore_fs='Ignore file size checks: generate the save even when it is over the 8 KB limit (8191 bytes). '
                       'The game may refuse to load such a save',
             no_med_weapon='weapon switch: no Meditation aura on the weapon or shield of either set; the mana regen % lines make up the roll-over cap instead (needs more lists)',
             just_hit='NV state Just Hit on a charm', holy_shield='NV state Holy Shield on a charm (no smite damage)',
             holy_shield_cast='optional (default 0 = off): Holy Shield skill level on the shield (oskill), cast before the duel: its damage '
                              '(3-6 at 1, 57-60 at 20) adds to the shield range before the Smite multiplier',
             replenish='replenish life 33 bulk lines', switch='balance: side B copy of the shield with its own mana',
             mana_b='side B mana (weapon switch)')
for _aid, _role in SWITCH_AURAS:
    HINTS[_role + '_shield_sources'] = (
        'Sources assigned to the set I shield jewels and removed on set II. Leave blank for the preset arrangement.')
    HINTS[_role + '_level_b'] = (
        'Total aura level on set II. 0 uses the remaining item levels. A custom level needs a shared source.')
_BOOL_KEYS = tuple(k for k, kind in FIELD_KIND.items() if kind == 'bool')


HINTS.update({key: f'Hell resistance on weapon set II ({HELL_RES} to {RES_HARD_CAP}%). Leave blank to inherit.'
              for key in SWITCH_RES_KEYS.values()})


def prefill(preset='mock_high', **over):
    """The preset's actual values for every form field (the ones plan() solves taken from its plan)."""
    o = options(preset, **over)
    P = plan(preset, 'Mock', **over)
    pr = sum(v for s in P['lists'] for sid, p, v in s.lines if sid == 151 and p == PRAYER)
    dr_sum = sum(v for s in P['lists'] for sid, p, v in s.lines if sid == 34)
    solved = dict(abs_cold=int(P['o']['absorb'].get('cold', {}).get('total', 0)), abs_fire=int(P['o']['absorb'].get('fire', {}).get('total', 0)),
                  abs_light=int(P['o']['absorb'].get('light', {}).get('total', 0)), hfire_level=P['o']['hfire_level'], hsk_level=P['o']['hsk_level'], hf_level=P['o']['hf_level'],
                  dr_total=dr_sum, oak=P['life']['oak'], med=P['regen']['med'], regen=P['regen']['pct'], prayer=pr,
                  prayer_sources=P['expect_sources'].get(PRAYER, 0), stun=o['stun'], stun_pct=P['stun'], cls=CLASSES[o['cls']],
                  enemy_aura='preset', switch=o['switch'] or 'none', mana_b=int(o.get('mana_b') or 0),
                  damage=int(o['damage']), thorns=P['o']['thorns'], barbs=P['o']['barbs'], dtm=P['o']['dtm'],
                  mana=P['o']['mana'], shield=shield_label(P['o']['shield']),
                  weapon_base=gear_label('weapon', P['o']['weapon_base']), armor_base=gear_label('armor', P['o']['armor_base']),
                  hf_auto=P['o']['hf_auto'], hsk_auto=P['o']['hsk_auto'], hfire_auto=P['o']['hfire_auto'],
                  hf_mast_pct=P['o'].get('hf_mast_pct') or 0, hsk_mast_pct=P['o'].get('hsk_mast_pct') or 0,
                  hfire_mast_pct=P['o'].get('hfire_mast_pct') or 0)
    if P['o'].get('mana_b') is not None:
        solved['mana_b'] = int(P['o']['mana_b'])
    out = {}
    for k in FIELD_KEYS:
        v = solved[k] if k in solved else o.get(k)
        kind = FIELD_KIND[k]
        if v is None and (k.endswith('_shield_sources') or k in SWITCH_RES_KEYS.values()):
            out[k] = ''
        else:
            out[k] = bool(v) if kind == 'bool' else str(v) if kind == 'choice' else int(v or 0)
    return out


# the form groups with a Calc button: the fields the group's solver fills (the most efficient values)
CALC_GROUPS = {'Mana / TK': ('mana',), 'Life / regen': ('oak', 'med', 'regen'),
               'Auras': ('prayer', 'oak', 'hf_level', 'hsk_level', 'hfire_level', 'thorns', 'barbs'),
               'Damage': ('thorns', 'barbs', 'dtm', 'damage'), 'Defenses': ('dr_total',)}


# an aura level typed by hand is kept by Calc unless its damage target is set (then the target decides the level):
# Calc for Holy Fire must not put a typed Holy Freeze level back (tester report)
LEVEL_TARGET = {'hf_level': 'hf_target', 'hsk_level': 'hsk_target', 'hfire_level': 'hfire_target',
                'thorns': 'thorns_target'}


def _calc(preset, keys, fields, pre):
    ed = edited(fields, pre)
    solve = {k for k in keys if not (k in LEVEL_TARGET and k in ed and not ed.get(LEVEL_TARGET[k]))}
    over = {k: v for k, v in ed.items() if k not in solve}
    post = prefill(preset, **over)
    return {k: post[k] for k in solve}


def calc_group(preset, group, fields, pre):
    """{field: value} the group's solvers give for the form as it is: the group's own fields are re-solved (their
    typed values dropped; a typed aura level without a damage target stays), every other typed field stays.
    Raises PlanError."""
    return _calc(preset, CALC_GROUPS[group], fields, pre)


def calc_all(preset, fields, pre):
    """Every group's solved values at once (the union of CALC_GROUPS)."""
    return _calc(preset, {k for ks in CALC_GROUPS.values() for k in ks}, fields, pre)


def sources_of(P):
    """{aura field key: expected source count} of a plan (shown next to the aura fields)."""
    return {k: P['expect_sources'].get(a, 0) for k, a in AURA_FIELD_SOURCE.items()}


def _parse(k, v):
    kind = FIELD_KIND[k]
    if kind == 'bool':
        return bool(v)
    if kind == 'choice':
        return str(v)
    s = str(v if v is not None else '').strip().replace(' ', '').replace(',', '')
    if not s:
        return None
    try:
        return int(float(s))
    except (ValueError, OverflowError):
        raise PlanError(f'{s!r} is not a number', key=k)


def character_preset_fields(ch):
    """Generator fields with an equivalent on the character's active weapon set."""
    worn = model_from_character(ch)
    # inventory Ith charms: the plan's values are after the charm swap (the regular stash charms in their places);
    # the aura sources are counted before it (an Ith charm's source stays after the swap)
    model = charm_swap(worn) or worn
    t = totals(model, sides(model)[0])
    t_worn = totals(worn, sides(worn)[0])
    stats, auras = t['T'], t['aura_lv']
    bo = bo_pct(model, t)
    fields = dict(cls=CLASSES[ch.cls], level=ch.level,
                  tk=model['skills'].get(TELEKINESIS, 0) if ch.cls == 1 else 0,
                  bo=(bo - 35) // 3 + 1 if bo else 0,
                  mana=int(mana_of(model, t, bo=True)[0]), life=int(life_of(model, t, bo=True)))
    for key, sid in dict(ias=93, frw=96, fhr=99, fcr=105, nv_ias=68, nv_frw=67, dr_total=34,
                         dr_pct=36, mdr=35, dtm=114, ow=135, target_def=116, curse_res=109,
                         pierce=335, pierce_fire=333, pierce_light=334, thorns_lvl=238).items():
        fields[key] = stats.get(sid, 0)
    # the owner-level set bonus (sets table) comes on top of the written lines: the generator adds it itself
    fields['dr_total'] -= sum(v for u in t['units'] if u.kind == 'set' for sid, _, v in u.lines() if sid == 34)
    fields.update({key: auras.get(aid, 0) for key, aid in AURA_FIELD_SOURCE.items()})
    for key, aid in dict(prayer_sources=PRAYER, hf_sources=HOLY_FREEZE,
                         hsk_sources=HOLY_SHOCK, hfire_sources=HOLY_FIRE).items():
        fields[key] = sum(t_worn['sources'].get(aid, {}).values())
    fields['ith_inv'] = min(CHARM_COUNT, sum(1 for u in worn['units'] if u.kind == 'charm' and u.ith))
    fields['ith_charms'] = min(ITH_STASH_MAX, worn.get('stash_ith', 0))
    fields['ith_weapon'] = any(u.ith and u.kind == 'gear' for u in worn['units'])
    for name, flat, _, per_level in RESISTANCES[:3]:
        fields[f'res_{name}'] = element_res_total(stats.get(flat, 0), stats.get(per_level, 0), ch.level)
    for key, ids in dict(abs_pct=(142, 144, 148), abs_flat=(143, 145, 149), dodge=(338, 339, 340)).items():
        values = {stats.get(sid, 0) for sid in ids}
        if len(values) == 1:
            fields[key] = values.pop()
    fields.update(cbf=bool(stats.get(153)), itd=bool(stats.get(115)), replenish=stats.get(74, 0) > 0)
    # a worn weapon (a socketed one adds its jewels' lists to the plan)
    fields['weapon'] = any(e.it.get('location') == 1 and e.it.get('equipped') in (4, 5, 11, 12)
                           and not is_shield(e.it.get('code', '')) for e in ch.items)
    if 0 <= stats.get(27, 0) <= FIELD_EXTRA['regen'][1]:
        fields['regen'] = stats.get(27, 0)
    return fields


def edited(fields, pre):
    """options() overrides from the form: only the fields that differ from the prefill (the others stay solved
    by plan(), so changing the mana re-solves Meditation / Oak). Raises PlanError (with .key) on a bad field."""
    over = {}
    for k in FIELD_KEYS:
        if k not in fields:
            continue
        n = _parse(k, fields.get(k))
        if n is None or n == pre[k] or (k in ('shield', 'weapon_base', 'armor_base') and shield_code(n) == shield_code(pre[k])):
            continue
        ex = FIELD_EXTRA[k]
        if FIELD_KIND[k] == 'int' and (n < ex[0] or (ex[1] != UNCAPPED and n > ex[1])):
            raise PlanError(f'{n} outside {ex[0]}-{ex[1]}' if ex[1] != UNCAPPED else f'{n} is below {ex[0]}', key=k,
                            limit=ex[1] if n > ex[1] else None)
        if k == 'cls':
            n = CLASSES.index(n) if n in CLASSES else 1
        elif k in ('shield', 'weapon_base', 'armor_base'):
            n = shield_code(n)
        elif k == 'enemy_aura' and n == 'preset':
            continue
        elif k == 'switch':
            n = '' if n == 'none' else n
        over[k] = n
    if 'enemy_aura' in over:
        over.pop('mana', None)
    if over.get('mana_b') and not over.get('switch') and 'switch' not in fields:
        over['switch'] = SWITCHES[1]            # a switch mana typed: the switch is wanted (tester: no switch made)
    if over.get('switch') and not over.get('mana_b') and not pre.get('mana_b'):
        raise PlanError('side B mana needed for a weapon switch', key='mana_b')
    return over


# field -> (stat ids written per total, split per line); lines x line_bits is what the field costs in the file
SIZE_STATS = dict(                  res_flat=((39, 41, 43, 45), None), pierce=((335,), None), pierce_fire=((333,), None),
                  pierce_light=((334,), None), curse_res=((109,), None),
                  target_def=((116,), None), dr_pct=((36,), None), mdr=((35,), None), dtm=((114,), None),
                  ow=((135,), None), thorns_lvl=((238,), None),
                  abs_pct=((142, 144, 148), None), abs_flat=((143, 145, 149), None), dr_total=((34,), None),
                  dodge=((338, 339, 340), None),
                  prayer=((151,), AURA_LINE_MAX), thorns=((151,), AURA_LINE_MAX), barbs=((151,), AURA_LINE_MAX),
                  oak=((151,), AURA_LINE_MAX), hf_level=((151,), AURA_LINE_MAX), hsk_level=((151,), AURA_LINE_MAX),
                  hfire_level=((151,), AURA_LINE_MAX))


def size_estimate(values):
    """({field: bytes}, total) the typed stat totals cost in lines (lines x bits of each stat's save field): the
    only real limit of a total is the 8 KB file. values = the form's numbers (prefill merged with the edits)."""
    cost = {}
    for k, sid in (('res_cold', 230), ('res_fire', 231), ('res_light', 232)):
        n = -(-res_lvl_for(values.get(k, HELL_RES), values.get('res_flat', 0), values.get('level', 127)) // line_max(sid))
        if n:
            cost[k] = (n * line_bits(sid) + 7) // 8
    for k, (sids, per) in SIZE_STATS.items():
        v = values.get(k)
        if not isinstance(v, (int, Fraction)) or v == 0:
            continue
        bits = 0
        for sid in sids:
            m = per or line_max(sid)
            bits += -(-abs(int(v)) // m) * line_bits(sid)
        cost[k] = (bits + 7) // 8
    return cost, sum(cost.values())


def size_message(values):
    cost, tot = size_estimate(values)
    top = ', '.join(f'{k} ~{b}' for k, b in sorted(cost.items(), key=lambda x: -x[1])[:3])
    return (f'settings need ~{tot} bytes of stat lines: over the 8 KB save limit '
            f'({FILE_LIMIT - 1} bytes); most lines: {top}')


def fit(preset, fields, pre):
    """(fields, {key: message}): the typed totals that are over what the stat lists hold (one line of a stat per list)
    brought down to the highest value that fits; the rest stays as typed."""
    fields, notes = dict(fields), {}
    for _ in range(40):
        try:
            P = plan(preset, 'Mock', **edited(fields, pre))
        except PlanError as e:
            k, top = e.key, e.limit
            if top is None or k not in fields or FIELD_KIND.get(k) != 'int' or not _parse(k, fields[k]) > top:
                break
            fields[k], notes[k] = str(top), str(e)
            continue
        for name, a in P['o']['absorb'].items():            # a typed absorb is filled as far as the lists go
            k, top = 'abs_' + name, int(a['total'])
            if k in fields and (_parse(k, fields[k]) or 0) > top + 8:
                fields[k], notes[k] = str(top), (f"at most {top} ({len(P['lists'])} stat lists by level"
                                                 + (f", {len(a['time'])} by time" if a['time'] else '')
                                                 + (f", {len(a['flat_vals'])} flat" if a.get('flat_vals') else '')
                                                 + (f", {a['flat']} flat typed" if a.get('flat') else '') + ')')
        break
    return fields, notes


def validate(preset, fields, pre):
    """(overrides, raw, plan, {field key: message}) of the form: the per-field problems (bad number, out of
    range, a target the plan cannot reach) keyed by the field they belong to ('' = the form as a whole)."""
    try:
        over = edited(fields, pre)
        vals = dict(pre, **over)
        if not vals.get('ignore_fs') and size_estimate(vals)[1] >= FILE_LIMIT:
            raise PlanError(size_message(vals))
        try:
            raw, P = generate(preset, 'Mock', **over)
        except PlanError as e:
            if 'no list with room' in str(e) or ('more than' in str(e) and 'lines in' in str(e)):
                raise PlanError(f'does not fit the stat lists (the game reads one line of a stat per list, so a stat is capped by the lists): {e}')
            raise
    except PlanError as e:
        return None, None, None, {getattr(e, 'key', None) or '': str(e)}
    return over, raw, P, {}


def plan_line(P, raw):
    """One line about a plan: mana and band, off-screen mana, lists used of the 198 the game keeps, bytes."""
    b = band_info(P.get('side_a_mana', P['mana']['mana']), P['o']['tk'])
    st = 'funky' if b['funky'] else 'good' if b['good'] else 'BAD'
    mana_label = 'mana after charm swaps' if P['o']['ith_inv'] else 'mana'
    return (f"{mana_label} {_num(P['mana']['mana'])} ({st}), off-screen {_num(b['offscreen'])}, lists {len(P['lists'])}/198, "
            f"{len(raw)}/{FILE_LIMIT - 1} bytes"
            + (' (OVER the 8 KB save limit)' if len(raw) >= FILE_LIMIT else ''))


# ---------------------------------------------------------------------------------- names and writing
def valid_name(name):
    from mxl_char import name_warning

    return not name_warning(name)


def _check_save_name(name, *, allow_invalid_name=False):
    from mxl_char import CharError, check_save_name

    try:
        return check_save_name(name, allow_invalid_name=allow_invalid_name)
    except CharError as error:
        raise PlanError(str(error)) from error


def free_name(folder, name, *, allow_invalid_name=False):
    """name, else name + a, b, ... (D2 names allow no digits) that no file in the folder uses yet."""
    _check_save_name(name, allow_invalid_name=allow_invalid_name)
    files = [f.lower() for f in os.listdir(folder)] if os.path.isdir(folder) else []
    taken = set(files)
    taken.update(f[:i] for f in files for i, char in enumerate(f) if char == '.')
    if name.lower() not in taken:
        return name
    letters = 'abcdefghijklmnopqrstuvwxyz'
    for k in (1, 2, 3):
        for i in range(26 ** k):
            suf, x = '', i
            for _ in range(k):
                suf = letters[x % 26] + suf
                x //= 26
            n = name[:15 - k] + suf
            if n.lower() not in taken:
                try:
                    return _check_save_name(n, allow_invalid_name=allow_invalid_name)
                except PlanError:
                    continue
    raise PlanError('no free name')


def rename_raw(raw, name, *, allow_invalid_name=False):
    _check_save_name(name, allow_invalid_name=allow_invalid_name)
    b = bytearray(raw)
    b[0x14:0x24] = name.encode('latin1').ljust(16, b'\0')
    struct.pack_into('<I', b, 12, checksum(b))
    return bytes(b)


def write_new(raw, folder, name, read_only=False, *, allow_invalid_name=False):
    """Writes a NEW <name>.d2s (the name made free first; exclusive create, never overwrites): the path.
    read_only: mark it read-only, so the game cannot save it (xp at level 127 resets it to 99)."""
    os.makedirs(folder, exist_ok=True)
    name = free_name(folder, name, allow_invalid_name=allow_invalid_name)
    path = os.path.join(folder, name + '.d2s')
    with open(path, 'xb') as f:
        f.write(rename_raw(raw, name, allow_invalid_name=allow_invalid_name))
    if read_only:
        import stat
        os.chmod(path, os.stat(path).st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    return path
