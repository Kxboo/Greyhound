"""What the export is doing, by step, function and item: the one tracer every step uses.

    trace.begin('converting pictures', 'convert._image_job')      a step starts
    trace.item(812, 7865, 'i_brick_c (color)')                    the item it is on (stored; shown by the watcher)
    trace.end()                                                    the step ends

What the log shows:
    [19:39:49] >> exporting the models for Black Ops 3  [Greyhound.exe assets export]      a step that takes a while: when it starts
    [19:40:11]       22 s - 212 of 2076: hardware_plywood_osb_bare_01_48                     how far it is (only when that changed)
    [19:42:35] << exporting the models for Black Ops 3  done in 2 min 46 s                  when it ends
    [19:46:09] -- listing the material description files  [convert.run]  0 s                 a step that was over in a moment: one line
The indent shows which step a line belongs to. Nothing here changes what the export does; it only says it.
"""
import functools
import threading
import time

_lock = threading.Lock()
_stack = []          # [step dict: label, fn, t0, item, printed, last]
_say = [print]
_watch = {'thread': None, 'every': 15.0}
QUICK = 2.0          # a step over within this many seconds is one line, not two


def use(say, every=15.0):
    """route the tracer's lines through say (the export's own log) and start the watcher once"""
    _say[0] = say
    _watch['every'] = every
    if _watch['thread'] is None:
        t = threading.Thread(target=_watcher, daemon=True)
        _watch['thread'] = t
        t.start()


def _clock(s):
    s = int(s)
    return '%d s' % s if s < 90 else '%d min %02d s' % (s // 60, s % 60)


def _out(text):
    try:
        _say[0](text)
    except Exception:          # noqa: BLE001 - the log must never stop the export
        pass


def _show_started(now, force=False):
    """(under the lock) the >> lines of the running steps that are past QUICK (or all, force) and not shown yet, outer first"""
    lines = []
    for depth, st in enumerate(_stack):
        if not st['printed'] and (force or now - st['t0'] >= QUICK):
            st['printed'] = True
            lines.append('[%s] %s>> %s  [%s]' % (time.strftime('%H:%M:%S', time.localtime(st['t0'])), '   ' * depth, st['label'], st['fn']))
    return lines


def _watcher():
    while True:
        with _lock:
            pending = any(not s['printed'] for s in _stack)
        time.sleep(0.5 if pending else 1.0)
        now = time.time()
        with _lock:
            if not _stack:
                continue
            lines = _show_started(now)
            st = _stack[-1]
            due = now - st.get('shown_at', st['t0']) >= _watch['every']
            if st['printed'] and due and st['item'] and st['item'] != st['last']:
                st['last'] = st['item']
                st['shown_at'] = now
                lines.append('[%s] %s%s - %s' % (time.strftime('%H:%M:%S'), '   ' * len(_stack), _clock(now - st['t0']), st['item']))
        for ln in lines:
            _out(ln)


def step(label):
    """decorator: the function is a named step of the export"""
    def wrap(f):
        name = '%s.%s' % (f.__module__.rsplit('.', 1)[-1], f.__name__)

        @functools.wraps(f)
        def inner(*a, **k):
            begin(label, name)
            ok = False
            try:
                r = f(*a, **k)
                ok = True
                return r
            finally:
                end(ok)
        return inner
    return wrap


def begin(label, name=''):
    with _lock:
        _stack.append(dict(label=label, fn=name or label, t0=time.time(), item='', printed=False, last=''))


def end(ok=True):
    now = time.time()
    with _lock:
        if not _stack:
            return
        st = _stack[-1]
        if st['printed']:
            _stack.pop()
            lines = ['[%s] %s<< %s  %s in %s' % (time.strftime('%H:%M:%S'), '   ' * len(_stack), st['label'], 'done' if ok else 'STOPPED (error)', _clock(now - st['t0']))]
        else:
            # over in a moment: one line (an outer step's >> line first, when it has not been shown yet)
            _stack.pop()
            lines = _show_started(now, force=True) + ['[%s] %s-- %s  [%s]  %s%s' % (time.strftime('%H:%M:%S'), '   ' * len(_stack), st['label'], st['fn'],
                                                                       _clock(now - st['t0']), '' if ok else '  STOPPED (error)')]
    for ln in lines:
        _out(ln)


def item(i, n=None, what=''):
    """the item the innermost step is on (cheap: stored, shown by the watcher)"""
    with _lock:
        if _stack:
            _stack[-1]['item'] = ('%s of %s: %s' % (i, n, what) if n else '%s: %s' % (i, what)) if what else ('%s of %s' % (i, n) if n else str(i))
