"""Rebuild rules/cw_bo3_rules.json.gz and cwbo3/planner.py from the techset_map review (v2).

    python build_rules.py [TECHSET_MAP_FOLDER]
    python build_rules.py --decal-writes STATE_JSON [STATE_JSON ...]     (re)make rules/cw_decal_writes.json, then build as above

The plugin never reads techset_map at run time: everything it needs is copied here. planner.py is port_plan_v2.py with its
data loading replaced, so the plugin and the reviewed planner are the same code (tools/test_parity.py checks that).

Decal write masks (2026-11-28): rules/cw_decal_writes.json says, per Cold War decal techset, which G-buffer channels its G-buffer pass writes
(the "write variant"); the BO3 side is read here from the game's own techsetdefs (folder key 'bo3' of _local.py). The planner gives a decal the
BO3 types of the same write variant (DECAL_WRITE_RULES below). STATE_JSON files are the output of the survey script survey_state.py (decals_live
research, 2026-11-28: python survey_state.py <zone>.patched.zone, over a techset zone of the offline reader, e.g. techset_core_common /
techset_mp_sm_vault): one row per techset pass with its render-target state block. To cover another zone, run the survey on its techset zone and
pass all the STATE_JSON files again (the table is rebuilt from the files given; a techset seen in several keeps the first).
"""
import gzip
import json
import re
import struct
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _local import folder  # noqa: E402
ARGS = sys.argv[1:]
if ARGS[:1] == ['--decal-writes']:
    STATE_FILES, ARGS = ARGS[1:], []
else:
    STATE_FILES = []
MAP = folder('techset_map', ARGS[0] if ARGS else None, 'the techset_map review folder')
REV = MAP / 'review_20261124'

# ---- decal write masks (2026-11-28) ---------------------------------------------------------------------------------------------------------------
# G-buffer layout, the same in both games: RT0 = albedo RGB, RT1 = normal RG + gloss/roughness B, RT2 = F0 / reflectance RG + occlusion B (BO3 PC
# path: state.techsetdef "gbuffer reflectance blend" writeChannels rg, "gbuffer occlusion blend" b; Cold War colour+normal decal eaf6071e33d7b29 writes
# RT2 = (0.04a, 0.5a, a, a), a colour+gloss decal e90eb14c5f14ca2 RT2 = (0.04a, 0.5a, 0, a) with mask RG).
# Cold War: state word per RT (u32 at state block +0/+4/+8): bits 23-26 write mask RGBA, 12-15 src blend, 8-11 dst blend (D3D12 enum), bit 5 blend on.
D3D_BLEND = {1: 'ZERO', 2: 'ONE', 3: 'SRC_COLOR', 5: 'SRC_ALPHA', 6: 'INV_SRC_ALPHA'}


def write_variant(masks, rt0_multiply):
    """masks: write channels of RT0..RT2 ('RGB', 'B', '' ...). -> variant name (the same names for both games)"""
    m = tuple(x.upper().replace('-', '') for x in masks)
    if m[0] == 'RGB' and m[1] == 'RGB' and m[2] and not rt0_multiply:
        return 'colour_normal_gloss'
    if m[0] == 'RGB' and m[1] == 'B' and m[2] == 'RG' and not rt0_multiply:
        return 'colour_gloss'
    if m[0] == 'RGB' and m[1] == 'RG' and not m[2] and not rt0_multiply:
        return 'colour_normal'
    if m[0] == 'RGB' and not m[1] and not m[2] and not rt0_multiply:
        return 'colour'
    if not m[0] and m[1] == 'RG' and not m[2]:
        return 'normal'
    if not m[0] and m[1] == 'RG' and m[2] == 'B':
        return 'normal_ao'
    if m[0] == 'RGB' and rt0_multiply and m[1] == 'RGB' and not m[2]:
        return 'multiply_normal_gloss'
    if not m[0] and not m[1] and m[2] == 'B':
        return 'ao'
    if not m[0] and not m[1] and m[2] == 'RG':
        return 'specular'
    return 'other:' + '/'.join(x or '-' for x in m) + (' (RT0 multiply)' if rt0_multiply else '')


