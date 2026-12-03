"""Hero Editor 1.04 "Item Edit" attribute tree and its per-field right pane (mixin of mxl_vanilla_he_extras.ItemEdit).

The tree lists the raw bit fields of an item in file order, each leaf prefixed with its bit width as Hero Editor shows
it. The right pane depends on the selected field's type (boolean list, bit string, integer range, pick list, "Not
Available"). Edits are buffered through ItemEdit.stage_fields (encoded with the normal item encoder); nothing here
knows a game table: choices come from ItemEdit.field_choices and the selected game's data."""
import tkinter as tk
from tkinter import ttk

from mxl_creator import FLAG_EAR, FLAG_PERSONALIZED, FLAG_RUNEWORD, FLAG_SIMPLE, FLAG_SOCKETED, QUALITY_ID
from mxl_vanilla_he import SELECT, WHITE, font

NA = 'Not Available'
RO = 'Read Only, move item to change'

# (iid suffix, bit-width text, label, pane title)
FLAG_NODES = (
    ('unknown_1', '4', 'Unknown1', 'Unknown1'),
    ('identified', '1', 'Item Is Identified Flag', 'Identified'),
    ('unknown_2', '6', 'Unknown2', 'Unknown2'),
    ('socketed', '1', 'Item Is Socketed Flag', 'Socketed'),
    ('unknown_3', '1', 'Unknown3', 'Unknown3'),
    ('picked_up', '1', 'Item Has Been Picked Up', 'Picked Up'),
    ('unknown_4', '2', 'Unknown4', 'Unknown4'),
    ('ear', '1', 'Item Is Ear Flag', 'Ear'),
    ('starter', '1', 'Starter Item Flag', 'Starter Item'),
    ('unknown_5', '3', 'Unknown5', 'Unknown5'),
    ('simple', '1', 'Item Is Simple Flag', 'Item Is Simple'),
    ('ethereal', '1', 'Item Is Ethereal Flag', 'Item Is Ethereal'),
    ('unknown_6', '1', 'Unknown6', 'Unknown6'),
    ('personalized', '1', 'Item Is Personalized Flag', 'Personalized'),
    ('unknown_7', '1', 'Unknown7', 'Unknown7'),
    ('runeword', '1', 'Item Given A RuneWord', 'Given A RuneWord'),
    ('unknown_8', '15', 'Unknown8 (Version)', 'Unknown8'),
)
LOCATION_NODES = (
    ('location', '3', 'Item Location', 'Location'),
    ('equipped', '4', 'Item Equip Location', 'Equip Location'),
    ('x', '4', 'Item Column', 'Column'),
    ('y', '3 or 4', 'Item Row', 'Row'),
    ('ysuffix', '1 or 0', 'Set Name Has Suffix flag', 'Set Name Has Suffix'),
    ('panel', '3', 'Item Alternate Location', 'Alt Location'),
)
BASIC2_NODES = (
    ('socketed_count', '3', 'Number of Gems Inserted'),
    ('id', '32', 'Unique ID'),
    ('ilvl', '7', "Item's Level"),
    ('quality', '4', "Item's Quality"),
    ('image', '1,4', 'Picture ID'),
    ('auto_affix', '1,12', 'SelectClassMagicProp'),
)
OTHER_NODES = (
    ('runeword_id', '0,16', 'Rune Word'),
    ('personalized_name', '0,21-112', 'Personalized Name'),
    ('tome_bits', '0,5', 'Tomes Info'),
    ('realm_bit', '1,97', 'Time Stamp'),
    ('defense', '0,10 or 11', 'Defense'),
    ('durability', '0,8,16 or 17', 'Durability'),
    ('quantity', '0,9', 'Quantity (e.g. arrows)'),
    ('sockets', '0,4', 'Number Of Sockets'),
    ('set_mask', '0,5', 'Set Item Lists Flags'),
)
MAGIC_TITLES = {'Magic': 'Magic', 'Runeword Magic': 'Rune Magic', **{f'Set{i} Magic': f'Set{i} Magic' for i in range(1, 6)}}
MIN_SLOTS = 30
GROUP_NAMES = ('Basic1', 'Location - View Only', 'Item Code', 'Basic2', 'Quality', 'Other')
FLAG_BOOLS = {'identified', 'socketed', 'picked_up', 'ear', 'starter', 'simple', 'ethereal', 'personalized', 'runeword'}
ALIASES = {'Quality:set_unique_id': None, 'Quality:subquality': None, 'Quality:rare_names': 'Quality:name1',
           'Quality:rare_affixes': 'Quality:affix0', 'Basic1:flags': 'Basic1:header', 'Basic1:version': 'Basic1:unknown_8',
           'Other:max_durability': 'Other:durability', 'Item Code:ear_class': 'Item Code:ear_class'}


