r"""Collect rules/cw_group_names.json: names of Cold War script groups (light / effect exploders) that the game keeps only as a hash.

    python tools/build_group_names.py SOURCE [SOURCE ...]

A SOURCE is a capture file or a folder searched for them: Map Kit caches (source/lights_capture.json, source/fx_placements.json) and
research captures (light_exploders_live.json, ...). Any {"name": ..., "hash": ...} pair found in them is kept ONLY when the name hashes to
the same value in Cold War's own name hash (FNV-1a 64 of the lower-case name, compared on 63 bits, as the game stores it), so the list can
never put a wrong name on a group. Effect group names (which the game stores as text) are added with their computed hash. The table only
grows: names already in it stay.
"""
import json
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
OUT = PLUGIN / 'rules' / 'cw_group_names.json'
M63 = (1 << 63) - 1


def fnv64(s):
    h = 0xcbf29ce484222325
    for c in s.lower().encode('utf8'):
        h = ((h ^ c) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h


def pairs(o):
    """every (name, hash) pair, and every bare group name, anywhere in a json document"""
    if isinstance(o, dict):
        n, h = o.get('name'), o.get('hash')
        if isinstance(n, str) and n and not n.startswith('cw_exploder_'):
            yield n, h
        for v in o.values():
            yield from pairs(v)
    elif isinstance(o, list):
        for v in o:
            yield from pairs(v)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    table = json.loads(OUT.read_text(encoding='utf8'))['names'] if OUT.is_file() else {}
    files = []
    for a in sys.argv[1:]:
        p = Path(a)
        files += [p] if p.is_file() else [f for pat in ('lights_capture.json', 'fx_placements.json', 'light_exploders_live.json') for f in p.rglob(pat)]
    added, refused = 0, []
    for f in files:
        try:
            doc = json.loads(f.read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        for n, h in pairs(doc):
            k = '%016x' % (fnv64(n) & M63)
            if h:
                try:
                    if int(str(h), 16) & M63 != fnv64(n) & M63:
                        refused.append((n, h, str(f)))
                        continue
                except ValueError:
                    continue
            elif not n.startswith(('fxexp_', 'lgtexp_', 'lgt_', 'fx_')):          # a bare name of an unknown kind: not a group name
                continue
            if k not in table:
                table[k] = n
                added += 1
    doc = dict(schema='cw-group-names-v1', hash='FNV-1a 64 of the lower-case name, 63 bits, hex', note='every name here was checked against its hash',
               names=dict(sorted(table.items())))
    OUT.write_text(json.dumps(doc, indent=0), encoding='utf8')
    print('%d names in %s (%d new); %d pairs refused because the name does not hash to the group (%s)' % (len(table), OUT, added, len(refused), refused[:3]))


if __name__ == '__main__':
    main()
