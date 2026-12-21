"""Rebuild rules/bo3_rules.json and rules/known_names.txt.gz, the two data files the exporter reads.

The exporter holds no BO3 knowledge in code: which GDT field a shader input goes to, which image usage BO3 expects
there, which code image fills an unused field, and which material type a BO4 material takes all come from this file.
It is compiled from four sources, so the rules can be regenerated (and extended) without touching the exporter:

  techset_map/bo3/techsets.json         every BO3 techset: shader input -> GDT field, default image, image usage
  techset_map/bo3/stock_materials.json  how BO3's shipped materials fill each field, per material type
  techset_map/bo3/material_schema.json  the GDT material fields (which constants are colours, which are floats)
  techset_map/bo3/semantics_matrix.json image usage per shader-input name across all stock techsets
  learned_rules.json                    learn_rules.py: BO4 signature -> materialType, from a finished port

Usage: python build_rules.py [--techset-map DIR] [--learned FILE] [--bindings FILE] [--names-from FILE_OR_DIR ...]
"""
import argparse, gzip, json, os
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / 'rules'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    # (2026-12-06) no folder of the author's PC as a default: give them, or set BO4_TECHSET_MAP / BO4_LEARNED_RULES / BO4_TECHSET_BINDINGS
    ap.add_argument('--techset-map', default=os.environ.get('BO4_TECHSET_MAP'))
    ap.add_argument('--learned', default=os.environ.get('BO4_LEARNED_RULES'))
    ap.add_argument('--bindings', default=os.environ.get('BO4_TECHSET_BINDINGS'))
    ap.add_argument('--names-from', nargs='*', default=[], help='a JSON object/list of asset names, a text file (one name per line), '
                    'or a folder whose sub-folder names are model names')
    a = ap.parse_args()
    missing = [n for n, v in (('--techset-map', a.techset_map), ('--learned', a.learned), ('--bindings', a.bindings)) if not v]
    if missing:
        ap.error('give %s (or set BO4_TECHSET_MAP / BO4_LEARNED_RULES / BO4_TECHSET_BINDINGS)' % ', '.join(missing))
    tm = Path(a.techset_map)
    load = lambda p: json.loads(Path(p).read_text(encoding='utf-8', errors='replace'))

    catalogue = load(tm / 'techsets.json')['techsets']
    rows = catalogue.items() if isinstance(catalogue, dict) else ((x.get('name'), x) for x in catalogue)
    techsets, stock = {}, []
    for name, v in rows:
        if v.get('is_include') or not v.get('textures'):
            continue
        inputs = {}
        for x in v['textures']:
            if not x.get('gdt_field'):
                continue
            semantic = x['semantic'][0] if isinstance(x['semantic'], list) else x['semantic']
            inputs[x['name']] = [x['gdt_field'], x.get('default_image') or '', semantic]
        techsets[name] = inputs
        if v.get('origin') == 'stock' and v.get('category') in ('Geometry', 'Geometry Plus', 'Decal', 'Geometry Advanced', None):
            stock.append(name)

    stock_builtins = {}
    for name, v in load(tm / 'stock_materials.json')['by_techset'].items():
        if not v.get('count'):
            continue
        fields = {}
        for field, uses in v.get('image_semantics_by_field', {}).items():
            fields[field] = {k[len('$builtin:'):]: n for k, n in uses.items() if k.startswith('$builtin:')}
        stock_builtins[name] = fields   # an empty dict still says: BO3 ships materials of this type

    gdt_fields = {f['name'].lower(): [f['name'], f['awi_type']] for f in load(tm / 'material_schema.json')['material_fields']
                  if f.get('name') and f.get('awi_type') in ('Color', 'Float')}
    input_semantics = {}
    for slot, v in load(tm / 'semantics_matrix.json')['inputs'].items():
        declared = {k: n for k, n in v.get('image_semantics', {}).items() if k not in ('None', 'Custom', 'HDR', 'effectMap')}
        if declared:
            input_semantics[slot] = max(declared, key=declared.get)

    learned_all = load(a.learned)
    learned = {k: learned_all[k] for k in ('learned_from', 'types_by_signature', 'types_by_family', 'property_by_type_slot', 'constant_keys_by_type',
                                           'image_settings_by_semantic', 'image_template_by_property', 'bo3_code_images')}
    learned['image_template_by_property'] = {k: {'semantic': (v or {}).get('semantic')} for k, v in learned['image_template_by_property'].items()}
    bindings = {}
    if Path(a.bindings).is_file():
        for mtype, v in load(a.bindings).items():
            if not techsets.get(mtype) and isinstance(v, dict) and v.get('textures'):
                bindings[mtype] = {slot: [b.get('property'), b.get('default', '')] for slot, b in v['textures'].items() if b.get('property')}

    OUT.mkdir(parents=True, exist_ok=True)
    rules = {'schema': 'bo4-offline-rules-v1', 'techsets': techsets, 'stock': sorted(stock), 'stock_builtins': stock_builtins, 'gdt_fields': gdt_fields,
             'input_semantics': input_semantics, 'bindings': bindings, 'learned': learned}
    (OUT / 'bo3_rules.json').write_text(json.dumps(rules, separators=(',', ':')), encoding='utf-8')
    print(f'bo3_rules.json: {len(techsets)} techsets ({len(stock)} stock geometry/decal), {len(stock_builtins)} types with shipped materials, '
          f'{len(learned["types_by_signature"])} learned signatures, {(OUT / "bo3_rules.json").stat().st_size // 1024} KB')

    if a.names_from:
        names = set()
        for src in a.names_from:
            p = Path(src)
            if p.is_dir():
                names |= {c.name for c in p.iterdir() if c.is_dir()}
            elif p.suffix.lower() == '.json':
                names |= set(load(p))
            else:
                names |= {line.strip() for line in p.read_text(encoding='utf-8', errors='replace').splitlines() if line.strip()}
        names = sorted(n.lower() for n in names if n and ' ' not in n and len(n) < 120)
        with gzip.open(OUT / 'known_names.txt.gz', 'wt', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(names) + '\n')
        print(f'known_names.txt.gz: {len(names)} names, {(OUT / "known_names.txt.gz").stat().st_size // 1024} KB')


if __name__ == '__main__':
    main()
