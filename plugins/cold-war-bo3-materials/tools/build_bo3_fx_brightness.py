"""Builds rules/bo3_fx_picture_brightness.json: how bright Treyarch draws each effect picture in Black Ops 3's own effects.

    python tools/build_bo3_fx_brightness.py [<Black Ops III folder>]      (default: "bo3" in tools/local_paths.json)

Evidence: Treyarch names an emissive effect material after its picture and its scaleRGB: gfx_<picture>_em_i<scaleRGB> (gfx_spark_blink_anim_em_i12000
on fx/light/fx_light_emergency_flare_red.efx), and a name without _i<N> has the material default 8 (deffiles/material.awi: scaleRGB default 8,
"HDR Scale"). Every stock effect in share/raw/fx is read (ported effects under cold_war / black_ops_* are skipped), each use is counted.
Per picture the table keeps every value with its count and the one used most ('usual'; a tie goes to the dimmer value).
2026-12-02, Miami: 66 of 129 emissive materials have a Treyarch picture; ours were 2 stops brighter (median), sparks up to 10 stops.
"""
import collections
import glob
import json
import re
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3.fxmaterials import picture_key          # noqa: E402

SKIP = ('cold_war', 'black_ops_5', 'black_ops_cw', 'wraith')


def bo3_folder():
    if len(sys.argv) > 1:
        return Path(sys.argv[1])
    lp = PLUGIN / 'tools' / 'local_paths.json'
    return Path(json.loads(lp.read_text(encoding='utf8'))['bo3'])


def main():
    bo3 = bo3_folder()
    files = [f for f in glob.glob(str(bo3 / 'share' / 'raw' / 'fx' / '**' / '*.efx'), recursive=True) if not any(s in f.lower() for s in SKIP)]
    if not files:
        sys.exit('no stock effects under %s\\share\\raw\\fx' % bo3)
    uses = collections.defaultdict(collections.Counter)
    for f in files:
        for n in re.findall(r'"(gfx[0-9]*_[a-z0-9_]+)"', open(f, encoding='latin1').read()):
            if '_em' in n:
                m = re.search(r'_i(\d+)', n)
                uses[picture_key(n)][int(m.group(1)) if m else 8] += 1
    table = {k: dict(values={str(v): c for v, c in sorted(cnt.items())}, usual=max(cnt.items(), key=lambda kv: (kv[1], -kv[0]))[0]) for k, cnt in uses.items()}
    doc = dict(source='Treyarch effects in %d stock .efx files of share/raw/fx (material names gfx_<picture>_em_i<scaleRGB>; no _i = 8)' % len(files),
               built_by='tools/build_bo3_fx_brightness.py', pictures=table)
    out = PLUGIN / 'rules' / 'bo3_fx_picture_brightness.json'
    out.write_text(json.dumps(doc, indent=0, sort_keys=True), encoding='utf8')
    print('%d stock effects, %d emissive pictures -> %s' % (len(files), len(table), out))


if __name__ == '__main__':
    main()
