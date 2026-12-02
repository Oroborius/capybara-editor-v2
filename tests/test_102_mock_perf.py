"""Mock Mode responsiveness: edits are debounced to one Check per pause (focus changes without an edit re-check
nothing), and Generate rebuilds the Mock page at most once. Timings are printed for the log."""
import os
import time

import glob
import shutil

import capytest as T

MODE = 'gui'
G = T.G
GAME = os.environ.get('MXL_TEST_VANILLA_GAME') or ''


def _saves():
    m = os.path.join(T.REPO, '.cache', 'samples', 'mock')
    if not glob.glob(os.path.join(m, '*.d2s')) or not os.path.isfile(os.path.join(GAME, 'd2data.mpq')):
        return None
    dst = T.guard(os.path.join(T.tmp(), 'perfsaves'), 'mock save copies')
    if not os.path.isdir(dst):
        os.makedirs(dst)
        shutil.copy(os.path.join(m, 'clone-90.d2s'), dst)
    return dst


_S = _saves()
ENV = {'MXL_GAME': 'vanilla', 'MXL_GAME_DIR': GAME, **({'MXL_SAVE_DIR': _S} if _S else {})}
WAIT_TABS = True


def _say(text):
    with open(os.environ.get('CAPY_PERF_OUT') or os.devnull, 'a') as f:
        f.write(text + '\n')


@T.test
def checks_are_debounced_and_generate_rebuilds_once():
    if _S is None:
        T.skip('no vanilla install / mock samples')
    import mxl_mock_gui as MG
    import mxl_mock as M
    cw = T.chartab()
    cw.he_menu.invoke('Mock Mode')
    T.pump(10, 0.02)
    page = MG._state['page']
    calls = []
    orig = M.validate

    def counting(*a, **k):
        calls.append(1)
        return orig(*a, **k)
    M.validate = counting
    try:
        t0 = time.perf_counter()
        page.check()
        _say(f'one check: {1000 * (time.perf_counter() - t0):.0f} ms')
        calls.clear()
        for v in ('90', '91', '92', '93', '94'):        # five quick edits
            page.ov['level'].set(v)
        T.pump(5, 0.02)
        T.eq(len(calls), 0, 'no check while the edits are still coming')
        T.pump(40, 0.05)
        T.eq(len(calls), 1, 'one check after the pause')
        calls.clear()
        for _ in range(10):                              # focus moves / Enter without a change
            page._live(0)
        T.eq(len(calls), 0, 'unchanged fields are not re-checked')
        page.ov['level'].set('95')
        page._live(0)
        T.eq(len(calls), 1, 'a changed field is re-checked at once')
        T.pump(40, 0.05)
        T.eq(len(calls), 1, 'and not again after the pause')
        # Generate: how often is the Mock page built?
        built = []
        o_init = MG.MockPage.__init__

        def counting_init(self, *a, **k):
            built.append(1)
            return o_init(self, *a, **k)
        MG.MockPage.__init__ = counting_init
        try:
            page.ov['level'].set('99')
            T.pump(40, 0.05)
            page.name.set('PerfMock')
            t0 = time.perf_counter()
            T.check(page.generate() is not None, 'generated')
            _say(f'generate: {1000 * (time.perf_counter() - t0):.0f} ms, page builds: {len(built)}')
            T.pump(20, 0.02)
        finally:
            MG.MockPage.__init__ = o_init
        T.check(len(built) <= 1, f'the Mock page is built at most once by Generate ({len(built)})')
    finally:
        M.validate = orig


T.main(globals())