def cw_decal_writes(files):
    """survey_state.py rows -> {techset: dict(variant, masks, blend, outputs, passes, zone)}. G-buffer pass = pass 3 or 13 with three render targets
    and blending on at least one of them (blending off on all = an opaque techset). A target the pixel shader has no output for is not written."""
    out = {}
    for p in files:
        zone = Path(p).stem.replace('state_techset_', '')
        per = {}
        for r in json.loads(Path(p).read_text(encoding='utf8')):
            if r['k'] not in (3, 13) or r['nrt'] != 3:
                continue
            sb = bytes.fromhex(r['sb'].replace(' ', ''))
            ws = [struct.unpack_from('<I', sb, 4 * i)[0] for i in range(3)]
            if not any(w >> 5 & 1 for w in ws):
                continue
            outs = [o.split(':')[0] for o in ((r.get('ps') or [None, None])[1] or [])]
            masks = [''.join(c for i, c in enumerate('RGBA') if (w >> 23 & 0xF) >> i & 1) if (not outs or 'T%d' % k in outs) else '' for k, w in enumerate(ws)]
            blend = ['%s/%s' % (D3D_BLEND.get(w >> 12 & 15, w >> 12 & 15), D3D_BLEND.get(w >> 8 & 15, w >> 8 & 15)) if w >> 5 & 1 else 'off' for w in ws]
            per.setdefault(r['ts'], {})[r['k']] = dict(variant=write_variant(masks, blend[0].endswith('/SRC_COLOR')), masks=[x or '-' for x in masks], blend=blend, outputs=outs)
        for ts, ks in per.items():
            if ts in out:
                continue
            vs = sorted({e['variant'] for e in ks.values()})
            e = dict(ks.get(3) or ks.get(13), zone=zone, passes=sorted(ks))
            if len(vs) > 1:
                e['variant'] = 'other:passes disagree ' + ' / '.join(vs)
            out[ts] = e
    return out


def bo3_decal_writes(root):
    """BO3 decal type -> dict(variant, masks, state) from techsetdefs_stable (PC branch of every #if; Technique "gbuffer" -> its template -> State ->
    blendState0..2 -> BlendState writeChannels). Read only."""
    root = Path(root)

    def blocks(text):
        text = re.sub(r'//[^\n]*', '', text)
        keep, mode = [], []
        for ln in text.split('\n'):          # every #if takes its #else branch (PC, not a volume decal, not the tools build); no #else: the block is left out
            s = ln.strip()
            if s.startswith('#if'):
                mode.append(False)
            elif s.startswith('#else'):
                mode[-1] = True
            elif s.startswith('#endif'):
                mode.pop()
            elif all(mode):
                keep.append(ln)
        text = '\n'.join(keep)
        res = []
        for mt in re.finditer(r'(\w+)\(\s*"([^"]+)"\s*\)\s*(?::\s*"([^"]+)")?\s*\{', text):
            i, depth = mt.end(), 1
            while depth and i < len(text):
                depth += {'{': 1, '}': -1}.get(text[i], 0)
                i += 1
            body = text[mt.end():i - 1]
            flat = re.sub(r'\w+\(\s*"?[^"()]*"?\s*\)\s*(?::\s*"[^"]*")?\s*\{[^{}]*\}', '', body)          # nested blocks out
            res.append((mt.group(1), mt.group(2), mt.group(3), {k: q or w for k, q, w in re.findall(r'(\w+)\s*\+?=\s*(?:"([^"]*)"|(\w+))', flat)}))
        return res
    common = blocks((root / 'state.techsetdef').read_text(encoding='utf8', errors='replace')) + \
        blocks((root / 'include' / 'lit_decal_base.inc.techsetdef').read_text(encoding='utf8', errors='replace'))
    out = {}
    for f in sorted((root / 'decal').glob('*.techsetdef')):
        defs = {}
        for kind, name, parent, kv in common + blocks(f.read_text(encoding='utf8', errors='replace')):
            defs[(kind, name)] = (parent, kv)

        def get(kind, name, key, seen=0):
            if (kind, name) not in defs or seen > 8:
                return None
            parent, kv = defs[(kind, name)]
            return kv[key] if key in kv else get(kind, parent, key, seen + 1) if parent else None
        g = defs.get(('Technique', 'gbuffer'))
        if not g:
            continue
        state = g[1].get('state') or (get('TechniqueTemplate', g[0], 'state') if g[0] else None)
        if not state:
            continue
        bs = [get('State', state, 'blendState%d' % k) for k in range(3)]
        if None in bs:
            continue
        masks = [get('BlendState', b, 'writeChannels') or '' for b in bs]
        mul = (get('BlendState', bs[0], 'colorBlendDst') or '').lower() == 'srccolor'
        out[f.stem] = dict(variant=write_variant(masks, mul), masks=[x or '-' for x in masks], state=state, blend_states=bs)
    return out


