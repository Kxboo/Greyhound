"""(2026-12-21, the user's window: "Could not check: the plugin gave no answer (exit 0)") Check for updates as Greyhound runs it:
Greyhound starts `updater_main.py update-check` with GREYHOUND_PLUGIN_DATA set and reads <that folder>\\update-check.json (never what is
printed; UiBridge plugins.query). The answer file must be there and be the check: here against a made-up release feed (CWBO3_UPDATE_FEED,
no network) and a made-up Greyhound folder without RELEASE-MANIFEST.json, so the answer says to download by hand.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
bad = 0


def ok(cond, what, detail=''):
    global bad
    print(('ok   ' if cond else 'FAIL ') + what + ('' if cond or detail == '' else '  %s' % (detail,)))
    bad += not cond


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    feed = td / 'feed.json'
    feed.write_text(json.dumps({'tag_name': 'cw-bo3-test', 'published_at': '2030-01-01T00:00:00Z', 'body': 'notes', 'assets': [
        {'name': 'Greyhound-cw-bo3-test.zip', 'size': 1024, 'browser_download_url': 'file:/nowhere.zip'},
        {'name': 'Greyhound-cw-bo3-test.zip.sha256', 'size': 80, 'browser_download_url': 'file:/nowhere.sha256'}]}), encoding='utf8')
    data = td / 'plugin_data' / 'greyhound-updater'
    env = dict(os.environ, GREYHOUND_PLUGIN_DATA=str(data), CWBO3_UPDATE_FEED=str(feed), PYTHONDONTWRITEBYTECODE='1')
    r = subprocess.run([sys.executable, '-I', '-B', str(HERE / 'updater_main.py'), 'update-check'], capture_output=True, text=True, env=env,
                       cwd=str(td), timeout=120)
    ok(r.returncode == 0, 'update-check ends with exit 0', r.stderr[-300:])
    f = data / 'update-check.json'
    ok(f.is_file(), 'the answer is in <plugin data>\\update-check.json, where Greyhound reads it')
    a = json.loads(f.read_text(encoding='utf8')) if f.is_file() else {}
    ok(a.get('latest') == 'Greyhound-cw-bo3-test' and a.get('ok') is True, 'the answer names the newest release', a.get('latest'))
    ok('message' in a and 'last' in a, 'the answer has the message and the last update result the card shows')
    ok(json.loads(r.stdout.strip().splitlines()[-1]) == a, 'what is printed is the same answer (for a command line)')
# the card is one line and a What's new button (the user: "why so wordy"): the page comes from update.json, only https is opened
sys.path.insert(0, str(HERE))
import updater  # noqa: E402
ok(a.get('page') == 'https://kxboo.github.io/Greyhound/' == updater.page(), "the answer names the What's new page of update.json", a.get('page'))
real, updater.config = updater.config, lambda: {'page': 'file:///C:/Windows/System32/calc.exe'}
ok(updater.page() == '', 'anything but an https address is never opened')
updater.config = real
names = {c['name']: c for c in json.loads((HERE / 'plugin.json').read_text(encoding='utf8'))['commands']}
ok('whats-new' in names and not names['whats-new']['detached'], "plugin.json has the whats-new command (a question: no window)")
ui = next((p for p in (HERE.parents[1] / 'ui', HERE.parents[1] / 'src' / 'WraithXCOD' / 'WraithXCOD' / 'ui') if (p / 'app.js').is_file()), None)
js = (ui / 'app.js').read_text(encoding='utf8') if ui else ''
ok('u.notes' not in js and 'id="updNotes"' in ((ui / 'index.html').read_text(encoding='utf8') if ui else ''), 'the card never shows the raw release notes, it has a What\'s new button')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
