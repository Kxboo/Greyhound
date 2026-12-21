r"""A regression corpus for the material translation: what the plugin decides for a fixed set of real materials, kept as a file and checked again
after every change to the rules, the planner or the database. It answers "does my change alter the translation of anything that was right?".

  python tools\corpus.py make  <source ...> --out tests\corpus_<name>.json.gz     record: inputs + the plan the plugin makes today
  python tools\corpus.py check [file ...]                                        plan every recorded material again and compare; without files:
                                                                                 every map in knowledge\maps (tools\knowledge.py) and tests\corpus_*.json.gz
  python tools\corpus.py check ... --accept                                       after reviewing the differences: make them the new expectation

A source is a Greyhound export folder (its _mat_info texts) or the material_inputs.json.gz the offline map exporter writes into its stage set.
A corpus row holds the material as it was read (name, techset, images, settings) and, for each mode, the expected result:
  text      a Greyhound material planned from Greyhound's text only (no database)
  database  a Greyhound material as an export plans it (text + rules\cw_material_db.json.gz)
  zone      a material of the offline exporter, planned from the zone record's own data
Expected per mode: BO3 material type, status, every GDT setting, per texture field the Cold War image and the recipe, the tint bake.
Anyone can make a corpus from their own capture or export of any map; the files are small (wz_zoo capture, 1,110 materials: 143 KB)."""
import copy, glob, gzip, json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from cwbo3 import convert


def outcome(m, mode):
    m = copy.deepcopy(m)
    if mode == 'database':
        m = convert.enrich(m)
    q = convert.plan(m)
    if q.get('status') not in ('exact', 'approx'):
        return dict(status=q.get('status'))
    return dict(status=q['status'], type=q['bo3_techset'], settings={k: v for k, v in sorted(q['constants'].items()) if not k.startswith('_')},
                textures={f: [s['cw_image'], s['recipe'], s.get('bo3_image_semantic') or s['image_semantic']] +
                          ([{k: v for k, v in sorted(s['params'].items()) if k != 'origin'}] if s.get('params') else [])          # what the picture is built with (alpha picture, mix levels, gloss range)
                          for f, s in sorted(q['slots'].items())},
                bake=[[b.get('recipe'), [round(float(x), 5) for x in b['tint'][:3]] if b.get('tint') else None, b.get('weight')] + ([b['mask_image']] if b.get('mask_image') else [])
                      for b in q.get('bake') or []])


def read_folder(folders):
    seen = {}
    for f in folders:
        for t in sorted(glob.glob(os.path.join(f, '**', '_mat_info', '*.txt'), recursive=True) + glob.glob(os.path.join(f, '_mat_info', '*.txt'))):
            m = convert.read_material(t)
            if m['name'] and m['name'] not in seen:
                m.pop('path', None)
                seen[m['name']] = m
    return seen


def make(sources, out):
    rows = {}
    for src in sources:
        if os.path.isfile(src):          # the offline exporter's planner inputs
            for n, m in json.loads(gzip.open(src, 'rt', encoding='utf8').read())['materials'].items():
                rows.setdefault(n, dict(material=m, expect=json.loads(json.dumps(dict(zone=outcome(m, 'zone'))))))
        else:
            for n, m in read_folder([src]).items():
                rows.setdefault(n, dict(material=m, expect=json.loads(json.dumps(dict(text=outcome(m, 'text'), database=outcome(m, 'database'))))))
    with gzip.open(out, 'wt', encoding='utf8') as f:
        json.dump(dict(schema='cwbo3-corpus-v1', made_from=['/'.join(Path(x).parts[-2:]) for x in sources], materials=rows), f, separators=(',', ':'), sort_keys=True)          # names, not the folders of one PC
    print('%d materials -> %s (%.0f KB)' % (len(rows), out, os.path.getsize(out) / 1024))


def load(p):
    """a corpus file (.json.gz) or a knowledge map file (.json.xz) -> (the whole file, its sections of rows)"""
    raw = open(p, 'rb').read()
    if str(p).endswith('.xz'):
        import lzma
        raw = lzma.decompress(raw)
    else:
        raw = gzip.decompress(raw)
    J = json.loads(raw)
    return J, [J[k] for k in ('materials', 'live') if isinstance(J.get(k), dict)]


def save(p, J):
    blob = json.dumps(J, separators=(',', ':'), sort_keys=True).encode('utf8')
    if str(p).endswith('.xz'):
        import lzma
        blob = lzma.compress(blob, preset=6)
    else:
        blob = gzip.compress(blob)
    with open(p, 'wb') as f:
        f.write(blob)


def check(files, accept=False):
    bad = 0
    for p in files:
        J, sections = load(p); n = 0; diffs = []
        for rows in sections:
            for name, row in rows.items():
                n += 1
                for mode in sorted(row['expect']):
                    got = outcome(row['material'], mode)
                    got = json.loads(json.dumps(got)); want = row['expect'][mode]
                    if got != want:
                        diffs.append((name, mode, sorted(k for k in set(got) | set(want) if got.get(k) != want.get(k)), want, got))
                        if accept:
                            row['expect'][mode] = got
        print('%s: %d materials, %d results differ' % (os.path.basename(p), n, len(diffs)))
        for name, mode, keys, want, got in diffs[:25]:
            print('   %-9s %s: %s' % (mode, name, ', '.join(keys)))
            for k in keys[:3]:
                print('        %-9s was %s\n        %-9s now %s' % (k, json.dumps(want.get(k))[:260], '', json.dumps(got.get(k))[:260]))
        if len(diffs) > 25:
            print('   ... and %d more' % (len(diffs) - 25))
        if accept and diffs:
            save(p, J)
            print('   accepted: the file now expects the new results')
        elif diffs:
            bad += len(diffs)
    return bad


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a or a[0] not in ('make', 'check'):
        sys.exit(__doc__)
    if a[0] == 'make':
        out = a[a.index('--out') + 1]; folders = [x for i, x in enumerate(a[1:], 1) if x != '--out' and a[i - 1] != '--out']
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        make(folders, out)
    else:
        files = [x for x in a[1:] if not x.startswith('--')] or sorted(glob.glob(str(ROOT / 'tests' / 'corpus_*.json.gz'))) + sorted(glob.glob(str(ROOT / 'knowledge' / 'maps' / '*.json.xz')))
        if not files:
            sys.exit('no corpus files (tests\\corpus_*.json.gz); make one with: corpus.py make <export folder> --out tests\\corpus_<name>.json.gz')
        sys.exit(1 if check(files, '--accept' in a) else 0)