def bits(value, width):
    return format(value & (1 << width) - 1, f'0{width}b')


def tree_rows(slots, nmagic):
    """Every (iid, parent, text) of the attribute tree. slots: attribute iids per magic group {group: [iid...]}."""
    yield 'Basic1', '', 'Basic1'
    yield 'Basic1:header', 'Basic1', "16 'JM' Header"
    for key, width, label, _title in FLAG_NODES:
        yield f'Basic1:{key}', 'Basic1', f'{width} {label}'
    yield 'Location - View Only', '', 'Location - View Only'
    for key, width, label, _title in LOCATION_NODES:
        yield f'Location - View Only:{key}', 'Location - View Only', f'{width} {label}'
    yield 'Item Code', '', 'Item Code'
    yield 'Item Code:ear', 'Item Code', 'Ear'
    for key, width, label in (('ear_class', '3', 'Ear Class'), ('ear_level', '7', 'Ear Level'),
                              ('ear_name', '21-112', 'Ear Name')):
        yield f'Item Code:{key}', 'Item Code:ear', f'{width} {label}'
    yield 'Item Code:code', 'Item Code', '32 Items Type Code'
    yield 'Basic2', '', 'Basic2'
    for key, width, label in BASIC2_NODES:
        yield f'Basic2:{key}', 'Basic2', f'{width} {label}'
    yield 'Quality', '', 'Quality'
    yield 'Quality:low', 'Quality', '3 Low'
    yield 'Quality:normal', 'Quality', '0,12 Normal'
    yield 'Quality:superior', 'Quality', '3 Superior'
    yield 'Quality:magic', 'Quality', 'Magic'
    yield 'Quality:prefix', 'Quality:magic', '11 Magic Prefix'
    yield 'Quality:suffix', 'Quality:magic', '11 Magic Suffix'
    yield 'Quality:set', 'Quality', '12 Set'
    yield 'Quality:unique', 'Quality', '12 Unique'
    yield 'Quality:rare', 'Quality', 'Rare Or Crafted'
    yield 'Quality:name1', 'Quality:rare', '8 Name1'
    yield 'Quality:name2', 'Quality:rare', '8 Name2'
    for index in range(6):
        yield f'Quality:affix{index}', 'Quality:rare', f'1,12 Magic {"Prefix" if index % 2 == 0 else "Suffix"}{index // 2 + 1}'
    yield 'Other', '', 'Other'
    for key, width, label in OTHER_NODES:
        yield f'Other:{key}', 'Other', f'{width} {label}'
    for group, title in MAGIC_TITLES.items():
        yield group, '', title
        for number, iid in enumerate(slots.get(group, ()), 1):
            yield iid, group, f'{title} Attribute {number}'
    yield 'Footer', '', '0-7 Footer'


