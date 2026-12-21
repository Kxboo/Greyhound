r"""What each exported map taught, kept small and kept for good: the installed files of a map can be deleted, this stays.

    knowledge\maps\<map>.json.xz     one file per map (wz_zoo: 1,987 models, 4,672 materials -> under 1 MB)
    knowledge\index.json             made from them: every map's summary and one row per Cold War techset across all maps
    knowledge\reviews.json           written by hand: what was seen in Radiant, the cause, the rule that came of it

    python tools\knowledge.py add <map> --corpus FILE [--live FILE] [--report gallery_report.json] [--source TEXT]
    python tools\knowledge.py index                     rebuild knowledge\index.json
    python tools\knowledge.py find <text> [...]         a model, a material or a techset hash: every map that has it and what became of it
    python tools\corpus.py check                        plans every material of every map again and tells what a rule change alters

A map file holds
    summary      counts, statuses, the BO3 types used, what could not be reproduced
    models       name -> [Cold War hash, zone, LOD levels, triangles, materials]
    materials    name -> {material: the inputs as they were read (techset, textures by meaning, constants), expect: the result with today's rules}
    live         the same for a live Greyhound capture of the map, when there is one
The inputs are facts of the game and never change; the expected results are the regression baseline. So a rule learned on a later map is
checked against every earlier map without exporting anything again. --corpus is the corpus_<set>.json.gz the map export's check step writes
(or one made with corpus.py make from a Greyhound export); --live a second one from a live capture.
"""
import collections
import gzip
import json
import lzma
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KNOW = ROOT / 'knowledge'
sys.path.insert(0, str(ROOT))


def read(p):
    raw = open(p, 'rb').read()
    return json.loads(lzma.decompress(raw) if str(p).endswith('.xz') else gzip.decompress(raw) if raw[:2] == b'\x1f\x8b' else raw)


def write(p, d):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'wb') as f:
        f.write(lzma.compress(json.dumps(d, separators=(',', ':'), sort_keys=True).encode('utf8'), preset=6))


def first(expect):
    """the result that counts for a row: the offline one, else the one a Greyhound export gets with the database"""
    return expect.get('zone') or expect.get('database') or expect.get('text') or {}


def add(name, corpus, live=None, report=None, source=''):
    rows = read(corpus)['materials']
    out = dict(schema='cw-bo3-knowledge-v1', map=name, made=time.strftime('%Y-%m-%d'), source=source or 'offline map export',
               plugin=json.loads((ROOT / 'plugin.json').read_text(encoding='utf8')).get('version'), materials=rows)
    if live:
        out['live'] = read(live)['materials']
    status = collections.Counter(first(r['expect']).get('status') for r in rows.values())
    types = collections.Counter(first(r['expect']).get('type') for r in rows.values())
    summary = dict(materials=len(rows), status=dict(status), bo3_types=dict(types.most_common()), live_materials=len(out.get('live') or {}))
    models = {}
    if report:
        r = json.loads(Path(report).read_text(encoding='utf8'))
        for m in r.get('models') or []:
            if m.get('bin') or m.get('lods'):
                models[m['model']] = [m.get('cw_hash'), m.get('zone'), m.get('lods'), m.get('triangles'), sorted(set(m.get('materials') or []))]
        summary.update(models=len(models), lod_files=sum(v[2] or 0 for v in models.values()), images=r.get('images_written'),
                       images_failed=[str(x)[:160] for x in r.get('images_failed') or []], not_usable=r.get('not_usable') or {},
                       models_with_a_missing_texture=sorted(r.get('models_with_missing_textures') or {}),
                       images_taken_from_other_sets_of_the_install=len(r.get('images_shared_with_the_install') or []))
    out['summary'], out['models'] = summary, models
    p = KNOW / 'maps' / (name + '.json.xz')
    write(p, out)
    print('%s: %d materials, %d live, %d models -> %.0f KB' % (p.name, len(rows), len(out.get('live') or {}), len(models), p.stat().st_size / 1024))
    index()


def index():
    maps, tech = {}, {}
    for p in sorted((KNOW / 'maps').glob('*.json.xz')):
        d = read(p)
        maps[d['map']] = dict(made=d.get('made'), source=d.get('source'), plugin=d.get('plugin'), **d.get('summary', {}))
        for section in ('materials', 'live'):
            for n, row in (d.get(section) or {}).items():
                m, e = row['material'], first(row['expect'])
                t = tech.setdefault(m.get('techset') or '?', dict(materials=0, maps=[], bo3_types={}, status={}, cls={}))
                if section == 'live' and n in (d.get('materials') or {}):
                    continue                    # the same material, already counted from the offline rows
                t['materials'] += 1
                if d['map'] not in t['maps']:
                    t['maps'].append(d['map'])
                for key, v in (('bo3_types', e.get('type')), ('status', e.get('status')), ('cls', m.get('surface_class'))):
                    if v:
                        t[key][v] = t[key].get(v, 0) + 1
    reviews = json.loads((KNOW / 'reviews.json').read_text(encoding='utf8')) if (KNOW / 'reviews.json').is_file() else {}
    out = dict(schema='cw-bo3-knowledge-index-v1', made=time.strftime('%Y-%m-%d'), maps=maps, reviewed_in_radiant={k: v.get('date') for k, v in (reviews.get('maps') or {}).items()},
               techsets_seen=len(tech), techsets={k: tech[k] for k in sorted(tech)})
    (KNOW / 'index.json').write_text(json.dumps(out, indent=1, sort_keys=True), encoding='utf8')
    print('index.json: %d maps, %d techsets, %d materials' % (len(maps), len(tech), sum(t['materials'] for t in tech.values())))


def find(words):
    hit = 0
    for p in sorted((KNOW / 'maps').glob('*.json.xz')):
        d = read(p)
        for w in [x.lower() for x in words]:
            for n, v in (d.get('models') or {}).items():
                if w in n.lower() or w == str(v[0]).lower():
                    hit += 1
                    print('%s  model     %s: %s LOD levels, %s triangles, %d materials: %s' % (d['map'], n, v[2], v[3], len(v[4]), ', '.join(v[4][:6]) + (' ...' if len(v[4]) > 6 else '')))
            for section in ('materials', 'live'):
                for n, row in (d.get(section) or {}).items():
                    m, e = row['material'], first(row['expect'])
                    if w in n.lower() or w == str(m.get('techset')).lower():
                        hit += 1
                        print('%s  %-9s %s: techset %s -> %s (%s)%s' % (d['map'], 'material' if section == 'materials' else 'live', n, m.get('techset'), e.get('type'), e.get('status'),
                              '  tint baked: ' + ', '.join(str(b[0]) for b in e['bake']) if e.get('bake') else ''))
    print('%d found' % hit)


if __name__ == '__main__':
    a = sys.argv[1:]
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    if a[:1] == ['add'] and len(a) > 1 and opt('--corpus'):
        add(a[1], opt('--corpus'), opt('--live'), opt('--report'), opt('--source') or '')
    elif a[:1] == ['index']:
        index()
    elif a[:1] == ['find'] and len(a) > 1:
        find(a[1:])
    else:
        sys.exit(__doc__)
