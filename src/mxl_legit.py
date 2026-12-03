"""Legit mode (folder profiles such as vanilla 1.14d; Median XL has no such mode).

While it is on, a character may only be written, and an item only be built, when the server's legit rules
(the dev kit's validator, vendored unchanged as package d2bt, MIT) find nothing impossible in it. The rules are run on
the bytes the editor would write, against the stock 1.14d tables of the selected Diablo II folder. 'impossible'
findings refuse the write; 'suspicious' ones only warn. No Tk in here."""
from mxl_char import CharError

SETTING = 'legit_mode'
LABEL = "Legit mode: checked against the server's rules"
IMPOSSIBLE, SUSPICIOUS = 'impossible', 'suspicious'


def _profile():
    try:
        import mxl_profile
        return mxl_profile.active() or {}
    except Exception:
        return {}


def supported():
    return bool(_profile().get('supported'))


def enabled():
    """Legit mode is on (setting 'legit_mode') for a loaded folder profile."""
    try:
        import settings
        on = bool(settings.get(SETTING))
    except Exception:
        on = False
    return on and supported()


def set_enabled(on):
    import settings
    settings.put(SETTING, bool(on))


def game_dir():
    p = _profile()
    return p.get('base_dir') or p.get('game_dir') or ''


class LegitError(CharError):
    def __init__(self, message, findings=()):
        super().__init__(message)
        self.findings = list(findings)


class Unavailable(Exception):
    pass


_VALIDATORS = {}


def _validator():
    """The dev kit's own validator (vendored unchanged: package d2bt, commit in d2bt/VENDORED.txt), so the editor
    and the server give the same verdict. Its table cache lives in the editor's user folder."""
    import os
    try:
        import paths
        os.environ.setdefault('D2BT_HOME', os.path.join(paths.USER_DIR, 'legit'))
    except Exception:
        pass
    import sys
    here = os.path.dirname(os.path.abspath(__file__))     # Windows build: d2bt is a folder in _internal
    if here not in sys.path:
        sys.path.append(here)
    import time
    key = game_dir()
    hit = _VALIDATORS.get(key)
    if hit is not None:                 # one per game folder: finding the tables walks the folder (~1 ms a call,
        return hit                      # hundreds of calls per list / menu: the creator and right-click hung)
    with _BUILD_LOCK:                   # one build at a time (the background warm-up and the window share it)
        hit = _VALIDATORS.get(key)
        if hit is not None:
            return hit
        failed = _FAILED.get(key)
        if failed and time.monotonic() - failed[0] < 300:     # a failed build is not redone on every call
            raise Unavailable(failed[1])
        try:
            from d2bt.legit import stock_validator
            started = time.monotonic()
            v = _VALIDATORS[key] = stock_validator(key)
            took = time.monotonic() - started
            if took > 3:
                log_info(f'legit tables read in {took:.1f} s')
            return v
        except Exception as e:
            msg = f"the stock Diablo II tables could not be read ({e}); Legit mode cannot check anything"
            _FAILED[key] = (time.monotonic(), msg)
            log_info('legit tables: ' + msg)
            raise Unavailable(msg)


_FAILED = {}
_BUILD_LOCK = __import__('threading').Lock()
_WARMING = set()


def ready():
    """The validator when it is built, else None - and its build is started in the background. For the window's
    hot paths (an item's red border, a menu's unique list): they never wait for the tables (tester on Fedora with a
    modded folder: reading them took a minute, the window froze while every item asked)."""
    key = game_dir()
    hit = _VALIDATORS.get(key)
    if hit is not None or key in _WARMING:
        return hit
    _WARMING.add(key)
    import threading

    def build():
        try:
            _validator()
        except Exception:
            pass
        finally:
            _WARMING.discard(key)
            for cb in list(_ON_READY):
                try:
                    cb()
                except Exception:
                    pass
    threading.Thread(target=build, name='legit-tables', daemon=True).start()
    return None


_ON_READY = []                          # called (in the build thread) once a background build ends


def log_info(msg):
    try:
        import mxl_log
        mxl_log.log.info('%s', msg)
    except Exception:
        pass


def prepare():
    """Loads the stock tables (a few seconds the first time); never raises."""
    try:
        v = _validator()
    except Exception:
        return False
    try:                                # the string tables the first unique / set check reads (~100 ms): now, not on the first draw
        from d2bt.itemgen import required_stats
        with _no_text():
            required_stats(v, 7, 0, '', 99)
    except Exception:
        pass
    return True