class ItemPanes:
    """Tree rows, offsets and the right pane of ItemEdit (mixed in)."""

    # ----------------------------------------------------------------------------------------------- tree

    def slot_iids(self):
        from mxl_vanilla_he_extras import attribute_groups

        out = {}
        for group, key in self.MAGIC.items():
            rows = self.record.get(key, ()) if self.record else ()
            starts = [start for start, _end in attribute_groups(rows)]
            empty = max(MIN_SLOTS - len(starts), 1)
            out[group] = [f'{group}:{start}' for start in starts] + [f'{group}:{len(rows) + k}' for k in range(empty)]
        return out

    def canonical(self, iid):
        """Old / semantic node ids (callers, tests) -> this tree's ids."""
        quality = self.record.get('quality') if self.record else None
        if iid == 'Quality:subquality':
            return 'Quality:superior' if quality == 'superior' else 'Quality:low'
        if iid == 'Quality:set_unique_id':
            return 'Quality:unique' if quality == 'unique' else 'Quality:set'
        return ALIASES.get(iid) or iid

    def node_offset(self, iid):
        offsets = self.offsets
        group, _, field = iid.partition(':')
        if group in self.MAGIC:
            key = self.MAGIC[group] + (':' + field if field else '')
            return offsets.get(key, '?')
        if iid == 'Footer':
            return offsets.get('end', '?')
        from mxl_vanilla_he_extras import BASIC_FLAGS
        from mxl_creator import ILVL_BITS

        if group == 'Basic1':
            if field in BASIC_FLAGS:
                return 16 + BASIC_FLAGS[field][0]
            return 0 if field == 'header' else 16
        record = self.record
        get = offsets.get
        if group == 'Location - View Only':
            if field == 'ysuffix':
                return get('y', -3) + 3
            return get({'': 'location'}.get(field, field), '?')
        table = {'Item Code': {'': 'code', 'ear': 'ear_class', 'ear_class': 'ear_class', 'ear_level': 'ear_level',
                               'ear_name': 'ear_name', 'code': 'code'},
                 'Basic2': {'': 'socketed_count', 'socketed_count': 'socketed_count', 'id': 'id', 'ilvl': 'ilvl',
                            'image': 'image', 'auto_affix': 'auto_affix'}}
        if group in table:
            return get(table[group].get(field, field), '?')
        if group == 'Basic2' or iid in ('Basic2:quality', 'Quality'):
            return get('ilvl', -ILVL_BITS) + ILVL_BITS
        if group == 'Quality':
            if field == 'name2':
                return get('rare_names', -8) + 8
            if field.startswith('affix'):
                start = get('rare_affixes')
                if start is None:
                    return '?'
                values = (record.get('rare_affixes') or [])[:int(field[5:])]
                return start + sum(1 + (11 if v is not None else 0) for v in values)
            key = {'low': 'subquality', 'superior': 'subquality', 'normal': 'charm_affix', 'magic': 'prefix',
                   'set': 'set_unique_id', 'unique': 'set_unique_id', 'name1': 'rare_names',
                   'rare': 'rare_names'}.get(field, field)
            return get(key, '?')
        if group == 'Other':
            if field == 'durability':
                return get('max_durability', '?')
            if field:
                return get(field, '?')
            return min((get(k) for k, *_ in OTHER_NODES if get(k) is not None), default='?')
        return '?'

    # ----------------------------------------------------------------------------------------------- widgets

    def caption(self, text):
        self.details.configure(text=text)

    def hint(self, text):
        ttk.Label(self.details, text=text, style='Peach.TLabel', wraplength=210, justify='left').pack(anchor='w')

    def grey(self, text=NA):
        box = tk.Entry(self.details, font=font(), relief='sunken', bd=2, disabledbackground=WHITE,
                       disabledforeground='#808080')
        box.insert(0, text)
        box.configure(state='disabled')
        box.pack(fill='x')
        return box

    def na(self, title, text=NA):
        self.caption(title)
        self.grey(text)

    def field_entry(self, text, on_change=None, *, readonly=False, limit=None):
        var = tk.StringVar(self.details, value=text)
        box = tk.Entry(self.details, textvariable=var, font=font(), relief='sunken', bd=2, bg=WHITE,
                       readonlybackground=WHITE)
        box.pack(fill='x')
        if readonly or on_change is None:
            box.configure(state='readonly')
        else:
            var.trace_add('write', lambda *_a: on_change(var.get()))
        return var, box

    def bool_list(self, value, apply):
        box = tk.Listbox(self.details, height=2, exportselection=False, font=font(), activestyle='none',
                         selectbackground=SELECT, selectforeground=WHITE, bg=WHITE, relief='sunken', bd=2)
        box.insert('end', '1 True')
        box.insert('end', '0 False')
        box.selection_set(0 if value else 1)
        box.pack(fill='x')

        def chosen(_event=None):
            selected = box.curselection()
            if selected and (selected[0] == 0) != bool(value):
                self.page.after_idle(lambda: apply(selected[0] == 0))
        box.bind('<<ListboxSelect>>', chosen)

    def picker(self, rows, current, apply, *, height=None):
        frame = ttk.Frame(self.details, style='Peach.TFrame')
        frame.pack(fill='both', expand=height is None)
        box = tk.Listbox(frame, exportselection=False, font=font(), activestyle='none', selectbackground=SELECT,
                         selectforeground=WHITE, bg=WHITE, relief='sunken', bd=2, **({'height': height} if height else {}))
        bar = ttk.Scrollbar(frame, orient='vertical', command=box.yview)
        box.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        box.pack(side='left', fill='both', expand=True)
        for _key, label in rows:
            box.insert('end', label)
        index = next((i for i, (key, _label) in enumerate(rows) if key == current), None)
        if index is not None:
            box.selection_set(index)
            box.see(index)

        def chosen(_event=None):
            selected = box.curselection()
            if selected and rows[selected[0]][0] != current:
                key = rows[selected[0]][0]
                self.page.after_idle(lambda: apply(key))
        box.bind('<<ListboxSelect>>', chosen)
        return box

    def int_pane(self, title, text, lo, hi, put, *, hint=None, note=None, readonly=False, kind='integer'):
        self.caption(f'{title} ({kind}):')
        if hint:
            self.hint(hint)
        if note:
            self.hint(note)

        def changed(value):
            try:
                number = int(value, 0)
            except ValueError:
                return
            if lo <= number <= hi:
                self.stage_fields(put(number), redraw=False, quiet=True)
        self.field_entry(text, changed, readonly=readonly)

    def text_pane(self, title, text, put, *, hint=None, valid=lambda value: True):
        self.caption(title)
        if hint:
            self.hint(hint)

        def changed(value):
            if valid(value):
                self.stage_fields(put(value), redraw=False, quiet=True)
        self.field_entry(text, changed)

    def bits_pane(self, title, text, width, put, *, readonly=False, hint=None):
        """A binary field: exactly `width` digits, overwritten in place."""
        from mxl_vanilla_he_extras import bind_overwrite

        self.caption(f'{title} (binary):')
        self.hint(hint or f'({width} bit{"s" if width != 1 else ""})')
        var, box = self.field_entry(text, readonly=readonly)
        if not readonly:
            bind_overwrite(box, var, '01', lambda updated, _pos: self.stage_fields(put(int(updated, 2)), redraw=False,
                                                                                   quiet=True))

    # ----------------------------------------------------------------------------------------------- panes

    def pane(self, iid):
        group, _, field = iid.partition(':')
        record = self.record
        if iid == 'Footer':
            return self.footer_pane()
        if group in self.MAGIC:
            return self.magic_pane(group, field)
        if not field:
            return self.group_pane(group)
        handler = getattr(self, f'pane_{group.split()[0].lower()}', None)
        return handler(field, record) if handler else self.na(field)

    def pane_basic1(self, field, record):
        from mxl_vanilla_he_extras import BASIC_FLAGS, STRUCTURAL_FLAGS

        flags = record['flags']
        if field == 'header':
            return self.bits_pane("'JM' Header", ''.join(bits(ord(c), 8) for c in 'JM'), 16, None, readonly=True)
        title = next(t for k, _w, _l, t in FLAG_NODES if k == field)
        start, width = BASIC_FLAGS[field]
        if field == 'unknown_8':
            text = bits(record['version'], 10) + bits(flags >> start, width)
            return self.bits_pane(title, text, 15, lambda v: {
                'version': v >> 5, 'flags': flags & ((1 << start) - 1) | (v & 31) << start})
        if field in FLAG_BOOLS:
            self.caption(f'{title} (boolean):')
            value = flags >> start & 1
            if field in STRUCTURAL_FLAGS:
                return self.bool_list(value, lambda on: self.stage_structural_flag(field, on))
            return self.bool_list(value, lambda on: self.stage_fields({'flags': flags & ~(1 << start) | on << start}))
        mask = (1 << width) - 1
        return self.bits_pane(title, bits(flags >> start, width), width,
                              lambda v: {'flags': record['flags'] & ~(mask << start) | v << start})

    def pane_location(self, field, record):
        if field == 'ysuffix':
            from mxl_vanilla_he import decode_version
            if getattr(self.win, 'he_decode_version', decode_version(self.win.ch.version)) > 92:
                return self.na('Set Name Has Suffix:')      # Items.txt: only pre-1.10 items have 3 row bits + this bit
            self.caption('Set Name Has Suffix (boolean):')
            return self.bool_list(record['y'] >> 3 & 1, lambda on: self.stage_fields({'y': record['y'] & 7 | on << 3}))
        title = next(t for k, _w, _l, t in LOCATION_NODES if k == field)
        self.caption(f'{title}:')
        self.hint(RO)
        self.field_entry(str(record[field]), readonly=True)

    def pane_item(self, field, record):
        flags = record['flags']
        if field == 'code':
            return self.code_pane(record)
        if not flags & FLAG_EAR or field == 'ear':
            if field == 'ear' and flags & FLAG_EAR:
                return self.group_pane('Item Code')
            return self.na('Item Is NOT an Ear, So:', 'Nothing Available')
        if field == 'ear_class':
            self.caption('Ear Class (list):')
            return self.picker([(k, f'{k} {name}') for k, name in self.field_choices('ear_class')], record['ear_class'],
                               lambda key: self.stage_field('ear_class', key))
        if field == 'ear_level':
            return self.int_pane('Ear Level', str(record['ear_level']), 0, 127, lambda v: {'ear_level': v},
                                 hint='(0 to 127)')
        self.text_pane('Ear Name (text):', record['ear_name'], lambda v: {'ear_name': v}, hint='(2 to 15 characters)',
                       valid=lambda v: 2 <= len(v) <= 15 and v.isascii() and v.isprintable())

    def code_pane(self, record):
        from mxl_creator import body_kind
        from mxl_rc_menu import _creator_for

        code = record['code']
        if code == 'ear ':
            return self.na('Items Type Code:', 'Nothing Available')
        creator = _creator_for(self.win)
        data = self.win.data
        kind = body_kind(data, code)
        self.caption({'armor': 'Armor:', 'weapons': 'Weapons:'}.get(kind, 'Misc:'))
        rows = sorted(((base.code, f'{base.code.strip()} {creator.display_name(base.code)}')
                       for base in creator.bases() if base.code != 'ear ' and body_kind(data, base.code) == kind),
                      key=lambda row: row[1].split(' ', 1)[1].lower())
        self.picker(rows, code, self.select_base)

    def pane_basic2(self, field, record):
        from mxl_creator import SOCKETED_COUNT_BITS

        if field == 'socketed_count':
            return self.int_pane('# Gems Inserted', str(record.get('socketed_count', 0)), 0, 7, None,
                                 hint=f'(0 to {(1 << SOCKETED_COUNT_BITS) - 1}) Change by inserting gems.', readonly=True)
        if record['flags'] & (FLAG_SIMPLE | FLAG_EAR) and field != 'quality':
            return self.na(field)
        if field == 'id':
            self.caption('Unique ID (hex):')
            self.hint('(8 hex chars)')

            def changed(value):
                if len(value) == 8 and all(c in '0123456789abcdefABCDEF' for c in value):
                    self.stage_fields({'id': int(value, 16)}, redraw=False, quiet=True)
            return self.field_entry(f'{record["id"]:08X}', changed)
        if field == 'ilvl':
            return self.int_pane("Item's Level", str(record['ilvl']), 0, 99, lambda v: {'ilvl': v}, hint='(0 to 99)')
        if field == 'quality':
            self.caption("Item's Quality:")
            labels = {1: 'Low', 2: 'Normal', 3: 'Superior', 4: 'Magically Enhanced', 5: 'Part of a Set', 6: 'Rare',
                      7: 'Unique', 8: 'Crafted'}
            rows = [(name, f'{number} {labels[number]}') for name, number in QUALITY_ID.items() if number in labels]
            return self.picker(rows, record.get('quality'), self.stage_quality_here)
        return self.optional_pane(field, record)

    def optional_pane(self, field, record):
        """Picture ID / SelectClassMagicProp: a present flag + a pick list."""
        choices = [(k, label) for k, label in self.field_choices(field) if k is not None]
        if field == 'image':
            self.caption("Item's Alt Graphic:")
            empty = NA
        else:
            self.caption('Class Magic Properties:')
            empty = 'Not Selected'
        value = record.get(field)

        def toggle(on):
            if on and not choices:
                return self.error('This item has no alternate choices.')
            self.stage_field(field, choices[0][0] if on else None)
        self.bool_list(value is not None, toggle)
        if value is None:
            return self.grey(empty)
        self.picker([(k, f'{label}' if field == 'image' else f'{label} ({k})') for k, label in choices], value,
                    lambda key: self.stage_field(field, key))

    def pane_quality(self, field, record):
        quality = record.get('quality')
        if record['flags'] & (FLAG_SIMPLE | FLAG_EAR):
            return self.na(field)
        titles = {'low': 'Low Quality:', 'normal': 'Normal Quality:', 'superior': 'Superior Quality:',
                  'magic': 'Magic Quality:', 'prefix': 'Magic Quality Prefix:', 'suffix': 'Magic Quality Suffix:',
                  'set': 'Set Quality:', 'unique': 'Unique Quality:', 'rare': 'Rare Or Crafted:',
                  'name1': 'RareOrCrafted Name1:', 'name2': 'RareOrCrafted Name2:'}
        title = titles.get(field) or f'RareOrCrafted {"Prefix" if int(field[5:]) % 2 == 0 else "Suffix"}{int(field[5:]) // 2 + 1}:'
        if field == 'normal' and 'charm_affix' in record:
            self.caption(title)
            return self.field_entry(f'{record["charm_affix"][1]}', readonly=True)
        applies = {'low': quality == 'low', 'superior': quality == 'superior', 'prefix': quality == 'magic',
                   'suffix': quality == 'magic', 'set': quality == 'set', 'unique': quality == 'unique',
                   'name1': 'rare_names' in record, 'name2': 'rare_names' in record,
                   'normal': False, 'magic': False, 'rare': False}.get(field, 'rare_affixes' in record)
        if not applies:
            if field in ('magic', 'rare'):
                return self.group_pane('Quality')
            return self.na(title)
        self.caption(title)
        if field in ('low', 'superior'):
            rows = [(k, f'{k} {label}') for k, label in self.field_choices('subquality')]
            return self.picker(rows, record['subquality'], lambda key: self.stage_field('subquality', key))
        if field in ('prefix', 'suffix'):
            rows = [(k, f'{label} ({k})') for k, label in self.field_choices(field)]
            return self.picker(rows, record[field], lambda key: self.stage_field(field, key))
        if field in ('set', 'unique'):
            rows = [(k, f'{label} ({k})') for k, label in self.field_choices('set_unique_id')]
            return self.picker(rows, record['set_unique_id'], lambda key: self.stage_field('set_unique_id', key))
        if field in ('name1', 'name2'):
            index = 0 if field == 'name1' else 1
            rows = [(k, f'{label} ({k})') for k, label in self.rare_options('rare_names')[index]]
            return self.picker(rows, record['rare_names'][index], lambda key: self.stage_rare('rare_names', index, key))
        index = int(field[5:])
        rows = [(k, f'{label} ({k})' if k else label) for k, label in self.rare_options('rare_affixes')[index]]
        self.picker(rows, record['rare_affixes'][index], lambda key: self.stage_rare('rare_affixes', index, key))

    def pane_other(self, field, record):
        import stat_ids as S
        from mxl_creator import QUANTITY_BITS, socket_field_bits

        data = self.win.data
        flags = record['flags']
        if field == 'runeword_id':
            if not flags & FLAG_RUNEWORD or 'runeword_id' not in record:
                return self.na('Rune Word:')
            self.caption('Rune Word:')
            rows = [(k, f'{label} ({k})') for k, label in self.field_choices('runeword_id')]
            return self.picker(rows, record['runeword_id'], lambda key: self.stage_field('runeword_id', key))
        if field == 'personalized_name':
            if 'personalized_name' not in record:
                return self.na('Personalized Name:')
            return self.text_pane('Personalized Name (text):', record['personalized_name'],
                                  lambda v: {'personalized_name': v}, hint='(2 to 15 characters)',
                                  valid=lambda v: 2 <= len(v) <= 15 and v.isascii() and v.isprintable())
        if field == 'tome_bits':
            if 'tome_bits' not in record:
                return self.na('Tomes:')
            return self.bits_pane('Tomes', bits(record['tome_bits'], 5), 5, lambda v: {'tome_bits': v})
        if field == 'realm_bit':
            stamp = getattr(data, 'realm_stamp_bits', 0)
            width = 1 + (stamp if record['realm_bit'] and 'realm_stamp' in record else 0)
            text = bits(record['realm_bit'], 1) + (bits(record['realm_stamp'], stamp) if width > 1 else '')
            return self.bits_pane('TimeStamp', text, width, lambda v: {
                'realm_bit': v >> (width - 1), **({'realm_stamp': v & (1 << stamp) - 1} if width > 1 else {})})
        if field == 'defense':
            if 'defense' not in record:
                return self.na('Defense:')
            cell = data.isc[S.DEFENSE]
            lo, hi = -cell['add'], (1 << cell['bits']) - 1 - cell['add']
            return self.int_pane('Defense', str(record['defense']), lo, hi, lambda v: {'defense': v},
                                 hint=f'({lo} to {hi})')
        if field == 'durability':
            return self.durability_pane(record)
        if field == 'quantity':
            if 'quantity' not in record:
                return self.na('Quantity:')
            top = (1 << QUANTITY_BITS) - 1
            return self.int_pane('Quantity', str(record['quantity']), 0, top, lambda v: {'quantity': v},
                                 hint=f'(0 to {top})')
        if field == 'sockets':
            if 'sockets' not in record:
                return self.na('Number Of Sockets:')
            from mxl_rc_menu import _creator_for
            from mxl_socket_menu import max_sockets

            top = (1 << socket_field_bits(data)) - 1
            cap = max_sockets(_creator_for(self.win), record['code'], record)
            return self.int_pane('Number Of Base Sockets', str(record['sockets']), 0, top, lambda v: {'sockets': v},
                                 hint=f'(0 to {top}, max = {cap} for present Item)', kind='integer')
        if record.get('quality') != 'set':
            return self.na('Set Item List Num Flags:')
        self.int_pane('Set Item List Num Flags', str(record['set_mask']), 0, 31, lambda v: {'set_mask': v},
                      hint='(e.g. 0->0, 1->1, 2->3, 3->7, 4->15, 5->31)')

    def durability_pane(self, record):
        import stat_ids as S

        if 'max_durability' not in record:
            return self.na('Durability:')
        data = self.win.data
        add_max, add_cur = data.isc[S.MAX_DURABILITY]['add'], data.isc[S.DURABILITY]['add']
        top_max, top_cur = (1 << data.isc[S.MAX_DURABILITY]['bits']) - 1 - add_max, (
            1 << data.isc[S.DURABILITY]['bits']) - 1 - add_cur
        self.caption('Durability (integers):')
        ttk.Label(self.details, text='Current Durability:', style='Peach.TLabel').pack(anchor='w')
        if 'durability' not in record:
            self.grey('Indestructible')
        else:
            def current(value):
                number = _parse(value, -add_cur, top_cur)
                if number is not None:
                    self.stage_fields({'durability': number + add_cur}, redraw=False, quiet=True)
            self.field_entry(str(record['durability'] - add_cur), current)
        ttk.Label(self.details, text='Max Durability:', style='Peach.TLabel').pack(anchor='w')

        def maximum(value):
            number = _parse(value, -add_max, top_max)
            if number is None:
                return
            raw = number + add_max
            updates, drop = {'max_durability': raw}, ()
            if raw == add_max:                       # a maximum of 0: indestructible, no current value is stored
                drop = ('durability',)
            elif 'durability' not in self.record:
                updates['durability'] = number + add_cur
            self.stage_fields(updates, redraw=False, quiet=True, drop=drop)
        self.field_entry(str(record['max_durability'] - add_max), maximum)

    def footer_pane(self):
        self.caption('Footer (binary):')
        self.hint('(0 to 7 bits) - Should always be 0\'s')
        text = ''
        try:
            from mxl_creator import decode_item

            end = self.offsets.get('end')
            blob = self.work_blob()
            _rec, size = decode_item(blob, self.win.data)
            if end is not None:
                count = size * 8 - end
                text = bits(int.from_bytes(blob[:size], 'little') >> end, count) if count else ''
        except Exception:
            pass
        self.field_entry(text, readonly=True)

    def work_blob(self):
        from mxl_vanilla_he_extras import encode_modified

        return encode_modified(self.record, self.children, self.win.data) if self.dirty else self.original

    # ---------------------------------------------------------------------------------------------- groups

    def group_pane(self, group):
        record = self.record
        self.caption(f'{group}:')
        self.show_list(self.sentences(group, record))

    def sentences(self, group, record):
        from mxl_vanilla_he_extras import BASIC_FLAGS

        flags = record['flags']
        yes = lambda bit, a, b: a if flags & bit else b
        if group == 'Basic1':
            out = ['Item Header: JM']
            for key, text in (('identified', 'Identified'), ('socketed', 'Socketed'), ('picked_up', 'been Picked Up'),
                              ('ear', 'an Ear'), ('starter', 'a Starter Item'), ('simple', 'Simple'),
                              ('ethereal', 'Ethereal'), ('personalized', 'Personalized'), ('runeword', 'a RuneWord')):
                on = flags >> BASIC_FLAGS[key][0] & 1
                verb = 'has' if key in ('picked_up', 'runeword') else 'is'
                if key == 'runeword':
                    out.append('Item has a RuneWord' if on else 'Item does NOT have a RuneWord')
                elif key == 'picked_up':
                    out.append('Item has been Picked Up' if on else 'Item has NOT been Picked Up')
                else:
                    article = text if on else f'NOT {text}'
                    out.append(f'Item {verb} {article}')
            for key, (start, width) in BASIC_FLAGS.items():
                if key.startswith('unknown_') and key != 'unknown_8':
                    out.append(f'Unknown{key[8:]}: {bits(flags >> start, width)}')
            out.append(f'Unknown8: {bits(record["version"], 10)}{bits(flags >> 27, 5)}')
            return out
        if group == 'Location - View Only':
            return [f'Item Location: {record["location"]}', f'Item Equip Location: {record["equipped"]}',
                    f'Item Column: {record["x"]}', f'Item Row: {record["y"]}', f'Alternate Location: {record["panel"]}']
        if group == 'Item Code':
            out = ['Item is an Ear' if flags & FLAG_EAR else 'Item is NOT an Ear']
            if flags & FLAG_EAR:
                out += [f'Ear Class: {record.get("ear_class")}', f'Ear Level: {record.get("ear_level")}',
                        f'Ear Name: {record.get("ear_name")}']
            return out + [f'Item Type Code: {record["code"].strip()}']
        if group == 'Basic2':
            if flags & (FLAG_SIMPLE | FLAG_EAR):
                return ['Item has no further basic fields']
            return [f'Gems Inserted: {record.get("socketed_count", 0)}', f'Unique ID: {record["id"]:08X}',
                    f'Item Level: {record["ilvl"]}', f'Quality: {record["quality"].title()}',
                    'Item has an Alt Graphic: ' + (str(record['image']) if record.get('image') is not None else 'No'),
                    'Class Magic Properties: ' + (str(record['auto_affix']) if record.get('auto_affix') is not None
                                                  else 'None')]
        if group == 'Quality':
            if flags & (FLAG_SIMPLE | FLAG_EAR):
                return ['Item has no quality']
            out = [f'Quality: {record["quality"].title()}']
            for key in ('subquality', 'prefix', 'suffix', 'set_unique_id', 'rare_names', 'rare_affixes'):
                if key in record:
                    out.append(f'{key.replace("_", " ").title()}: {record[key]}')
            return out
        defense = f'Item Defense: {record["defense"]}' if 'defense' in record else 'Item does NOT have Defense'
        if 'max_durability' not in record:
            durability = 'Item does NOT have Durability'
        elif 'durability' not in record:
            durability = 'Item Durability: Indestructible'
        else:
            durability = f'Item Durability: {record["durability"]}/{record["max_durability"]}'
        out = [yes(FLAG_RUNEWORD, f'Item Rune Word: {record.get("runeword_id")}', 'Item does NOT have a Rune Word'),
               f'Item is Personalized: {record["personalized_name"]}' if 'personalized_name' in record
               else 'Item is NOT Personalized',
               'Item has Tomes' if 'tome_bits' in record else 'Item does NOT have Tomes', defense, durability,
               f'Item Quantity: {record["quantity"]}' if 'quantity' in record else 'Item does NOT have Quantity',
               f'Number of \'base\' Sockets: {record["sockets"]}' if 'sockets' in record else
               'Item does NOT have Sockets',
               f'Set Item Number (5 flags): {record["set_mask"]}' if record.get('quality') == 'set' else None,
               'TimeStamp' if record.get('realm_bit') else None]
        return [line for line in out if line]

    def magic_pane(self, group, field):
        record = self.record
        title = MAGIC_TITLES[group]
        if not self.magic_available(group):
            return self.na(f'{title} Attribute:' if field else f'{title} Attributes:')
        if field:
            self.caption(f'{title} Attribute:')
            return self.magic_slot(group, int(field))
        from mxl_statnames import vanilla_stat_value

        self.caption(f'{title} Attributes:')
        lines = [vanilla_stat_value(self.win.data, s['id'], s.get('param'), s['value'])
                 for s in record.get(self.MAGIC[group], ())]
        self.show_list([*lines, '[1st empty slot]'])

    def attribute_tree(self, choices, current, pick):
        """The inline attribute category tree of a magic slot (Not Defined, Absorb, Attack, ...)."""
        import json
        from pathlib import Path

        catalog = json.loads(Path(__file__).with_name('mxl_he_magic_tree.json').read_text(encoding='utf-8'))
        labels, children = catalog['labels'], catalog['children']
        names = dict(choices)
        frame = ttk.Frame(self.details, style='Peach.TFrame')
        frame.pack(fill='both', expand=True)
        tree = ttk.Treeview(frame, show='tree', selectmode='browse', height=7, style='Guide.Treeview')
        bar = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        tree.pack(side='left', fill='both', expand=True)
        items, shown = {}, set()
        tree.insert('', 'end', iid='none', text='Not Defined')
        items['none'] = None

        def fill(node, members):
            for member in members:
                if member in ('NotDefined', 'ByLevel', 'ByTime', 'NotVisible'):
                    continue
                if isinstance(member, str):
                    branch = tree.insert(node, 'end', text=labels[member])
                    fill(branch, children.get(member, ()))
                elif member in names:
                    item = tree.insert(node, 'end', text=names[member])
                    items[item] = member
                    shown.add(member)

        fill('', children.get('AllMagic', ()))
        extra = [sid for sid in names if sid not in shown]
        if extra:
            fill(tree.insert('', 'end', text='Other'), extra)
        for iid, sid in items.items():
            if sid == current and sid is not None:
                parent = tree.parent(iid)
                while parent:
                    tree.item(parent, open=True)
                    parent = tree.parent(parent)
                tree.selection_set(iid)
                tree.see(iid)
        if current is None:
            tree.selection_set('none')
        from mxl_vanilla_he import guided
        guided(tree).guides.refresh()

        def chosen(_event=None):
            selected = next(iter(tree.selection()), None)
            if selected in items and items[selected] != current:
                self.page.after_idle(lambda: pick(items[selected]))
        tree.bind('<<TreeviewSelect>>', chosen)
        return tree

    def stage_quality_here(self, quality):
        self.stage_quality(quality, keep='Basic2:quality')

    def stage_rare(self, field, index, value):
        edited = list(self.record[field])
        edited[index] = value
        self.stage_field(field, edited)

    def rare_options(self, field):
        from mxl_rc_menu import _creator_for

        creator = _creator_for(self.win)
        code = self.record['code']
        if field == 'rare_names':
            names = creator.rare_name_choices(code)
            return ([(creator.rare_names_stored((key, 0))[0], name) for key, name in names['rareprefix']],
                    [(creator.rare_names_stored((0, key))[1], name) for key, name in names['raresuffix']])
        return tuple([(None, 'No affix'), *((key, label) for key, label, _ in
                                           creator.affix_choices('magic' + kind, code, self.record['ilvl'], rare=True))]
                     for kind in ('prefix', 'suffix')) * 3


def _parse(value, lo, hi):
    try:
        number = int(value, 0)
    except ValueError:
        return None
    return number if lo <= number <= hi else None
