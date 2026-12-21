r"""How far the techset alone carries a material that is NOT in the material database (a later game version, a zone the database's install did not have).

    python tools\test_techset_profile.py [file ...]          default: the live captures in knowledge\maps\*.json.xz

Every material of a recorded Greyhound capture is planned three ways and compared with the plan the full database gives:
    text only            what Greyhound printed
    text + techset       as if the material were missing from the database but its techset is known from OTHER materials
                         (a techset whose only database material is this one counts as unknown: nothing else could tell)
    text + database      the reference
Exit 1 when "text + techset" agrees with the reference less often than "text only" on type or on tint.
"""
import copy
import glob
import gzip
import json
import lzma
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cwbo3 import convert  # noqa: E402


def outcome(m):
    q = convert.plan(m)
    if q.get('status') not in ('exact', 'approx'):
        return None, None, None, False
    tint = (tuple(sorted(str(b.get('recipe')) for b in q.get('bake') or [])), json.dumps(q['constants'].get('colorTint')))          # how the tint is applied
    decided = not q.get('tint_assumed_multiply')
    return q['bo3_techset'], tint, json.dumps({k: v for k, v in sorted(q['constants'].items()) if not k.startswith('_')}), decided


def main():
    files = sys.argv[1:] or sorted(glob.glob(str(ROOT / 'knowledge' / 'maps' / '*.json.xz'))) + sorted(glob.glob(str(ROOT / 'tests' / 'corpus_*live*.json.gz')))
    db = convert.material_db()
    n = 0
    score = {k: dict(type=0, tint=0, all=0, decided=0) for k in ('text only', 'text + techset')}
    used = alone = unknown = 0
    for f in files:
        raw = open(f, 'rb').read()
        J = json.loads(lzma.decompress(raw) if f.endswith('.xz') else gzip.decompress(raw))
        rows = J.get('live') if f.endswith('.xz') else J.get('materials', J)          # a Greyhound capture: the live rows of a knowledge file
        if not rows:
            continue
        for name, row in rows.items():
            m = row['material']
            if not convert.db_row(m.get('name'))[0]:
                continue                                    # not in the database: there is no reference for it
            ref = outcome(convert.enrich(copy.deepcopy(m)))
            if ref[0] is None:
                continue
            n += 1
            prof = db.techset_profile(m.get('techset')) if m.get('techset') else None
            if prof is None:
                unknown += 1
            elif prof['materials'] < 2:
                alone += 1
            else:
                used += 1
            got = {'text only': outcome(copy.deepcopy(m)),
                   'text + techset': outcome(convert.enrich_from_techset(copy.deepcopy(m)) if prof and prof['materials'] >= 2 else copy.deepcopy(m))}
            for k, o in got.items():
                score[k]['type'] += o[0] == ref[0]
                score[k]['tint'] += o[0] == ref[0] and o[1] == ref[1]
                score[k]['all'] += o[:3] == ref[:3]
                score[k]['decided'] += o[3]
    print('%d materials with a database reference (%s)' % (n, ', '.join(Path(f).name for f in files)))
    print('techset known from other materials: %d, known only from the material itself (counted as unknown): %d, techset not in the text: %d' % (used, alone, unknown))
    print('%-16s %-10s %-22s %-28s %s' % ('', 'same type', 'same type and tint', 'same type and every setting', 'tint mode known, not assumed'))
    for k, v in score.items():
        print('%-16s %-10d %-22d %-28d %d' % (k, v['type'], v['tint'], v['all'], v['decided']))
    print('%-16s %-10d %-22d %-28d' % ('text + database', n, n, n))
    a, b = score['text only'], score['text + techset']
    return 1 if b['type'] < a['type'] or b['tint'] < a['tint'] else 0


if __name__ == '__main__':
    sys.exit(main())