def _finding(item, rule, detail, severity=IMPOSSIBLE):
    from d2bt.legit import Finding
    return Finding(item, rule, detail, severity)


def craft_ilvl_cap():
    """The highest item level a crafted item can have (1.14d PlrTrade.cpp:850 cube output: int(clvl * plvl / 100) +
    int(base ilvl * ilvl / 100), CubeMain plvl / ilvl; stock 50/50: 49 + 49 = 98 at clvl 99 and base ilvl 99) - the
    D2O server's craft_ilvl_cap, over every enabled crafting recipe."""
    try:
        from d2bt.itemgen import craft_ilvl_cap as cap        # d2bt 3b379f6: the server's own rule ('craft-ilvl')
        caps = [cap(r) for r in _validator().crafts]
        return max(caps) if caps else 98
    except Exception:
        return 98


_CHAR_VERDICT = {}


def check_character(data):
    """Findings of the bytes of a .d2s (an unreadable save counts as hacked, like the server). Cached by the bytes:
    a save checks the file as it was (just checked on load) and as it will be."""
    import hashlib
    key = (game_dir(), hashlib.blake2b(bytes(data), digest_size=16).digest())
    hit = _CHAR_VERDICT.get(key)
    if hit is None:
        hit = _CHAR_VERDICT[key] = _check_character(data)
        while len(_CHAR_VERDICT) > 8:
            _CHAR_VERDICT.pop(next(iter(_CHAR_VERDICT)))
    return list(hit)


def _check_character(data):
    import os
    import tempfile
    from d2bt.lint.savescan import SaveError, UnknownStatError
    v = _validator()
    fd, path = tempfile.mkstemp(suffix='.d2s')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(bytes(data))
        try:
            char = v.parse(path)
        except UnknownStatError as e:
            return [_finding('character', 'stat', f'{e} (hacked)')]
        except (SaveError, IndexError, KeyError, ValueError) as e:
            return [_finding('character', 'unreadable', str(e))]
        with _no_text():
            return v.validate(char)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


_NO_TEXT = __import__('threading').local()


def _skip_display_text():
    """validate_item only needs which stats a unique / set / runeword item must carry: required_stats also builds a
    tooltip line for each (~65 % of a check, unused there). Its text is blanked on this thread while a check runs;
    other callers (the converter) keep the real text."""
    from d2bt.itemgen import statvocab
    if not getattr(statvocab.display, '_capy_wrapped', False):
        real = statvocab.display

        def display(*a, **k):
            return '' if getattr(_NO_TEXT, 'on', False) else real(*a, **k)
        display._capy_wrapped = True
        statvocab.display = display


class _no_text:
    def __enter__(self):
        try:
            _skip_display_text()
            _NO_TEXT.on = True
        except Exception:
            pass

    def __exit__(self, *exc):
        _NO_TEXT.on = False


def check_item(blob):
    """Findings of an item blob (the item plus its socketed items), read by the dev kit's own item reader."""
    from d2bt.lint.savescan import SaveError, UnknownStatError, Usage, _item
    v = _validator()
    buf, items, u, pos = bytes(blob), [], Usage(''), 0
    try:
        while pos < len(buf):
            pos, flags, nsock = _item(buf, pos, v.save_tables, u, items)
            for _ in range(nsock if flags >> 11 & 1 else 0):
                pos, _f, _n = _item(buf, pos, v.save_tables, u, items[-1].children)
    except UnknownStatError as e:
        return [_finding('item', 'stat', f'{e} (hacked)')]
    except (SaveError, IndexError, KeyError, ValueError) as e:
        return [_finding('item', 'unreadable', str(e))]
    out = []
    with _no_text():
        for it in items:
            out.extend(v.validate_item(it))
    return out


def max_sockets(rec, have=0):
    """Most sockets the server accepts on the item record rec (d2bt.legit validate_item's rule): the base's gemsockets
    capped by its item type's MaxSock at the item level; magic / rare / set / unique / crafted items only up to the
    quest allowance (2 magic, 1 others) or the sockets they already have (innate). None when it cannot be told."""
    try:
        from d2bt.legit import to_int
    except ImportError:
        from d2bt.tooltip.data import to_int
    try:
        v = _validator()
        base = v.bases[rec['code'].strip()][1]
        ilvl = rec.get('ilvl') or 1
        col = 'maxsock1' if ilvl <= 25 else 'maxsock25' if ilvl <= 40 else 'maxsock40'
        top = min(to_int(base.get('gemsockets')), to_int(v.item_types.get(base.get('type'), {}).get(col)))
        q = rec.get('quality')
        if q in ('magic', 'rare', 'set', 'unique', 'crafted'):
            top = min(top, max(2 if q == 'magic' else 1, have))
        return top
    except Exception:
        return None


