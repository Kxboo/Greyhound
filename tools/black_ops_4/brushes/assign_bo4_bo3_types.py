"""BO4 types from captured BO4 declarations, checked against every brush side.

BO3 choices compare named properties in the shipped catalogue. Differences and
unnamed source bits remain explicit; no CW binary layouts or flag masks enter
this decoder.
"""

# Support direct execution and the isolated packaged Python runtime.
import sys as _tool_sys
from pathlib import Path as _ToolPath
TOOLS_ROOT = next(p for p in _ToolPath(__file__).resolve().parents if (p / "tool_bootstrap.py").is_file())
_tool_sys.path.insert(0, str(TOOLS_ROOT))
import tool_bootstrap as _tool_bootstrap
_tool_bootstrap.activate(__file__)
REPO_ROOT = TOOLS_ROOT.parent
import hashlib
import json
from collections import Counter
from pathlib import Path
import numpy as np

CLIP_NAMES = {'missileClip', 'bulletClip', 'playerClip', 'aiClip', 'vehicleClip',
              'itemClip', 'canShootClip', 'aiSightClip', 'utilityClip', 'playerVehicleClip'}
TRAVERSAL = {'ladder', 'mantleOn', 'mantleOver', 'climbWall', 'climbPipe'}
CLIP_TOOLS = {'clip','clip_player','clip_ai','clip_full','clip_nosight','clip_slick',
    'clip_slick_player','clip_physics','clip_missile','nosight_noclip','clip_weapon',
    'clip_vehicle','clip_novehicle','clip_player_vehicle','clip_utility',
    'clip_playervehicle_only','clip_player_playervehicle','clip_missile_no_player',
    'clip_nosight_novehicle'}
# Measured BO4 declaration tuples (fields +8, +12, +16, +20). Mansion's
# captured native mask-1 callback retains baseline hits with these modifiers;
# the saved IX native baseline repair includes all three modifier combinations.
# This is deliberately not a general "contents & 1" fallback.
BASELINE_RENDER_MODIFIERS = {
    'detail': (0, 0, 0x08000000, 0),
    'depthPrime': (0, 0, 0x00100000, 0),
}