# Cold War write variant -> how the planner chooses (cwbo3/planner.py decal_write_choice). The candidates are the stock BO3 decal types whose
# techsetdef writes the same channels (bo3_decal_writes); 'prefer' only orders them (and lets a type with no stock material in); 'keep' = the Cold
# War inputs the variant can write at all (an input on a channel the techset does not write is left out, with a note: Cold War does not draw it).
DECAL_FORBID = ['flag_fxanim', 'bloat', 'offsets', 'scroll', 'script_vector', 'multitint', 'micro_tile', 'world_tile', 'emissive']
DECAL_WRITE_RULES = {
    'colour_normal_gloss': dict(keep_today=True, why='every channel written: the family rules already pick a full-write type (lit_decal, _plus, _advanced, _reveal*)'),
    'colour_gloss': dict(keep=['colorMap', 'tintMask', 'glossMap', 'specColorMap', 'revealMap', 'alphaMap', 'alphaMaskMap'], gloss_builtin=True,
                         prefer=['lit_decal_diffuse_spec_gloss', 'lit_decal_diffuse_spec_gloss_advanced', 'lit_decal_diffuse_spec_gloss_reveal', 'lit_decal_diffuse_spec_gloss_reveal_advanced']),
    'colour': dict(keep=['colorMap', 'tintMask', 'revealMap', 'alphaMap', 'alphaMaskMap'], prefer=['lit_decal_diffuse', 'lit_decal_diffuse_reveal']),
    'colour_normal': dict(keep=['colorMap', 'tintMask', 'normalMap', 'revealMap', 'alphaMap', 'alphaMaskMap'], prefer=['lit_decal_diffuse_normal']),
    'normal': dict(keep=['normalMap', 'alphaMaskMap', 'alphaMap', 'revealMap', 'colorMap'], prefer=['lit_decal_normal', 'lit_decal_normal_reveal']),
    'normal_ao': dict(keep=['normalMap', 'aoMap', 'alphaMaskMap', 'alphaMap', 'revealMap', 'colorMap'], prefer=['lit_decal_normal_ao']),
    'multiply_normal_gloss': dict(keep=['colorMap', 'tintMask', 'normalMap', 'glossMap', 'revealMap'], prefer=['lit_decal_normal_gloss_reveal']),
    'ao': dict(keep=['aoMap', 'colorMap', 'alphaMap', 'alphaMaskMap'], prefer=['lit_decal_ao']),
}
WRITES_FILE = PLUGIN / 'rules' / 'cw_decal_writes.json'
if STATE_FILES:
    _w = cw_decal_writes(STATE_FILES)
    WRITES_FILE.write_text(json.dumps(dict(
        what='Cold War decal techset -> the G-buffer channels its G-buffer pass writes (RT0 albedo, RT1 normal RG + roughness B, RT2 F0 RG + AO B). '
             'Made by tools/build_rules.py --decal-writes from survey_state.py output; see build_rules.py for how to extend it to other zones.',
        sources=[Path(p).name for p in STATE_FILES], techsets=_w), indent=0, sort_keys=True), encoding='utf8', newline='\n')
    print('decal writes:', len(_w), 'techsets ->', WRITES_FILE)
cw_writes = json.loads(WRITES_FILE.read_text(encoding='utf8'))['techsets'] if WRITES_FILE.is_file() else {}
if not cw_writes:
    print('!! rules/cw_decal_writes.json missing or empty: decals keep the choice by inputs (run build_rules.py --decal-writes ...)')
