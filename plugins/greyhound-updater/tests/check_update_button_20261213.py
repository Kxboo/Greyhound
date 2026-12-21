"""(2026-12-13) Greyhound's update button (plugins/greyhound-updater: updater.py + tools/update_swap.ps1; moved out of the Map Kit 2026-12-21), end to end on a FAKE Greyhound in a temp folder:
check finds the newer release; update downloads (a local feed), verifies the SHA-256, swaps the folder (same path), moves the user's own files
over (settings, plugin_data, exports, an Oodle DLL), REMOVES the old build (2026-12-14; a user file the new build also ships goes to
kept_from_old_version first), writes the result; roll back finds no old version and changes nothing; (before 12-14: roll back brought the old
build back with the user's files; a wrong SHA-256 changes nothing; a Greyhound without RELEASE-MANIFEST.json is never swapped; the card has the
button and no longer the saved-export check."""
import hashlib, json, os, sys, tempfile, zipfile
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]          # this plug-in's own folder (plugins/greyhound-updater), never found by a sibling's name
KIT = HERE
sys.path.insert(0, str(KIT))
import updater as U
bad = 0
def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1

def manifest(folder, label, made):
    files = {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob('*') if p.is_file()}
    (folder / 'RELEASE-MANIFEST.json').write_text(json.dumps(dict(package=label, made=made, files=files)), encoding='utf-8')

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    inst = td / 'Greyhound'          # the user's Greyhound (release files + their own)
    (inst / 'plugins' / 'cold-war-mapkit' / 'tools').mkdir(parents=True)
    (inst / 'Greyhound.exe').write_text('OLD BUILD', encoding='utf8')
    (inst / 'plugins' / 'cold-war-mapkit' / 'mapkit.py').write_text('old', encoding='utf8')
    manifest(inst, 'Greyhound-cw-bo3-20261201', '2026-12-01T10:00:00')
    (inst / 'greyhound.json').write_text('{"theme":"dark"}', encoding='utf8')                       # user's own
    (inst / 'plugins' / 'cold-war-mapkit' / 'settings.json').write_text('{"dest":"D:/x"}', encoding='utf8')
    (inst / 'plugins' / 'cold-war-mapkit' / 'plugin_data').mkdir()
    (inst / 'plugins' / 'cold-war-mapkit' / 'plugin_data' / 'export-status.json').write_text('{"exports":[1]}', encoding='utf8')
    (inst / 'plugins' / 'cold-war-mapkit' / 'exports' / 'map_1').mkdir(parents=True)
    (inst / 'plugins' / 'cold-war-mapkit' / 'exports' / 'map_1' / 'big.bin').write_bytes(b'x' * 1000)
    (inst / 'oo2core_8_win64.dll').write_bytes(b'oodle')
    # the new release zip
    newd = td / 'build' / 'Greyhound'
    (newd / 'plugins' / 'cold-war-mapkit').mkdir(parents=True)
    (newd / 'Greyhound.exe').write_text('NEW BUILD', encoding='utf8')
    (newd / 'plugins' / 'cold-war-mapkit' / 'mapkit.py').write_text('new', encoding='utf8')
    (newd / 'plugins' / 'cold-war-mapkit' / 'new_feature.py').write_text('new', encoding='utf8')
    (newd / 'oo2core_8_win64.dll').write_bytes(b'oodle shipped')          # a path the user had too: their copy must survive the removal
    manifest(newd, 'Greyhound-cw-bo3-20261213-test', '2026-12-13T19:00:00')
    z = td / 'Greyhound-cw-bo3-20261213-test.zip'
    with zipfile.ZipFile(z, 'w') as zf:
        for p in newd.rglob('*'):
            zf.write(p, 'Greyhound/' + p.relative_to(newd).as_posix())
    sha = hashlib.sha256(z.read_bytes()).hexdigest()
    (td / (z.name + '.sha256')).write_text(sha + '  ' + z.name + '\n', encoding='utf8')
    feed = td / 'feed.json'
    def write_feed(sha_file):
        feed.write_text(json.dumps(dict(tag_name='cw-bo3-20261213-test', published_at='2026-12-13T20:00:00Z', body='notes line 1\nline 2',
                                        assets=[dict(name=z.name, size=z.stat().st_size, browser_download_url=str(z)),
                                                dict(name=z.name + '.sha256', size=80, browser_download_url=str(sha_file))])), encoding='utf8')
    write_feed(td / (z.name + '.sha256'))
    os.environ['CWBO3_UPDATE_ROOT'] = str(inst)
    os.environ['CWBO3_UPDATE_FEED'] = str(feed)
    c = U.check()
    check(c['newer'] and c['can_update'] and c['latest'] == 'Greyhound-cw-bo3-20261213-test' and c['current'] == 'Greyhound-cw-bo3-20261201', 'check: newer release found (%s)' % c['message'])
    carry = U.carry_list(U.local(), inst)
    check(set(carry) == {'greyhound.json', 'oo2core_8_win64.dll', 'plugins/cold-war-mapkit/settings.json', 'plugins/cold-war-mapkit/plugin_data',
                         'plugins/cold-war-mapkit/exports'}, 'the user\'s own files are exactly what the release did not ship: %s' % carry)
    # a wrong checksum: nothing changes
    badsha = td / 'bad.sha256'; badsha.write_text('0' * 64, encoding='utf8'); write_feed(badsha)
    log = []
    rc = U.update(say=log.append, wait=True)
    check(rc == 6 and (inst / 'Greyhound.exe').read_text(encoding='utf8') == 'OLD BUILD' and not (td / 'Greyhound.update-new').exists(), 'a wrong SHA-256: refused, nothing changed')
    write_feed(td / (z.name + '.sha256'))
    (inst / 'plugins' / 'cold-war-mapkit' / 'plugin_data' / 'export_running.json').write_text(json.dumps(dict(python_pid=os.getpid())), encoding='utf8')
    log = []
    rc = U.update(say=log.append, wait=True)
    check(rc == 3 and (inst / 'Greyhound.exe').read_text(encoding='utf8') == 'OLD BUILD', 'an export running (any plug-in\'s export_running.json): refused, nothing changed (exit %s)' % rc)
    (inst / 'plugins' / 'cold-war-mapkit' / 'plugin_data' / 'export_running.json').unlink()
    log = []
    rc = U.update(say=log.append, wait=True)
    check(rc == 0, 'update ran (exit %s)%s' % (rc, '' if rc == 0 else ': ' + ' | '.join(log)[-600:]))
    check((inst / 'Greyhound.exe').read_text(encoding='utf8') == 'NEW BUILD' and (inst / 'plugins' / 'cold-war-mapkit' / 'new_feature.py').is_file(), 'the new build is in the same folder')
    check((inst / 'greyhound.json').read_text(encoding='utf8') == '{"theme":"dark"}' and (inst / 'plugins' / 'cold-war-mapkit' / 'settings.json').is_file()
          and (inst / 'plugins' / 'cold-war-mapkit' / 'plugin_data' / 'export-status.json').is_file()
          and (inst / 'plugins' / 'cold-war-mapkit' / 'exports' / 'map_1' / 'big.bin').stat().st_size == 1000 and (inst / 'oo2core_8_win64.dll').is_file(),
          'settings, export list, exports and the Oodle DLL moved over')
    prev = td / 'Greyhound (previous version)'
    check(not prev.exists() and not (td / 'Greyhound.update-new').exists(), 'the old build is REMOVED after the update, the stage is gone')
    check((inst / 'kept_from_old_version' / 'oo2core_8_win64.dll').read_bytes() == b'oodle' and (inst / 'oo2core_8_win64.dll').read_bytes() == b'oodle shipped',
          'a file of yours the new build also ships: the new one in place, your copy in kept_from_old_version')
    res = U.last_result()
    check(res and res.get('to') == 'Greyhound-cw-bo3-20261213-test' and res.get('mode') == 'update' and res.get('removed') is True and not res.get('previous'),
          'the card can read what happened (old version removed): %s' % res)
    log = []
    rc = U.rollback(say=log.append, wait=True)
    check(rc == 2 and (inst / 'Greyhound.exe').read_text(encoding='utf8') == 'NEW BUILD', 'roll back: no old version left, nothing changed (exit %s)' % rc)
    # a developer's folder (no RELEASE-MANIFEST.json) is never swapped
    dev = td / 'dev'; dev.mkdir(); (dev / 'Greyhound.exe').write_text('DEV', encoding='utf8')
    os.environ['CWBO3_UPDATE_ROOT'] = str(dev)
    log = []
    check(U.update(say=log.append, wait=True) == 2 and (dev / 'Greyhound.exe').read_text(encoding='utf8') == 'DEV', 'a folder without RELEASE-MANIFEST.json is never replaced')
    os.environ.pop('CWBO3_UPDATE_ROOT'); os.environ.pop('CWBO3_UPDATE_FEED')