class Types:
    def __init__(self, probe, reference):
        declarations = {}
        for candidate in probe['named_flag_candidates']:
            for row in candidate['rows']:
                fields = tuple(int(row[f'field_{n}'], 16) for n in (8, 12, 16, 20))
                if row['name'] in declarations and declarations[row['name']] != fields:
                    raise ValueError('BO4 named declarations disagree')
                declarations[row['name']] = fields
        if not CLIP_NAMES <= declarations.keys():
            raise ValueError('Missing BO4 named collision declarations')
        self.declarations = declarations
        self.surface_types = {f[1]: n for n, f in declarations.items()
                              if f[1] and (f[1] & 0x03f00000)==f[1]}
        self.contents = {n: f[2] for n, f in declarations.items()
                         if f[2] and n not in TRAVERSAL and f[1] not in self.surface_types}
        self.surface = {n: f[1] for n, f in declarations.items()
                        if f[1] and f[1] & (f[1]-1) == 0 and not f[1] & 0x3bf00000}
        self.traversal = {f[1]: n for n, f in declarations.items() if n in TRAVERSAL}
        native=json.loads((TOOLS_ROOT / 'black_ops_3/reference/bo3_brush_contents.json').read_text())
        native_bits={r['name']:int(r['contents_mask'],16) for r in native['rows']}
        if (self.contents['bulletClip']|self.contents['missileClip'])!=native_bits['weaponClip'] or self.contents['aiSightClip']!=native_bits['ai_nosight']:
            raise ValueError('Captured BO4 bits disagree with the verified BO3 brush flag recipe')
        self.materials = reference['materials']
        self.by_name = {m['name']: m for m in self.materials}
        self.cache = {}

    @staticmethod
    def unpack(value, names):
        found = {n for n, bit in names.items() if value & bit == bit}
        covered = 0
        for n in found: covered |= names[n]
        return found, value & ~covered

    def choose(self, contents, surfaces):
        key = contents, tuple(sorted(surfaces))
        if key in self.cache: return self.cache[key]
        cn, unknown = self.unpack(contents, self.contents)
        surface_codes = {s & 0x03f00000 for s in surfaces}
        surface_type_names = {self.surface_types[s] for s in surface_codes if s in self.surface_types}
        surface_counts=Counter(self.surface_types[s & 0x03f00000] for s in surfaces
                               if (s & 0x03f00000) in self.surface_types)
        preferred_surface=min(surface_counts,key=lambda n:(-surface_counts[n],n)) if surface_counts else None
        # Glass/car-glass/bulletproof-glass share a contents bit. Their surface
        # enum disambiguates it; a shared bit alone cannot identify all aliases.
        for n in surface_type_names:
            bit=self.declarations[n][2]
            if bit and contents & bit == bit:
                cn.add(n);unknown &= ~bit
        decoded = [self.unpack(s, self.surface) for s in surfaces]
        sn = set.intersection(*(x[0] for x in decoded)) if decoded else set()
        clips = cn & CLIP_NAMES
        brush_flags=[];brush_collision=set()
        if {'bulletClip','missileClip'} <= clips:
            brush_flags.append('weaponClip');brush_collision.update(('bulletClip','missileClip'))
        if 'aiSightClip' in clips:
            brush_flags.append('ai_nosight');brush_collision.add('aiSightClip')
        traversals = {self.traversal.get(s & 0x38000000) for s in surfaces}
        traversal = next(iter(traversals)) if len(traversals) == 1 else None
        family = {'ladder': 'ladder', 'mantleOn': 'mantle_on', 'mantleOver': 'mantle_over',
                  'climbWall': 'wall_climb', 'climbPipe': 'pipe_climb'}.get(traversal)
        if not family:
            for flag, material in [('mount', 'mount'), ('portal', 'portal'), ('sky', 'sky'),
                                   ('noDrop', 'nodrop'), ('caulk', 'caulk_shadow')]:
                if flag in (sn if flag == 'mount' else cn | sn) and material in self.by_name and not clips:
                    family = material; break
        # A glass surface type is not evidence for a glass_clip replacement.
        # Visual geometry needs a proven render-surface/material relationship.
        if not family and not clips and 'noDraw' in sn and ('nonSolid' in sn or 'nonColliding' in cn):
            family = 'skip'
        if family and family in self.by_name:
            candidates = [self.by_name[family]]
        elif clips:
            candidates = [m for m in self.materials if
                (m['name'] in CLIP_TOOLS or
                 ('clip' in m['name'].split('_') and m['properties'].get('surfaceType') in surface_type_names)) and
                m['properties'].get('noDraw') == '1' and
                (m['properties'].get('slick') != '1' or 'slick' in sn)]
        else:
            candidates = []
        if brush_flags:
            candidates += [self.by_name[n] for n in ('caulk_shadow','skip') if n in self.by_name and (n=='skip' or 'weaponClip' in brush_flags)]
        ranked = []
        for m in candidates:
            props = m['properties']; mc = {n for n in CLIP_NAMES if props.get(n) == '1'} | brush_collision
            ms = {n for n in self.surface if props.get(n) == '1'}
            # Collision behavior is primary. Appearance flags cannot justify
            # dropping bullet/AI/player collision to get a closer-looking tool.
            # Preserve movement/solidity flags before material response. For
            # equal collision behavior prefer the captured surface type. Mixed
            # source faces use a deterministic majority, recorded below.
            score = (len(clips-mc), len(mc-clips),
                     len((ms ^ sn) & {'slick','nonSolid'}),
                     int(preferred_surface is not None and props.get('surfaceType')!=preferred_surface),
                     len(ms ^ sn))
            ranked.append((score, len(m['name']), m['name'], mc, ms, m))
        if ranked:
            _, _, name, mc, ms, material = min(ranked, key=lambda x: x[:3])
            added, omitted = sorted(mc-clips), sorted(clips-mc)
            added_s, omitted_s = sorted(ms-sn), sorted(sn-ms)
        else:
            name, added, omitted, added_s, omitted_s = None, [], sorted(clips), [], sorted(sn)
        selected = [next(r for r in ranked if r[2] == name)] if ranked else []
        # Preserve a single tool where exact; compose stock categories only
        # when no single stock tool has the requested category set.
        components = [dict(material=r[2], brush_contents=list(brush_flags),
                           collision_properties=sorted(r[3])) for r in selected]
        if clips and (added or omitted):
            # Stock tools may cover an exact union even when no single tool does.
            # Each component retains the same hull; this is category composition,
            # not a guessed geometry/material identity.
            options=[]
            for ranked_row in ranked:
                properties=ranked_row[3]
                if properties and properties <= clips:
                    options.append((ranked_row[2],frozenset(properties)))
            best={frozenset():()}
            for candidate,properties in sorted(options):
                for covered,names in list(best.items()):
                    union=covered|properties; proposed=names+(candidate,)
                    if union not in best or (len(proposed),proposed)<(len(best[union]),best[union]):
                        best[union]=proposed
            exact=best.get(frozenset(clips))
            if exact:
                components=[dict(material=n,brush_contents=list(brush_flags),
                    collision_properties=sorted({k for k in CLIP_NAMES if self.by_name[n]['properties'].get(k)=='1'}|brush_collision)) for n in exact]
                name=exact[0];added=[];omitted=[]
        for component in components:
            props=self.by_name[component['material']]['properties']
            component['surface_type']=props.get('surfaceType')
            flags={n for n in self.surface if props.get(n)=='1'}
            component['added_surface_properties']=sorted(flags-sn)
            component['omitted_surface_properties']=sorted(sn-flags)
        added_s=sorted({n for c in components for n in c['added_surface_properties']})
        omitted_s=sorted({n for c in components for n in c['omitted_surface_properties']})
        role = ('traversal' if traversal or 'mount' in sn else
                'clips' if clips else 'non_colliding' if 'nonColliding' in cn or 'nonSolid' in sn else 'brushes')
        result = dict(material=name, role=role, brush_contents=brush_flags,
            collision_components=components,
            source_collision_properties=sorted(clips),
            selected_stock_tools=[c['material'] for c in components],
            representation='coincident_stock_tool_union' if len(components)>1 else 'single_hull',
            native_brush_collision_properties=sorted(brush_collision), contents_raw=hex(contents),
            contents_names=sorted(cn), surface_names_common=sorted(sn),
            surface_type_names=sorted(surface_type_names),
            source_surface_type_counts=dict(surface_counts), preferred_surface_type=preferred_surface,
            surface_mapping_status=('NO_NAMED_SOURCE_SURFACE' if preferred_surface is None else
                'MATCHED' if self.by_name.get(name,{}).get('properties',{}).get('surfaceType')==preferred_surface else
                'FALLBACK_COLLISION_PRIORITY'),
            unresolved_surface_type_codes=sorted(hex(s) for s in surface_codes if s and s not in self.surface_types),
            target_surface_type=self.by_name.get(name,{}).get('properties',{}).get('surfaceType'),
            side_surface_raw=[hex(s) for s in sorted(set(surfaces))], traversal=traversal,
            unknown_contents=hex(unknown),
            surface_type_codes=sorted({hex(s & 0x03f00000) for s in surfaces}),
            added_collision_properties=added, omitted_collision_properties=omitted,
            added_surface_properties=added_s, omitted_surface_properties=omitted_s,
            visual_required=name is None,
            fallback=bool(added or omitted),
            fallback_reason=('No exact union of eligible stock tool categories' if added or omitted else None),
            status=('COLLISION_PROPERTIES_MATCH' if not added and not omitted else 'CLOSEST_NAMED_BO3_TOOL') if name else 'REQUIRES_PROVEN_RENDER_MATERIAL',
            scope='Named-property mapping; BO3 compiled behavior and source surface material identity are not asserted')
        self.cache[key] = result
        return result

    def choose_editable(self, contents, surfaces):
        """Keep proven baseline solidity separately from source visual identity.

        Mansion native trace evidence establishes bit 0x1 baseline solids with
        detail/depthPrime modifiers; each modifier requires its measured captured
        declaration. Other bits (glass/water/clip/unknowns) are not promoted.
        caulk_shadow supplies solidity, not original impact or shader response.
        """
        result = self.choose(contents, surfaces)
        modifiers = {name: fields[2] for name, fields in BASELINE_RENDER_MODIFIERS.items()
                     if self.declarations.get(name) == fields}
        modifier_mask = 0
        for bit in modifiers.values():
            modifier_mask |= bit
        if ((contents & ~modifier_mask) != 1 or not result['visual_required'] or
                result['source_collision_properties'] or
                set(result['contents_names']) - set(modifiers) or
                'nonSolid' in result['surface_names_common'] or
                'caulk_shadow' not in self.by_name):
            return result
        props = self.by_name['caulk_shadow']['properties']
        if props.get('nonSolid') == '1' or any(props.get(n) == '1' for n in CLIP_NAMES):
            raise ValueError('Baseline stock tool has incompatible collision properties')
        flags = {n for n in self.surface if props.get(n) == '1'}
        source = set(result['surface_names_common'])
        added, omitted = sorted(flags-source), sorted(source-flags)
        component = dict(material='caulk_shadow', brush_contents=[], collision_properties=[],
            surface_type=props.get('surfaceType'), added_surface_properties=added,
            omitted_surface_properties=omitted)
        return dict(result, material='caulk_shadow', role='baseline_solids', visual_required=False,
            collision_components=[component], selected_stock_tools=['caulk_shadow'],
            target_surface_type=props.get('surfaceType'), added_surface_properties=added,
            omitted_surface_properties=omitted, status='BASELINE_SOLID_ONLY',
            surface_mapping_status='BASELINE_RESPONSE_NOT_PRESERVED',
            original_visual_required=True,
            baseline_contents_bit='0x1',
            baseline_render_modifiers=sorted(name for name, bit in modifiers.items() if contents & bit),
            baseline_modifier_mask=hex(contents & modifier_mask),
            scope='Native bit 0x1 solidity only; proven detail/depthPrime modifiers do not supply target shading or surface response')


