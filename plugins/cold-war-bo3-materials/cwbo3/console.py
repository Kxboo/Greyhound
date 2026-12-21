"""Colour for the export window and support text for its log files (2026-12-09).

What the user sees: the window the Map Kit opens for "Export map" (mapkit.py export-bo3 in a cmd window). Every line it prints goes to that
window AND to the log files (export_bo3_last_run.txt in the plug-in's data folder, <map>_export_log.txt beside the package). Only the
window is coloured: the files stay plain text, so they can be sent to the author and read anywhere.

Colour is added by the KIND of line, read from the words the export already writes ("!!", "LEFT OUT", ">>", "<< ... done in", "COMPLETE",
"Traceback" ...), so no message has to change. It is used only when the output is a real console and Windows accepts escape codes
(ENABLE_VIRTUAL_TERMINAL_PROCESSING); otherwise nothing changes. NO_COLOR or CWBO3_COLOUR=off turn it off.

    step      bright cyan    a step begins (>> part 1 of 4, == part, [1/5], WHAT WILL HAPPEN)
    sub       cyan           a step inside a step begins (>> ...)
    done      green          a step finished (<< ... done in, -- quick step, ok, COMPLETE, PACKAGE:)
    warn      yellow         !! lines, NOTE:, INCOMPLETE
    leftout   magenta        something is left out / not made / not exported
    error     red            Traceback, Error: lines, STOPPED (error), NOT STARTED, NO PACKAGE
    time      grey           time: lines, progress ticks (15 s - 121 of 1083), notes
    info      dim cyan       the support header
    banner    white on red   the crash banner
    paths in otherwise plain lines are blue; the clock at the start of a line is grey.
"""
import json
import os
import platform
import re
import shutil
import sys
import time
from pathlib import Path

CODES = dict(step='1;96', sub='96', done='92', done_big='1;92', warn='93', warn_big='1;93', leftout='95', error='91', error_big='1;91',
             time='90', info='36', banner='1;97;41', path='94', clock='90')
RESET = '\x1b[0m'

_CLOCK = re.compile(r'^(\s*\[(?:\d\d:\d\d:\d\d|\+\s*\d+s|\d\d:\d\d:\d\d \+\s*\d+s)\]\s?)')
_PROGRESS = re.compile(r'^(\d+ min )?\d+ s - ')
_EXC = re.compile(r'^[A-Za-z_][\w.]*(Error|Exception|Exit|Interrupt)(:|$)')
_PATH = re.compile(r'([A-Za-z]:\\[^\s"\'<>|]*)')
_LEFT = re.compile(r'\bleft out\b|\bNOT EXPORT|\bNOT MADE\b|\bNOT written\b|\bNOT WRITTEN\b|\bNOT added\b|\bNOT placed\b|\bnot exported\b', re.I)
_ERRWORDS = ('NOT STARTED', 'NOT POSSIBLE', 'NO PACKAGE', 'NOTHING TO RESUME', 'STOPPED', 'FAILED', 'ERROR', 'CRASH', 'WAS NOT MADE')


def clock12(t=None):
    """4:48 pm"""
    return time.strftime('%I:%M %p', time.localtime(t)).lstrip('0').lower()


def date_long(t=None):
    """Wednesday 9 December 2026"""
    lt = time.localtime(t)
    return '%s %d %s' % (time.strftime('%A', lt), lt.tm_mday, time.strftime('%B %Y', lt))