bo3_writes = bo3_decal_writes(folder('bo3', None, 'the Black Ops III folder') / 'share' / 'raw' / 'techsetdefs_stable')


def load(p):
    return json.loads(Path(p).read_text(encoding='utf8'))


def hash60(h):
    return '%x' % (int(re.sub(r'^(x?techset_|0x)', '', str(h)), 16) & 0x0fffffffffffffff)


rules = load(REV / 'cw_to_bo3_rules_v2.json')
shaders = load(MAP / 'cw' / 'shader_index.json')
cw = {}
for key, t in load(MAP / 'cw' / 'techsets.json')['techsets'].items():
    b = t.get('behaviour') or {}
    sh = shaders.get(t.get('main_shader') or '') or {}
    cw[hash60(key)] = dict(family=t['family'], behaviour=dict(textures=b.get('textures'), tint_mode=b.get('tint_mode'), tint_strength=b.get('tint_strength'),
                                                              alpha_test=b.get('alpha_test')) if b else None,
                           shader=dict(outputs=sh.get('outputs'), discard=sh.get('discard'), o0w=(sh.get('outputs_expr') or {}).get('o0.w', '')) if sh else None)
techsets = {}
for t in load(MAP / 'bo3' / 'techsets.json')['techsets']:
    if t['is_include'] or t['is_csdef'] or t['origin'] not in ('stock', 'custom'):
        continue
    techsets[t['name']] = dict(name=t['name'], origin=t['origin'], category=t.get('category'), features=t.get('features') or [], is_include=False, is_csdef=False,
                               textures=[dict(name=x['name'], gdt_field=x.get('gdt_field'), semantic=x.get('semantic'), default_image=x.get('default_image')) for x in t['textures']],
                               constants=[dict(name=c['name'], gdt_fields=c.get('gdt_fields') or [], components=c.get('components') or {}) for c in t.get('constants') or []])
stock = {}
for n, e in load(MAP / 'bo3' / 'stock_materials.json')['by_techset'].items():
    builtins = {f: {k.split(':', 1)[1]: c for k, c in m.items() if k.startswith('$builtin:')} for f, m in (e.get('image_semantics_by_field') or {}).items()}
    stock[n] = dict(count=e['count'], builtins={f: m for f, m in builtins.items() if m})
uncovered = {}
for t in load(REV / 'helper' / 'cw_techset_inventory.json')['uncovered_techsets']:
    c = {}
    for k in t.get('surface_class') or []:
        c[k['class']] = c.get(k['class'], 0) + k['materials']
    uncovered[hash60(t['techset'])] = dict(family=t.get('family'), cls=max(c, key=c.get) if c else None)
alias = {'perceptualRoughnessMap': 'glossMap', 'perceptualRoughnessMapDetail2': 'unk_semantic_0x5031EE8E', 'perceptualRoughnessMapDetail3': 'unk_semantic_0x5031EE8F',
         'BaseColorMap': 'baseColorMap', 'frayMap': 'unk_semantic_0x14BA5BF0', 'detailColorMap': 'unk_semantic_0x3832C5B0', 'saturationMap': 'unk_semantic_0x13817CC0',
         'baseAlphaMap': 'unk_semantic_0x4B36271D', 'baseColor': 'unk_semantic_0x52BD8CA8', 'thinFilmThicknessMap': 'unk_semantic_0xBA68F89F',
         'alphaMapDetail2': 'unk_semantic_0xC765B60B', 'edgeAlphaMask': 'unk_semantic_0x2D0BC3'}
core = load(MAP / 'bo3' / 'material_schema.json')['image_semantics']['core_semantic_by_semantic']
for _v, _r in DECAL_WRITE_RULES.items():          # the rule data must agree with what the BO3 techsetdefs write
    for _n in _r.get('prefer', []):
        assert (bo3_writes.get(_n) or {}).get('variant') == _v, ('DECAL_WRITE_RULES', _v, _n, bo3_writes.get(_n))
decal_writes = dict(techsets={ts: e['variant'] for ts, e in sorted(cw_writes.items())},
                    bo3_types={n: e['variant'] for n, e in sorted(bo3_writes.items()) if n in techsets}, rules=DECAL_WRITE_RULES, forbid=DECAL_FORBID)
