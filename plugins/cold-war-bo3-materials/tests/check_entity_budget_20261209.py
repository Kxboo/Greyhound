r"""(2026-12-09) Black Ops 3's game entity table: ONE count over everything the map places, and the named script models in a prefab of their own.

The user: "how is the map ent limit handled, remember we ran into that" (zm_nuke_b / mp_miami: "G_Spawn: no free entities"), then "add it" and
"a separate prefab for those too many ent ones so they are easy to delete". Small made-up map files only: runs on any PC.
    python tests/check_entity_budget_20261209.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cwbo3 import entity_budget as EB  # noqa: E402

ok = bad = 0


def check(what, cond):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what)
    ok, bad = ok + bool(cond), bad + (not cond)


def ent(n, **kv):          # as Radiant writes them: guid and layer without quotes around the key
    return ['// entity %d' % n, '{'] + [('%s "%s"' if k in ('guid', 'layer') else '"%s" "%s"') % (k, v) for k, v in kv.items()] + ['}']


def mapfile(path, ents, layers=()):
    lines = ['iwmap 4', '"000_Global" flags  active'] + ['"%s" flags  expanded' % x for x in layers] + ['// entity 0', '{', '"classname" "worldspawn"', '}']
    for i, e in enumerate(ents, 1):
        lines += ent(i, **e)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(('\n'.join(lines) + '\n').encode('utf8'))


check('a client-only trigger takes no game entity', not EB.is_game_entity('trigger_multiple', {'spawnflags': '128'}))
check('a server trigger does', EB.is_game_entity('trigger_multiple', {'spawnflags': '2176'}) and EB.is_game_entity('trigger_hurt', {}))
check('static models, structs, lights do not', not any(EB.is_game_entity(c, {}) for c in ('misc_model', 'script_struct', 'light', 'misc_prefab')))
check('script models, origins, spawners, zbarriers do', all(EB.is_game_entity(c, {}) for c in ('script_model', 'script_origin', 'actor_spawner_zm_x', 'zbarrier_x')))

tmp = Path(tempfile.mkdtemp(prefix='cwbo3_entbudget_'))
try:
    name = 'zm_test'
    pkg = tmp / (name + '_bo3_package')
    ms = pkg / 'bo3' / 'map_source'
    top = ms / '_prefabs' / 'cold_war' / name / (name + '_cold_war.map')
    named = [dict(guid='{A%07d-0000-0000-0000-000000000000}' % i, layer='000_Global/%s models doors' % name, classname='script_model', model='m',
                  origin='0 0 0', targetname='doors', cw_kind='named for scripts') for i in range(3)]
    mapfile(top, [dict(classname='misc_model', model='rock', static='1')] * 5 + named + [
        dict(classname='misc_prefab', model='_prefabs/cold_war/%s/entities/%s_cw_entities.map' % (name, name)),
        dict(classname='misc_prefab', model='_prefabs/cold_war/%s/nowhere.map' % name)], layers=['000_Global/%s models doors' % name])
    mapfile(ms / '_prefabs' / 'cold_war' / name / 'entities' / ('%s_cw_entities.map' % name),
            [dict(classname='trigger_hurt'), dict(classname='trigger_multiple', spawnflags='128'), dict(classname='script_origin'), dict(classname='script_struct')])
    b = EB.budget(pkg, name, 'zm')
    check('count: 3 script models + trigger_hurt + script_origin = 5 (client trigger and struct not)', b['total'] == 5)
    check('a prefab that is not there is said', any('nowhere.map' in m for m in b['missing']))
    raw_before = top.read_bytes()
    n = EB.split_script_models(top, name, say=lambda s: None)
    sm = top.parent / 'entities' / ('%s_cw_script_models.map' % name)
    check('split: the 3 named script models moved to entities/<map>_cw_script_models.map', n == 3 and sm.is_file()
          and sum(1 for c, k in EB.read_entities(sm) if c == 'script_model') == 3)
    after = EB.read_entities(top)
    check('split: the models prefab keeps its 5 static models and places the new prefab once', sum(1 for c, k in after if c == 'misc_model') == 5
          and sum(1 for c, k in after if c == 'script_model') == 0
          and sum(1 for c, k in after if c == 'misc_prefab' and k.get('model', '').endswith('_cw_script_models.map')) == 1)
    check('split: the moved layer is declared in its own file, not in the models prefab',
          '"000_Global/zm_test models doors" flags' in sm.read_text(encoding='utf8') and '"000_Global/zm_test models doors" flags' not in top.read_text(encoding='utf8'))
    check('split: LF files stay LF', b'\r\n' not in top.read_bytes() and b'\r\n' not in raw_before)
    check('split: a second run moves nothing', EB.split_script_models(top, name, say=lambda s: None) == 0)
    check('count after the split: still 5, the script models on their own line', EB.budget(pkg, name, 'zm')['total'] == 5
          and any(r[0].endswith('_cw_script_models.map') and r[2] == 3 for r in EB.budget(pkg, name, 'zm')['rows']))
    # a later patch puts one already moved (same guid) and one new into the models prefab again: merged, no duplicate
    t = top.read_text(encoding='utf8').rstrip('\n').split('\n')
    t += ent(900, **named[0]) + ent(901, **dict(named[0], guid='{B0000000-0000-0000-0000-000000000000}'))
    top.write_bytes(('\n'.join(t) + '\n').encode('utf8'))
    EB.split_script_models(top, name, say=lambda s: None)
    import re
    guids = re.findall(r'^guid "\{([^}]+)\}"', sm.read_text(encoding='utf8'), re.M)
    check('merge: the new one added, the one already there not twice (4 in all)', len(guids) == 4 and len(set(guids)) == 4)
    check('merge: still one prefab placing them', sum(1 for c, k in EB.read_entities(top) if c == 'misc_prefab' and k.get('model', '').endswith('_cw_script_models.map')) == 1)
    big = dict(total=900, rows=[('x.map', Path('x.map'), 900, {'script_model': 900})], template=True, missing=[])
    lines = EB.report_lines(big, name)
    check('over the limit: loud, names the prefab, says how to fit', lines[0].startswith('!! GAME ENTITIES: 900') and 'TOO MANY' in lines[0]
          and any('x.map' in x for x in lines) and any('To fit' in x for x in lines))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

src = (ROOT / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check('the export splits the script models and counts every game entity', 'entity_budget.split_script_models(' in src and 'game_entities.txt' in src)
check('the package sorting files the script models prefab under entities/', "('_cw_script_models.map', 'entities')" in (ROOT / 'cwbo3' / 'layout.py').read_text(encoding='utf8'))
check('a later patch of attached parts merges into the script models prefab', 'entity_budget.split_script_models(master, name, say)' in (ROOT / 'cwbo3' / 'patch.py').read_text(encoding='utf8'))
# (2026-12-10, mp_tundra) BO3 deletes the spawn points of the modes not played (t7 _spawning.gsc remove_unused_spawn_entities): 720 spawn
# points of 8 modes count all at load, only one mode's + team deathmatch's while a match runs
from cwbo3 import entity_budget as _E
_b = dict(total=937, rows=[('x', None, 937, {'mp_tdm_spawn': 234, 'mp_tdm_spawn_allies_start': 32, 'mp_tdm_spawn_axis_start': 32, 'mp_dm_spawn': 64,
          'mp_dom_spawn': 57, 'mp_dom_spawn_flag_a': 42, 'mp_ctf_spawn_axis': 54, 'script_origin': 73})])
_by = {}
for c, n_ in _b['rows'][0][3].items():
    if _E.mode_of_spawn(c):
        _by[_E.mode_of_spawn(c)] = _by.get(_E.mode_of_spawn(c), 0) + n_
check('spawn classes are grouped by mode', _by == {'tdm': 298, 'dm': 64, 'dom': 99, 'ctf': 54})
_b.update(running=737, spawns_by_mode=_by)          # Tundra's real numbers: 939 at load, 737 running
check('a map that fits at load and while running is not too many', not _E.too_many(_b))
check('more than 1,024 at load is too many even if a match would fit', _E.too_many(dict(total=1100, running=500)))
check('a zombies map (no mode spawns) keeps the old rule', _E.too_many(dict(total=800, running=800)) and not _E.too_many(dict(total=700, running=700)))
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
