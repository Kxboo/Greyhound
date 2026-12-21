"""2026-12-05: cwbo3.templates, the rules behind the export card's "Map template" row and the export's map.json "template", on a FAKE Black Ops III
folder (no real one needed): listing by kind (defaults first), what a template brings (entities, extra files, lighting states read from its own
zm_usermap.gsc or the shared one), and choose(): the default, a chosen one of the same kind, one of the other kind or a missing one -> the default, said."""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import templates as T

tmp = Path(tempfile.mkdtemp(prefix='map_templates_'))
try:
    bo3 = tmp / 'bo3game'
    R = bo3 / 'rex' / 'templates'

    def tpl(name, kind, ents, gsc=None, extra=0):
        d = R / name
        (d / 'map_source' / kind).mkdir(parents=True)
        (d / 'map_source' / kind / 'template.map').write_text(''.join('// entity %d\n{\n}\n' % i for i in range(ents)))
        (d / 'usermaps' / 'template').mkdir(parents=True)
        if gsc is not None:
            (d / 'usermaps' / 'template' / 'scripts' / 'zm').mkdir(parents=True)
            (d / 'usermaps' / 'template' / 'scripts' / 'zm' / 'zm_usermap.gsc').write_text(gsc)
        for i in range(extra):
            (d / 'share' / 'raw' / 'sound').mkdir(parents=True, exist_ok=True)
            (d / 'share' / 'raw' / 'sound' / ('template_%d.csv' % i)).write_text('x')

    tpl('ZM Mod Level', 'zm', 33)
    tpl('MP Mod Level', 'mp', 11)
    tpl('ZM Basic Level', 'zm', 38, 'main(){ level util::set_lighting_state( 1 ); }\npower(){ level util::set_lighting_state( 2 ); level util::set_lighting_state(Int(x)); }', extra=3)
    tpl('ZM Advanced Level', 'zm', 754, 'level util::set_lighting_state( 0 );')
    (bo3 / 'share' / 'raw' / 'scripts' / 'zm').mkdir(parents=True)
    (bo3 / 'share' / 'raw' / 'scripts' / 'zm' / 'zm_usermap.gsc').write_text('level util::set_lighting_state( 1 );')
    L = T.listing(bo3)
    names = [(t['kind'], t['name']) for t in L['templates']]
    by = {t['name']: t for t in L['templates']}
    checks = [
        ('listing: by kind, the default first', names == [('mp', 'MP Mod Level'), ('zm', 'ZM Mod Level'), ('zm', 'ZM Advanced Level'), ('zm', 'ZM Basic Level')]),
        ('Mod Level: lighting from the shared script, State 2', by['ZM Mod Level']['lighting'] == dict(start_state=2, later_states=[], read_from="Black Ops III's shared zm_usermap.gsc")),
        ('Basic: starts State 2, switches to State 3, extra files 3', by['ZM Basic Level']['lighting']['start_state'] == 2 and by['ZM Basic Level']['lighting']['later_states'] == [3] and by['ZM Basic Level']['extra_files'] == 3),
        ('Advanced: a whole example level is said', 'whole example level' in T.describe(by['ZM Advanced Level'])),
        ('pack templates say the installer needs them too', 'whoever installs the package needs it too' in T.describe(by['ZM Basic Level']) and "the game's own" in T.describe(by['ZM Mod Level'])),
        ('choose: nothing asked -> the default', T.choose('zm', '', bo3)[0] == 'ZM Mod Level'),
        ('choose: Basic for zm_ -> Basic', T.choose('zm', 'ZM Basic Level', bo3)[0] == 'ZM Basic Level'),
        ('choose: Basic for mp_ -> MP Mod Level, said', T.choose('mp', 'ZM Basic Level', bo3)[0] == 'MP Mod Level' and T.choose('mp', 'ZM Basic Level', bo3)[1].startswith('!!')),
        ('choose: a missing one -> the default, said', T.choose('zm', 'Nope Level', bo3)[0] == 'ZM Mod Level' and 'is not in' in T.choose('zm', 'Nope Level', bo3)[1]),
        ('a given folder without templates: nothing listed, why said (no fallback to another folder)', T.listing(tmp / 'nothing')['templates'] == [] and T.listing(tmp / 'nothing').get('why')),
    ]
    for n, ok in checks:
        print('%s %s' % ('ok  ' if ok else 'FAIL', n))
    if not all(ok for _, ok in checks):
        print(L)
        sys.exit(1)
    print('all ok')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
