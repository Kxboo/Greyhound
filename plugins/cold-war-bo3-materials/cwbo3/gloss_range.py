r"""GLOSS RANGE on gloss-picture-less types, for packages and installs made before the rule (2026-12-16, patch step 'gloss_range').

mp_drive's entrance slab looked wet / plastic in BO3: its soil and dirt layers are lit_decal, a type with no gloss picture slot whose shader reads
its gloss from glossRangeMax only; the export never wrote the range on lit_decal, so BO3's default 0..13 (near mirror) applied where Cold War's
roughness (0.76 .. 0.90) is gloss 2 .. 0 (research\terrain_cover_models_20261215). planner.py now writes it on new exports (GLOSS_FROM_RANGE).
This step fills ONLY glossRangeMin / glossRangeMax into the existing GDT entries of those types that lack them, from Cold War's own
perceptualRoughnessRange in the shipped material database (convert.db_row, the same data the planner uses). Nothing else in a GDT changes;
an entry whose Cold War material has no range in the database is left as it is and said (no number is guessed).

    apply_root(root, final, say, backup) -> dict(gdts, written, no_range [names], not_found [names])
      root  = a package's bo3 folder or an installed Black Ops III folder; final = the package (its report names each BO3 material's Cold War material)
"""
import json
import re
import shutil
from pathlib import Path

ENT = re.compile(r'^\t"([^"\n]+)" \( "material\.gdf" \)(\r?\n)\t\{\r?\n(.*?)^\t\}\r?\n', re.M | re.S)
KV = re.compile(r'^\t\t"([^"]+)" "([^"]*)"\r?$', re.M)


def cold_war_names(final):
    """{BO3 material name (lower): Cold War material name} from the package's material reports"""
    out = {}
    for f in sorted((Path(final) / 'report').rglob('material_report.json')):
        try:
            d = json.loads(f.read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        for r in d.get('report') or []:
            if r.get('bo3') and r.get('name'):
                out.setdefault(r['bo3'].lower(), r['name'])
    return out


def _roughness(cw_name):
    from . import convert
    row, _n = convert.db_row(cw_name)
    if row is None:
        short = cw_name.split('/', 1)[-1]
        db = convert.material_db()
        for pre in ('mc/', 'wc/', 'clt/', 'mcs/', ''):
            if (pre + short) in db:
                row = db[pre + short]
                break
    if row is None:
        return None, 'not in the material database'
    consts = row[2] if len(row) > 2 and isinstance(row[2], dict) else {}
    rr = consts.get('perceptualRoughnessRange')
    if not rr or not (rr[0] or rr[1]):
        return None, 'no roughness range in the material database'
    return float(rr[0]), None


def apply_root(root, final, say=print, backup=None, name=None):
    from . import planner
    root, final = Path(root), Path(final)
    names = cold_war_names(final)
    rep = dict(gdts=0, written=0, no_range=[], not_found=[], types={})
    sd = root / 'source_data'
    gdts = sorted((sd / 'cold_war' / name).rglob('*.gdt')) if name and (sd / 'cold_war' / name).is_dir() else sorted(sd.rglob('*.gdt'))
    for g in gdts:
        raw = g.read_bytes()
        text = raw.decode('utf8', errors='replace')
        if '"lit_decal"' not in text and '"lit"' not in text:
            continue
        out, last, changed = [], 0, 0
        for m in ENT.finditer(text):
            kv = dict(KV.findall(m.group(3)))
            t = kv.get('materialType')
            if t not in planner.GLOSS_FROM_RANGE or 'glossRangeMax' in kv or kv.get('cosinePowerMap'):
                continue
            bo3 = m.group(1)
            key = bo3.lower()
            base = re.sub(r'_cv[0-9a-f]{6}$', '', key)          # a colour copy (colour_sets) has its material's gloss
            if name and base.endswith('_' + name.lower()):
                base = base[:-len('_' + name)]          # the installer's <material>_<map> copy
            cw = names.get(key) or names.get(base)
            if not cw:          # not in this export's report (another step's material): the database by its own name
                from . import convert
                for cand in (base, 'mc/' + base, 'wc/' + base):
                    if convert.db_row(cand)[0] is not None:
                        cw = cand
                        break
            if not cw:
                rep['not_found'].append(bo3)
                continue
            lo, why = _roughness(cw)
            if lo is None:
                rep['no_range'].append('%s (%s: %s)' % (bo3, cw, why))
                continue
            nl = m.group(2)
            add = '\t\t"glossRangeMax" "%.2f"%s\t\t"glossRangeMin" "0"%s' % (planner.gloss_of_roughness(lo), nl, nl)
            body = m.group(3)
            out += [text[last:m.start(3)], body + add]
            last = m.end(3)
            changed += 1
            rep['types'][t] = rep['types'].get(t, 0) + 1
        if not changed:
            continue
        out.append(text[last:])
        if backup:
            b = Path(backup) / g.relative_to(root)
            if not b.exists():
                b.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(g, b)
        g.write_bytes(''.join(out).encode('utf8'))
        rep['gdts'] += 1
        rep['written'] += changed
    say('gloss range: %d materials given Cold War\'s gloss (%s) in %d GDTs of %s' % (
        rep['written'], ', '.join('%s x%d' % kv for kv in sorted(rep['types'].items())) or 'none', rep['gdts'], root))
    if rep['no_range']:
        say('   !! gloss range: %d materials have no Cold War roughness range in the material database: left on BO3\'s default 0..13 (e.g. %s)' % (
            len(rep['no_range']), '; '.join(rep['no_range'][:3])))
    if rep['not_found']:
        say('   !! gloss range: %d materials are not in the package report (not this export\'s): left as they are (e.g. %s)' % (
            len(rep['not_found']), ', '.join(rep['not_found'][:5])))
    return rep
