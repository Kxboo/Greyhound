"""(2026-12-09) The export card's Advanced options: entity types, terrain lift and extra switches ride in the Extras list (cwbo3experimental) as
name=value entries; the export applies them (mapexport.run) and the entity translator leaves out the unticked kinds, saying so (choose_groups).
No game, no files: the parsing is checked on the source, the filter on made-up entities."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(Path(__file__).resolve().parent))          # the tests folder (python -I leaves it out)
from _card_text import card_text  # noqa: E402  (2026-12-21) the Map Kit's own export card
from cwbo3.siblings import plugin_dir  # noqa: E402
from cwbo3 import entity_translate as ET  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, detail)


src = (ROOT / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check('mapexport: name=value entries become switches, said in the log', "'ENTS': 'CWBO3_ENTITY_TYPES'" in src and "'LIFT': 'CWBO3_TERRAIN_LIFT'" in src
      and "say('advanced option: %s=%s'" in src and 'advanced option IGNORED' in src)
check('mapexport: only CWBO3_ / CW_ names with plain values', r"(CWBO3|CW)_[A-Z0-9_]{1,60}" in src)
check('mapexport: clutter only with its chip', "want_clutter = 'clutter' in" in src and "os.environ['CWBO3_CLUTTER'] = '1' if want_clutter else '0'" in src)

check('entity groups from layers', ET.entity_group('triggers/out of bounds') == 'triggers' and ET.entity_group('vehicle paths') == 'vehicles'
      and ET.entity_group('origins') == 'misc' and ET.entity_group('zombies/doors') == 'zombies' and ET.entity_group('something new') == 'misc')


def fake():
    ents = [dict(layer='triggers', keys={'targetname': 't1', 'target': 's1'}), dict(layer='structs', keys={'targetname': 's1'}),
            dict(layer='volumes', keys={}), dict(layer='audio/emitters', keys={'target': 's1'})]
    return dict(ents=ents, counts=dict(entities=len(ents)))


lines = []
res = fake()
check('empty choice = everything, nothing said', ET.choose_groups(res, '', lines.append) is None and len(res['ents']) == 4 and not lines)
check('all groups ticked = everything', ET.choose_groups(fake(), ','.join(ET.ENTITY_GROUPS), lines.append) is None)
res = fake()
lines = []
got = ET.choose_groups(res, 'triggers,audio,volumes', lines.append)
check('unticked kinds left out and counted', got and got['groups'] == {'structs': 1} and len(res['ents']) == 3 and res['counts']['entities'] == 3, got)
check('links to a left-out entity are counted and said', got and got['links_to_left_out'] == 2 and any('LEFT OUT BY YOUR CHOICE' in x and 'links' in x for x in lines), lines)
lines = []
ET.choose_groups(fake(), 'triggers,bogus', lines.append)
check('an unknown kind is said', any('not known' in x and 'bogus' in x for x in lines), lines)

t = card_text()
if t:
    # (2026-12-19, layout B) Advanced is a tab of its own; the card opens on the Export tab
    check('card: Advanced is a tab, hidden until picked; the card opens on Export', 'data-tab="adv"' in t and '<div class="exp-pane exp-adv" data-pane="adv" role="tabpanel" hidden>' in t
          and '<button class="exp-tab on" role="tab" data-tab="export">' in t)
    check('card: every entity group has a chip', all('["%s", ' % g in t for g in ET.ENTITY_GROUPS))
    check('card: saved with the Extras in one setting', 'cwbo3experimental: expString()' in t and t.count('cwbo3experimental: extras.join(",")') == 0)
    check('card: a bad switch stops the export button with a message', 'if (!(await saveAdv())) return;' in t and 'Not a switch:' in t)
# (2026-12-09, the user: "why is terrain not an option") the card's Parts row -> --parts through the Map Kit's export window
bm = Path(plugin_dir('cold-war-mapkit') or '.') / 'mapkit_core' / 'bo3map.py'          # the Map Kit by its id (2026-12-21)
if bm.is_file():
    s = bm.read_text(encoding='utf8')
    ns = {}
    exec('import re\n' + s[s.index('PARTS = ('):s.index('def default_name')], ns)
    check('Parts row: the chosen parts go to --parts', ns['chosen_parts']('lights,parts=models+world+splines') == ['models', 'world', 'splines'])
    check('Parts row: all four = no --parts', ns['chosen_parts']('parts=models+world+splines+terrain') is None and ns['chosen_parts']('fx') is None)
    check('Parts row: parts= is not taken for a switch', ns['advanced_switches']('parts=models,cwbo3_extras=off') == [('CWBO3_EXTRAS', 'off')])
    check('Parts row: passed and said by the export window', "cmd += ['--parts', ','.join(sel)]" in s and 'Parts: only' in s)
if t:
    check('card: the Parts row (all on) with a Terrain chip', 'exp-parts-row' in t and '["terrain", "Terrain",' in t and 'Keep at least one part' in t)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