out = dict(schema='cw-bo3-materials-v1', rules=rules, cw_techsets=cw, uncovered=uncovered, bo3_techsets=techsets, stock=stock, semantic_alias=alias, core_semantic=core,
           decal_writes=decal_writes)
(PLUGIN / 'rules').mkdir(exist_ok=True)
with gzip.GzipFile(PLUGIN / 'rules' / 'cw_bo3_rules.json.gz', 'wb', mtime=0) as f:
    f.write(json.dumps(out, separators=(',', ':'), sort_keys=True).encode('utf8'))

# --- planner.py
src = (REV / 'port_plan_v2.py').read_text(encoding='utf8')
a = src.index('ROOT = Path(__file__)')
b = src.index('SAMPLED_NAME = ')
head = '''import gzip

_D = json.loads(gzip.open(Path(__file__).resolve().parents[1] / 'rules' / 'cw_bo3_rules.json.gz', 'rt', encoding='utf8').read())
if _D.get('schema') != 'cw-bo3-materials-v1':
    raise ValueError('rules/cw_bo3_rules.json.gz has an unknown schema; rebuild it with tools/build_rules.py')
RULES, BO3_T, STOCK, _CWT, UNCOVERED, ALIAS, CORE = (_D[k] for k in ('rules', 'bo3_techsets', 'stock', 'cw_techsets', 'uncovered', 'semantic_alias', 'core_semantic'))
PREFIX = ''
'''
src = '"""GENERATED by tools/build_rules.py from techset_map/review_20261124/port_plan_v2.py. Do not edit by hand."""\n' + src[src.index('import colorsys'):a] + head + src[b:]
src = src[:src.index('def main():')]


def sub(o, n):
    global src
    assert src.count(o) == 1, (src.count(o), o[:80])
    src = src.replace(o, n)


sub("sh = SHADERS.get((_CWT.get(m['techset']) or {}).get('main_shader') or '') or {}", "sh = (_CWT.get(m['techset']) or {}).get('shader') or {}")
sub("oe = sh.get('outputs_expr') or {}", "oe = {'o0.w': sh.get('o0w') or ''}")

# a rule key that is present with the value None (convert.forbidding() used to leave forbid_features None) is read as empty: this was in the shipped
# planner.py as a hand edit, not in this generator (found 2026-11-28 when regenerating); now generated so a rebuild keeps it
for _k, _d in (('categories', "[]"), ('require_features', "[]"), ('forbid_features', "[]")):
    sub("rules_fam.get('%s', %s))" % (_k, _d), "rules_fam.get('%s') or %s)" % (_k, _d))
sub("prefer = rules_fam.get('prefer', [])\n", "prefer = rules_fam.get('prefer') or []\n")

# ---- decal fixes of 2026-11-28. The reviewed planner (port_plan_v2.py) is left as it is; these are the only differences from it, so tools/test_parity.py
# reports exactly the materials they change.
# (a) the gloss bake keys on the Cold War semantic, not on the GDT field. On lit_decal_normal / lit_decal_normal_ao the GDT field cosinePowerMap is the
#     alphaMaskMap slot (BO3 techsets: cosinePowerMap is glossMap on 334 types, alphaMaskMap on 3). Keyed on the field, the alpha mask got a gloss range
#     (glossRangeMin/Max + glossSurfaceType on a type with no gloss constant) and the false flag "perceptualRoughnessRange not captured": mp_sm_vault
#     export of 2026-11-27, 175 lit_decal_normal* materials; test set of 21 vault models, 27 of 27.
sub("    gl = slots.get('cosinePowerMap')\n",
    "    gl = next((s_ for s_ in slots.values() if s_['cw_semantic'] == 'glossMap'), None)   # the roughness map wherever it lands (build_rules.py fix (a))\n")