def impossible(findings):
    return [f for f in findings if f.severity == IMPOSSIBLE]


def summary(findings, limit=6):
    """Short text: one line per finding (item: rule - detail), the rest counted."""
    lines = [f'{f.item}: {f.rule} - {f.detail}' for f in findings[:limit]]
    if len(findings) > limit:
        lines.append(f'... and {len(findings) - limit} more')
    return '\n'.join(lines)


def refusal(findings):
    return (f'{LABEL}.\nNothing was written: {len(findings)} impossible '
            f'{"thing" if len(findings) == 1 else "things"} found.\n' + summary(findings))


def _new_findings(bad, before):
    """The impossible findings of bad that the file did not already have (an edit is judged by what it adds: a
    character holding other non-legit items can still have one item edited - user report)."""
    import collections
    try:
        old = collections.Counter((f.item, f.rule, f.detail) for f in impossible(check_character(before)))
    except Exception:
        return bad
    out = []
    for f in bad:
        k = (f.item, f.rule, f.detail)
        if old[k] > 0:
            old[k] -= 1
        else:
            out.append(f)
    return out


def guard_character(content, before=None):
    """Called with the bytes about to be written (and the file's bytes before, when there are any).
    -> suspicious findings (warn); raises LegitError for impossible findings the change ADDS."""
    if not enabled():
        return []
    try:
        findings = check_character(content)
    except Unavailable as e:
        raise LegitError(f'{LABEL}.\nNothing was written: {e}')
    bad = impossible(findings)
    if bad and before:
        bad = _new_findings(bad, before)
    if bad:
        raise LegitError(refusal(bad), bad)
    return [f for f in findings if f.severity == SUSPICIOUS]


def guard_item(blob):
    """-> suspicious findings; raises LegitItemError on impossible ones."""
    if not enabled():
        return []
    try:
        findings = check_item(blob)
    except Unavailable as e:
        raise LegitItemError(f'{LABEL}.\nNot created: {e}')
    bad = impossible(findings)
    if bad:
        raise LegitItemError(refusal(bad).replace('Nothing was written', 'Not created'), bad)
    return [f for f in findings if f.severity == SUSPICIOUS]


class LegitItemError(Exception):
    def __init__(self, message, findings=()):
        super().__init__(message)
        self.findings = list(findings)


_BLOB_VERDICT = {}


def item_is_illegit(blob):
    """Legit Mode on and the item blob has impossible findings (cached by its bytes; the pages draw a red border).
    False when the mode is off or the tables cannot be read."""
    if not blob or not enabled():
        return False
    key = bytes(blob)
    if key not in _BLOB_VERDICT and ready() is None:
        return False                    # the tables are still being read: no border yet, never a frozen window
    if key not in _BLOB_VERDICT:
        try:
            _BLOB_VERDICT[key] = bool(impossible(check_item(key)))
        except Exception:
            return False
        if len(_BLOB_VERDICT) > 4000:
            _BLOB_VERDICT.clear()
    return _BLOB_VERDICT[key]


ILLEGIT_BORDER = '#ff3030'


def carry1_extras(ch):
    """Legit Mode: id()s of the blobs of the character's carry1 uniques beyond the first of each row (Annihilus,
    Hellfire Torch, Gheed's Fortune: one carried; inventory, stash, cube, belt all count, the worn one and the
    mercenary's do not - dev kit e5ae31d, Game.exe 0x55CA40). The first copy stays clean, the extras get the red
    border. Empty when the mode is off."""
    if ch is None or not enabled():
        return set()
    try:
        uniques = _validator().uniques
    except Exception:
        return set()
    seen, extras = set(), set()
    for e in getattr(ch, 'items', ()):
        it = e.it
        uid = it.get('set_unique_id')
        if it.get('quality') != 'unique' or it.get('location') == 1 or uid is None or not 0 <= uid < len(uniques):
            continue
        if uniques[uid].get('carry1') != '1':
            continue
        if uid in seen:
            extras.add(id(e.blob))
        seen.add(uid)
    return extras


def entry_is_illegit(blob, extras=()):
    return id(blob) in extras or item_is_illegit(blob)