def duration(s):
    s = int(round(s))
    return '%d s' % s if s < 90 else '%d min %02d s' % (s // 60, s % 60) if s < 3600 else '%d h %02d min' % (s // 3600, (s % 3600) // 60)


# ---------------------------------------------------------------------------------------------------------------- colour on or off
def colour_ok(stream):
    """True when stream is a real console that takes escape codes (switched on here for Windows' console); silent False otherwise"""
    if os.environ.get('NO_COLOR') or os.environ.get('CWBO3_COLOUR', '').strip().lower() in ('off', '0', 'no', 'false'):
        return False
    try:
        if stream is None or not stream.isatty():
            return False
    except (AttributeError, ValueError, OSError):
        return False
    if os.name != 'nt':
        return os.environ.get('TERM', '') not in ('', 'dumb')
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes
        handle = msvcrt.get_osfhandle(stream.fileno())
        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        mode = wintypes.DWORD()
        if not k32.GetConsoleMode(wintypes.HANDLE(handle), ctypes.byref(mode)):
            return False
        if mode.value & 0x0004:          # ENABLE_VIRTUAL_TERMINAL_PROCESSING already on
            return True
        return bool(k32.SetConsoleMode(wintypes.HANDLE(handle), mode.value | 0x0004))
    except Exception:          # noqa: BLE001 - no colour is never an error
        return False


# ---------------------------------------------------------------------------------------------------------------- what kind of line
def classify(line):
    """the kind of one line (see the table at the top), or None for a plain line"""
    s = _CLOCK.sub('', line, count=1).strip()
    if not s:
        return None
    if s.startswith('*** '):
        return 'banner'
    if s.startswith('Traceback (most recent call last)') or (s.startswith('File "') and ', line ' in s) or _EXC.match(s) or 'STOPPED (error)' in s:
        return 'error'
    up = s.upper()
    if s.startswith('!!') and any(w in up for w in _ERRWORDS):
        return 'error_big' if 'NOT STARTED' in up or 'NO PACKAGE' in up or 'NOT POSSIBLE' in up or 'STOPPED' in up else 'error'
    if s.startswith(('ERROR', 'Error:', 'error:', 'FAIL ', 'FAIL:', 'FAILED')):
        return 'error'
    if s.startswith('INCOMPLETE'):
        return 'warn_big'
    if s.startswith(('COMPLETE', 'PACKAGE:', 'The package was made')):
        return 'done_big'
    if _LEFT.search(s):
        return 'leftout'
    if s.startswith('!!') or ' !! ' in s[:12] or s.startswith(('NOTE:', 'Note:', 'WARNING', 'Warning:', 'warning:')):
        return 'warn'
    if s.startswith('>> part ') or s.startswith(('== ', 'WHAT WILL HAPPEN', 'PUTTING THE PACKAGE TOGETHER', 'RESUMING')) or re.match(r'^\[\d+/\d+\] ', s):
        return 'step'
    if s.startswith('>> '):
        return 'sub'
    if s.startswith('<< part ') and ' done in ' in s:
        return 'done_big'
    if (s.startswith('<< ') and ' done in ' in s) or (s.startswith('-- ') and re.search(r'\]\s+\d[\w ]* s$', s)) or s.startswith(('ok ', 'ok:', 'ok  ', 'INSTALL:')):
        return 'done'
    if s.startswith(('time:', 'Time:', 'TIME:', 'note:', 'waiting for ')) or _PROGRESS.match(s):
        return 'time'
    if s.startswith(('LOG:', 'SUPPORT')) or (s.startswith('---') and set(s) == {'-'}) or (s.startswith('===') and set(s) == {'='}):
        return 'info'
    return None


def paint(line, kind):
    """the line with escape codes for its kind (a plain line: its paths blue, its clock grey)"""
    m = _CLOCK.match(line)
    head, rest = (m.group(1), line[m.end():]) if m else ('', line)
    out = '\x1b[%sm%s%s' % (CODES['clock'], head, RESET) if head else ''
    if kind is None:
        res, pos = [], 0
        for p in _PATH.finditer(rest):
            if p.start() < pos:          # inside a path already coloured (one with spaces)
                continue
            path = _with_spaces(rest, p.start(), p.group(1))
            tail = ''
            while path and path[-1] in '),.;:' and (path[-1] != ')' or path.count(')') > path.count('(')):
                path, tail = path[:-1], path[-1] + tail
            res.append(rest[pos:p.start()] + '\x1b[%sm%s%s%s' % (CODES['path'], path, RESET, tail))
            pos = p.start() + len(path) + len(tail)
        return out + ''.join(res) + rest[pos:]
    return out + '\x1b[%sm%s%s' % (CODES.get(kind, '0'), rest, RESET)


_EXISTS = {}


def _with_spaces(line, start, plain):
    """(2026-12-09, the user's Prepare window: 'C:\\Call of Duty Black Ops Cold War' was blue only up to 'C:\\Call') a path with spaces: the
    longest stretch from start, cut at a space, that EXISTS on disk; a path not written yet keeps the no-space match"""
    rest = line[start:]
    cuts = [i for i, ch in enumerate(rest) if ch == ' '][:16] + [len(rest)]
    for i in reversed(cuts):
        base = rest[:i].rstrip(' ')          # Windows finds 'X  ' as 'X': never colour the spaces after a path
        cand = base.rstrip('),.;:')
        if ' ' not in cand or len(cand) <= len(plain):
            continue
        hit = _EXISTS.get(cand)
        if hit is None:
            try:
                hit = _EXISTS[cand] = os.path.exists(cand)
            except (OSError, ValueError):
                hit = _EXISTS[cand] = False
        if hit:
            return base
    return plain


# ---------------------------------------------------------------------------------------------------------------- where the export is
class Steps:
    """follows the step lines of the export (the tracer's >> / << lines, the window's own headlines) so a crash can say where it was"""

    def __init__(self):
        self.stack = []          # [label] of the open >> steps, outer first
        self.headline = ''          # the last headline of the window itself ("Reading the placed models ...")
        self.failed = ''          # the step that said STOPPED (error)
        self.top = []          # [dict(label, start, end, ok)] the outermost steps, in order
        self.traceback = False

    def feed(self, line):
        m = _CLOCK.match(line)
        body = line[m.end():] if m else line
        s = body.strip()
        if not s:
            return
        depth = (len(body) - len(body.lstrip(' '))) // 3
        if s.startswith('>> '):
            label = re.sub(r'\s{2}\[[^\]]*\]$', '', s[3:]).strip()
            del self.stack[depth:]
            self.stack.append(label)
            if depth == 0:
                self.top.append(dict(label=label, start=time.time(), end=None, ok=None))
        elif s.startswith('<< '):
            label = re.split(r'\s{2}(done in|STOPPED)', s[3:])[0].strip()
            ok = 'STOPPED (error)' not in s
            if not ok and not self.failed:
                self.failed = ' > '.join(self.stack[:depth] + ([label] if self.stack[depth - 1:depth] != [label] or not depth else []))
            del self.stack[depth:]
            if depth == 0 and self.top and self.top[-1]['label'] == label and self.top[-1]['end'] is None:
                self.top[-1].update(end=time.time(), ok=ok)
        elif s.startswith('-- ') and 'STOPPED (error)' in s and not self.failed:
            self.failed = ' > '.join(self.stack[:depth] + [re.sub(r'\s{2}\[.*$', '', s[3:]).strip()])
        elif s.startswith('Traceback (most recent call last)'):
            self.traceback = True
        elif not line[:1].isspace() and (s.endswith('...') or s.startswith(('PUTTING THE PACKAGE TOGETHER', '== '))) and not s.startswith('Press Enter'):
            self.headline = s.rstrip('.').strip()

    def where(self):
        """the step the export is in now (outer > inner), or the last one it named"""
        if self.failed:
            return self.failed
        if self.stack:
            return ' > '.join(self.stack)
        return self.headline or 'before the first step'


class LineSink:
    """a console stream that paints whole lines by kind; the files beside it in a Tee get the plain text. A partial line (a prompt) is shown
    on flush_partial()."""

    def __init__(self, stream, colour=None):
        self.stream = stream
        self.colour = colour_ok(stream) if colour is None else colour
        self.buf = ''
        self.mid = None          # the kind of a line already partly shown (a prompt, print(end=''))
        self.block = None          # (kind, indent) of a "...:" line whose indented lines below take its kind

    def isatty(self):
        try:
            return self.stream.isatty()
        except (AttributeError, ValueError, OSError):
            return False

    @property
    def encoding(self):
        return getattr(self.stream, 'encoding', 'utf-8')

    def kind_of(self, line):
        k = classify(line)
        indent = len(line) - len(line.lstrip(' '))
        if self.block is not None:
            if line.strip() and indent > self.block[1] and k is None:
                return self.block[0]
            if line.strip() and not (self.block[0] == 'error' and k == 'error'):          # a traceback goes on through its File lines
                self.block = None
        if k in ('error', 'error_big', 'leftout', 'warn', 'warn_big') and line.rstrip().endswith(':'):
            self.block = (k if k != 'error_big' else 'error', indent)
        elif k == 'error' and line.strip().startswith('Traceback'):
            self.block = ('error', indent)
        elif k is None and line.strip().startswith('NOT EXPORTABLE'):
            self.block = ('leftout', indent)
        return k

    def _emit(self, text, end):
        if self.mid is not None:
            kind = self.mid
        else:
            kind = self.kind_of(text)
        try:
            self.stream.write((paint(text, kind) if self.colour and text else text) + end)
            self.stream.flush()
        except (OSError, ValueError, UnicodeEncodeError):
            try:
                self.stream.write(text.encode('ascii', 'replace').decode('ascii') + end)
            except (OSError, ValueError):
                pass
        self.mid = kind if not end else None

    def write(self, text):
        self.buf += text
        while '\n' in self.buf:
            line, self.buf = self.buf.split('\n', 1)
            self._emit(line, '\n')
        return len(text)

    def flush_partial(self):
        if self.buf:
            self._emit(self.buf, '')
            self.buf = ''
        self.flush()

    def flush(self):
        try:
            self.stream.flush()
        except (OSError, ValueError, AttributeError):
            pass


# ---------------------------------------------------------------------------------------------------------------- support text
def plugin_version(folder):
    try:
        j = json.loads((Path(folder) / 'plugin.json').read_text(encoding='utf-8-sig'))
        return '%s %s' % (j.get('id') or Path(folder).name, j.get('version') or '(no version)')
    except (OSError, ValueError):
        return '%s (plugin.json not readable)' % Path(folder).name


def windows_version():
    if os.name != 'nt':
        return platform.platform()
    try:
        v = sys.getwindowsversion()
        name = 'Windows 11' if v.major == 10 and v.build >= 22000 else 'Windows %s' % platform.release()
        extra = ''
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows NT\CurrentVersion') as k:
                def q(n):
                    try:
                        return winreg.QueryValueEx(k, n)[0]
                    except OSError:
                        return ''
                ed, dv, ubr = q('EditionID'), q('DisplayVersion'), q('UBR')
                extra = ' %s %s' % (ed, dv)
                build = '%d.%s' % (v.build, ubr) if ubr != '' else str(v.build)
        except OSError:
            build = str(v.build)
        return '%s%s (build %s, %s)' % (name, extra.rstrip(), build, platform.machine() or '?')
    except Exception:          # noqa: BLE001
        return platform.platform()


def free_space(path):
    """'97.9 GB free on C:\\' for the drive of path (or the nearest folder of it that exists)"""
    if not path:
        return 'not known'
    p = Path(str(path))
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        u = shutil.disk_usage(str(p))
        return '%.1f GB free of %.0f GB on %s' % (u.free / 1e9, u.total / 1e9, p.anchor or p)
    except OSError as e:
        return 'not known (%s)' % e


def env_settings(prefixes=('CWBO3_', 'CW_', 'GREYHOUND_')):
    return [(k, os.environ[k]) for k in sorted(os.environ) if k.startswith(prefixes)]


def support_header(title, rows, width=78):
    """the block written once at the top of a log: title, then 'name: value' rows (value None = left out)"""
    lines = ['=' * width, 'SUPPORT  %s' % title, '  (if something goes wrong, send this whole file to the author: it says what was chosen and on what PC)']
    w = max([len(k) for k, v in rows if v is not None] + [10]) + 2
    for k, v in rows:
        if v is None:
            continue
        v = str(v).split('\n')
        lines.append('  %s%s' % ((k + ':').ljust(w), v[0]))
        lines += ['  %s%s' % (' ' * w, x) for x in v[1:]]
    lines.append('=' * width)
    return lines


def base_rows(plugin_dirs=()):
    """date and clock, plug-in versions, Python, Windows, the command line"""
    rows = [('started', '%s, %s' % (date_long(), clock12()))]
    for d in plugin_dirs:
        rows.append(('plug-in', '%s   (%s)' % (plugin_version(d), d)))
    rows += [('Python', '%s (%s bit) %s' % (platform.python_version(), 64 if sys.maxsize > 2 ** 32 else 32, sys.executable)),
             ('Windows', windows_version()),
             ('command', ' '.join(sys.argv))]
    return rows


def crash_lines(exc, where, log_files, width=78, resume_hint=True, what='THE EXPORT'):
    """the red banner after an uncaught error: what, where, and which file to send"""
    logs = [str(x) for x in log_files if x]
    what = '%s: %s' % (type(exc).__name__, exc) if exc is not None else 'see the lines above'
    lines = ['', '*** ' + '!' * (width - 4),
             '*** %s STOPPED WITH AN ERROR at %s. Nothing after this point was made.' % (what, clock12()),
             '*** error:  %s' % what[:600],
             '*** step:   %s' % (where or 'not known')]
    if logs:
        lines.append('*** SEND THIS FILE TO THE AUTHOR:  %s' % logs[0])
        lines += ['***    (the same text is also in:   %s)' % x for x in logs[1:]]
    else:
        lines.append('*** SEND THE TEXT OF THIS WINDOW TO THE AUTHOR (select all, copy).')
    if resume_hint:
        lines.append('*** What was finished before the error is kept: "Resume an export" on the card continues it after a fix.')
    lines += ['*** ' + '!' * (width - 4), '']
    return lines