# (b) Cold War multiplies its coverage mask by alphaScalar (rules: alphaMap "Opacity = R * alphaScalar * vertex alpha"; live 2026-11-28, techset 88cf453a1e7afa5:
#     coverage = alphaMaskMap.r x vertex alpha, its only output is the normal). The bake applied it only when the mask went into colorMap.a (decal_alpha_pack);
#     a mask kept in its own slot (lit_decal_normal* alphaMaskMap) lost it. Now its picture gets it (images.py, single_channel_r with alpha_scalar).
sub("    consts = {}\n    # --- tint\n",
    "    for s_ in slots.values():   # build_rules.py fix (b)\n"
    "        if s_['cw_semantic'] in ('alphaMap', 'alphaMaskMap') and s_['recipe'] == 'single_channel_r' and not s_['cw_image'].startswith('$'):\n"
    "            sc_ = alpha_scale(m, flags)\n"
    "            if sc_:\n"
    "                s_['params'] = dict(s_.get('params') or {}, **sc_)\n"
    "    consts = {}\n    # --- tint\n")
# (c) useColorSpec on a DECAL: the fullspec preference added lit_advanced_fullspec and the category Geometry Advanced to every family, so a decal became
#     lit_transparent_advanced_fullspec (mp_sm_vault: mtl_p9_ams_vcr_retro_01_decal_01, mtl_p9_ams_tv_antenna_01_hi_abrasion, uk_file_cabinet_garage_01_decals,
#     wc/metal_trim_edge_04_dec; Berlin: wc/metal_bare_capital_ship_ext_decal_sheet_a; Nuketown: mtl_p9_rus_arcade_cabinet_decal_detail_button; all of material
#     record class decal). BO3 has decal fullspec types (lit_decal_advanced_fullspec, lit_decal_metallic_fullspec, lit_decal_specular_fullspec): a decal family
#     prefers lit_decal_advanced_fullspec and keeps its own categories (Decal).
sub("        rf = dict(rf, prefer=['lit_advanced_fullspec'] + list(rf.get('prefer', [])), categories=sorted(set(rf.get('categories', [])) | {'Geometry Advanced'}))\n",
    "        rf = (dict(rf, prefer=['lit_decal_advanced_fullspec'] + list(rf.get('prefer', []))) if fam.startswith('decal')   # build_rules.py fix (c)\n"
    "              else dict(rf, prefer=['lit_advanced_fullspec'] + list(rf.get('prefer', [])), categories=sorted(set(rf.get('categories', [])) | {'Geometry Advanced'})))\n")
# (d) decal write masks (2026-11-28). A decal is given the BO3 types that write the same G-buffer channels as its Cold War techset (rules: decal_writes,
#     made above from rules/cw_decal_writes.json and the BO3 techsetdefs). Before, the type came from the inputs alone: a Cold War decal that writes colour +
#     gloss and keeps the normal (RT0 RGB, RT1 B, RT2 RG) but binds no gloss map became lit_decal_diffuse (gloss and F0 not written), one with a normal map
#     bound but not written became a full decal that overwrites the normal. Only for decal families; a techset not in the table keeps the choice by inputs
#     (q['decal_write'], convert says how many).
sub("PREFIX = ''\n",
    "PREFIX = ''\n"
    "DECAL_WRITES = _D.get('decal_writes') or dict(techsets={}, bo3_types={}, rules={}, forbid=[])   # build_rules.py fix (d)\n")