ui = None
for p in (HERE.parents[1] / 'ui', HERE.parents[1] / 'src' / 'WraithXCOD' / 'WraithXCOD' / 'ui'):
    if (p / 'index.html').is_file():
        ui = p; break
html = (ui / 'index.html').read_text(encoding='utf8') if ui else ''
js = (ui / 'app.js').read_text(encoding='utf8') if ui else ''
check('id="updateCard"' in html and 'Check for updates' in html and 'data-tool="verifyExport"' not in html, 'Diagnostics: "Check for updates" replaces "Check a saved export"')
check('command: "update-check"' in js and 'command: "update"' in js and 'command: "update-rollback"' not in js and 'id="updBack"' not in html
      and 'the old version is removed' in html, 'the card calls update-check / update; no Roll back (the old version is removed)')
pj = json.loads((KIT / 'plugin.json').read_text(encoding='utf8'))
names = {c['name']: c for c in pj['commands']}
check(pj['id'] == 'greyhound-updater' and pj['provides'] == ['greyhound.update'] and pj.get('api') == 2 and not pj.get('needs'), 'plugin.json: id, provides greyhound.update, no needs')
mk = json.loads((HERE.parent / 'cold-war-mapkit' / 'plugin.json').read_text(encoding='utf8')) if (HERE.parent / 'cold-war-mapkit' / 'plugin.json').is_file() else None
check(mk is None or ('greyhound.update' not in mk['provides'] and not any(c['name'].startswith('update') for c in mk['commands'])), 'the Map Kit no longer provides greyhound.update nor has update commands')
check('update-check' in names and not names['update-check']['detached'] and names['update']['detached'] and names['update-rollback']['detached'], 'plugin.json commands')
check(json.loads((KIT / 'update.json').read_text(encoding='utf8')).get('repo') == 'Kxboo/Greyhound', 'update.json names the release repository')
mods = [p.name for p in KIT.glob('*.py')] + [p.name for p in KIT.glob('tools/*')]
check(not any(x in (KIT / n).read_text(encoding='utf8', errors='replace') for n in ('updater.py', 'updater_main.py', 'doctor.py') for x in ('mapkit_core', 'cwbo3', 'import mapkit')), 'no import of the Map Kit or the materials plug-in')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
