"""The selector's reading process: one per map. It reads the map, then waits for export commands.
Commands arrive as JSON lines on stdin; events leave as JSON lines on stdout, each after the marker below (the reader
itself may print to the same stream)."""
import json
import queue
import sys
import threading
from pathlib import Path

MARK = '@@bo4 '


def emit(**event):
    sys.stdout.write(MARK + json.dumps(event) + '\n')
    sys.stdout.flush()


def main(install, game_map):
    from .export import Exporter, install_to_bo3, model_rows
    from .reader import Reader, ReaderError
    from .rules import Rules, load_names
    from . import settings
    commands, cancel = queue.Queue(), threading.Event()

    def listen():
        for line in sys.stdin:
            try:
                c = json.loads(line)
            except ValueError:
                continue
            if c.get('cmd') == 'cancel':
                cancel.set()
            else:
                commands.put(c)
        commands.put({'cmd': 'quit'})
    threading.Thread(target=listen, daemon=True).start()
    try:
        reader = Reader(install)
        info = reader.load(game_map)
        names = load_names()
        emit(event='loaded', read=info, models=model_rows(reader, names))
    except ReaderError as error:
        emit(event='failed', message=str(error))
        return 2
    rules = Rules()
    while True:
        c = commands.get()
        if c.get('cmd') == 'quit':
            return 0
        if c.get('cmd') != 'export':
            continue
        cancel.clear()
        try:
            set_name = c.get('set') or ((c.get('prefix') or '') + game_map if c.get('prefix') else 'bo4_' + game_map)
            out = Path(c['out']) / set_name
            last = [None]

            def progress(stage, done, total, text=''):
                step = (stage, done * 200 // max(1, total))
                if step != last[0]:
                    last[0] = step
                    emit(event='progress', stage=stage, done=done, total=total)
            bo3 = c.get('bo3') if settings.is_bo3(c.get('bo3')) else None
            summary = Exporter(reader, rules, names, out, set_name, c.get('prefix') or '', bo3, progress, cancel.is_set).export(c['keys'], gallery=bool(c.get('gallery')))
            if c.get('install') and bo3 and not summary['cancelled']:
                emit(event='progress', stage='install', done=0, total=1)
                summary['install'] = install_to_bo3(out, bo3, set_name)
            emit(event='exported', summary=summary)
        except Exception as error:   # the reader stays loaded: report and wait for the next command
            emit(event='export_failed', message=f'{type(error).__name__}: {error}')