sub("def authored(m, sem_name):\n", '''def decal_write_choice(m, fam, assign, sel_need, rf, full_spec):
    """build_rules.py fix (d): the BO3 types that write what the Cold War decal techset writes. -> {} (not a decal), dict(variant, status[, cand,
    assign, left, gloss_builtin])"""
    if not fam.startswith('decal'):
        return {}
    v = DECAL_WRITES['techsets'].get(m['techset'])
    if v is None:
        return dict(variant=None, status='techset not in the write-mask table')
    rule = DECAL_WRITES['rules'].get(v)
    if rule is None:
        return dict(variant=v, status='no BO3 type writes these channels (%s)' % v)
    if rule.get('keep_today'):
        return dict(variant=v, status='kept: ' + rule['why'])
    keep = set(rule['keep'])
    trimmed = {k: a for k, a in assign.items() if a['cw_semantic'] in keep}
    left = sorted(a['cw_semantic'] for a in assign.values() if a['cw_semantic'] not in keep and not a['cw_image'].startswith('$'))
    wneed = {k for k in sel_need if k in trimmed}
    types = {n for n, w in DECAL_WRITES['bo3_types'].items() if w == v}
    wrf = dict(rf, prefer=list(rule.get('prefer') or []), categories=['Decal'], require_features=[], forbid_features=list(DECAL_WRITES.get('forbid') or []), prefer_first=False)
    cand = [c for c in pick_target(fam, wneed, wrf) if c[3] in types]
    if not cand:          # an input bound to a built-in picture ($white_reveal ...) carries no data: without those
        built = {k for k in wneed if k in trimmed and k != 'colorMap' and str(trimmed[k]['cw_image']).startswith('$')}
        cand = [c for c in pick_target(fam, wneed - built, wrf) if c[3] in types] if built else []
        if cand:
            trimmed = {k: a for k, a in trimmed.items() if k not in built}
    if full_spec:
        cand = [c for c in cand if 'fullspec' in c[3]] or cand
    if not cand:
        return dict(variant=v, status='no BO3 type of this write kind takes ' + (', '.join(sorted(wneed)) or 'no input'))
    return dict(variant=v, status='applied', cand=cand, assign=trimmed, left=left, gloss_builtin=bool(rule.get('gloss_builtin')))


def authored(m, sem_name):
''')
sub("    if full_spec:\n        cand = [c for c in cand if 'fullspec' in c[3]] or cand\n    target, exact = None, False\n",
    "    if full_spec:\n        cand = [c for c in cand if 'fullspec' in c[3]] or cand\n"
    "    dw = decal_write_choice(m, fam, assign, sel_need, rf, full_spec)   # build_rules.py fix (d)\n"
    "    write_left = []\n"
    "    if dw.get('cand'):\n"
    "        cand, assign, write_left = dw['cand'], dw['assign'], dw['left']\n"
    "        need = set(assign)\n"
    "        notes[:] = [x for x in notes if not x.startswith('colour-only decal:')]\n"
    "        notes.append('decal write mask: the Cold War techset writes %s (rules/cw_decal_writes.json); BO3 types that write the same: %s' % (dw['variant'], cand[0][3]))\n"
    "        if write_left:\n"
    "            notes.append('decal write mask: %s left out, the Cold War techset does not write that channel' % ', '.join(write_left))\n"
    "        if dw['gloss_builtin'] and 'glossMap' in textures_of(cand[0][3]) and not any(a['cw_semantic'] == 'glossMap' for a in assign.values()):\n"
    "            rr_ = setting(m, 'perceptualRoughnessRange')[0]\n"
    "            assign['glossMap'] = dict(cw_semantic='glossMap', cw_image='$white_gloss' if rr_ else '$black_gloss', recipe='roughness_to_bo3_gloss', image_semantic='glossMap', confidence='inferred')\n"
    "            notes.append('decal write mask: no roughness map bound; Cold War writes one roughness (perceptualRoughnessRange low end, shader 280060193): built-in gloss'\n"
    "                         + ('' if rr_ else ' at the rough end (range not captured; the most common low end of these techsets in the material database is 0.904)'))\n"
    "    elif dw.get('status', '').startswith('no BO3 type'):\n"
    "        flags.append('REVIEW: decal write mask %s: %s; the type chosen by the inputs is kept' % (dw['variant'], dw['status']))\n"
    "    target, exact = None, False\n")
sub("x not in reached | packed | {'thermalHeatmap', 'mixMap1'}", "x not in reached | packed | {'thermalHeatmap', 'mixMap1'} | set(write_left)")
sub("custom_alt=rf.get('custom_alt'), ", "custom_alt=rf.get('custom_alt'), decal_write={k: dw[k] for k in ('variant', 'status') if k in dw} or None, ")
(PLUGIN / 'cwbo3').mkdir(exist_ok=True)
(PLUGIN / 'cwbo3' / 'planner.py').write_text(src, encoding='utf8', newline='\n')          # LF like the rest of the plugin (Windows wrote CRLF)
(PLUGIN / 'cwbo3' / '__init__.py').write_text('', encoding='utf8')
print('rules', (PLUGIN / 'rules' / 'cw_bo3_rules.json.gz').stat().st_size, 'bytes;', len(cw), 'known +', len(uncovered), 'other CW techsets;', len(techsets), 'BO3 techsets')