def build(root, reference, flag_probe=None, editable=False):
    root = Path(root); probe = json.loads((root/'world_pools_probe.json').read_text())
    supplement=None
    if flag_probe is not None:
        path=Path(flag_probe);supplement=json.loads(path.read_text())
        if not supplement['write_success'] or supplement.get('named_flags_version',0)<3:
            raise ValueError('Supplement requires the complete stable declaration capture')
        # Types rejects any disagreement with original captured declarations.
        probe['named_flag_candidates'] += supplement['named_flag_candidates']
    meta = json.loads((root/'collision_data.json').read_text())
    types = Types(probe, reference)
    t = probe['global_filter_candidate']
    if not t['readback_unchanged']: raise ValueError('Unstable BO4 filter table')
    raw = (root/t['file']).read_bytes()
    if len(raw) != t['bytes']: raise ValueError('Truncated filter capture')
    filters = np.frombuffer(raw, '<u4').reshape(-1, 2)
    side_path = root/meta['brush_sides']['file']
    if hashlib.sha256(side_path.read_bytes()).hexdigest() != meta['sources'][side_path.name]['sha256']:
        raise ValueError('Brush side capture changed')
    sides = np.frombuffer(side_path.read_bytes(), '<u4').reshape(-1, 5)
    rows = []
    for b in meta['brushes']:
        ids = list(b['axial_material_u16'])
        if b['side_count']:
            # Native traces address the low u16; upper bits remain raw evidence.
            ids.extend(int(v) & 0xffff for v in sides[b['side_start']:b['side_start']+b['side_count'], 4])
        if not ids or max(ids) >= len(filters): raise ValueError('Uncaptured side filter index')
        union = int(np.bitwise_or.reduce(filters[ids, 1]))
        if union != int(b['contents_raw'], 16):
            raise ValueError(f"BO4 filter union disagrees with brush {b['index']}")
        chooser = types.choose_editable if editable else types.choose
        choice = chooser(union, list(map(int, filters[ids, 0])))
        rows.append(dict(choice, brush_index=b['index'], filter_indices=ids))
    clip_rows=[r for r in rows if r['role']=='clips']
    result = dict(schema='greyhound-bo4-brush-types-v2', rows=rows,
        mapping_policy='Exact stock tool/category unions where available; remaining tool differences isolated for review. Visual brushes require proven original render materials and never use a generic fallback.',
        collision_summary=dict(source_clip_brushes=len(clip_rows),
            exact_named_properties=sum(not r['added_collision_properties'] and not r['omitted_collision_properties'] for r in clip_rows),
            with_added_properties=sum(bool(r['added_collision_properties']) for r in clip_rows),
            with_omitted_properties=sum(bool(r['omitted_collision_properties']) for r in clip_rows)),
        all_side_contents_unions_verified=True, brushes_checked=len(rows),
        filter_sha256=hashlib.sha256(raw).hexdigest(),
        source_metadata_sha256=hashlib.sha256((root/'collision_data.json').read_bytes()).hexdigest(),
        named_declarations=types.declarations,
        material_counts=dict(Counter(r['material'] for r in rows if r['material'])),
        visual_material_required=sum(r['visual_required'] for r in rows),
        role_counts=dict(Counter(r['role'] for r in rows)),
        unresolved_contents_counts=dict(Counter(r['unknown_contents'] for r in rows)))
    if supplement is not None:
        result['declaration_supplement']=dict(file=str(path.resolve()),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            raw_files={r['file']:hashlib.sha256((path.parent/r['file']).read_bytes()).hexdigest() for r in supplement['named_flag_candidates']})
    (root/'material_assignments.json').write_text(json.dumps(result, separators=(',', ':'))+'\n')
    return result
