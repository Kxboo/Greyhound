"""Where each rule of the lights / effects / fx props parts comes from, said in every export (report/rules_used.txt and .json).

    cold_war        from Cold War: decoded from the game's own data or measured against its own formulas
    port_choice     zm_silver port choice: a value tuned by eye in game on the user's zm_silver port, learned from it (it can be wrong:
                    the port is a starting point, not the source)
    bo3_workaround  Black Ops 3 workaround: Cold War does it one way, Black Ops 3 cannot, so the nearest thing BO3 can do is written
    tool_rule       tool rule: a fit or a fallback of this tool, not checked in game
Every rule here names its evidence. A rule added to the code without a row here is a rule nobody can review: add the row.
"""
import json
from pathlib import Path

LABELS = {
    'cold_war': 'from Cold War (decoded or measured)',
    'port_choice': 'zm_silver port choice (tuned by eye in game; review it)',
    'bo3_workaround': 'Black Ops 3 workaround (BO3 cannot do what Cold War does)',
    'tool_rule': 'tool rule (a fit or fallback, not checked in game)',
}

R = lambda part, what, label, evidence: dict(part=part, what=what, label=label, evidence=evidence)          # noqa: E731
RULES = [
    # ---- lights
    R('lights', 'position, angles, colour, light type, spot / box flags, state mask, controller id', 'cold_war', 'record offsets equal the live capture on 948 of 948 zm_silver lights (tools/test_lights.py)'),
    R('lights', 'radius, falloffdistance, far_edge, fov_outer, superellipse, roundness, ortho_effect, stops', 'tool_rule', 'fitted to Cold War\'s own falloff formula; zm_silver: median error 0.031, mean 0.117 (the port: 0.031 / 0.126)'),
    R('lights', 'boxed lights as a near-parallel spot (ortho_effect, cut_on)', 'bo3_workaround', 'BO3 has no box light; zm_silver 57 box lights: mean error 0.353 -> 0.296'),
    R('lights', 'rectangle lights as a fitted spot', 'bo3_workaround', 'BO3 has no rectangle light'),
    R('lights', 'cut_on = shadow near plane, shadowmapScale, shadowUpdate, PRIMARY_NOSHADOWMAP, penumbraRadius', 'cold_war', 'record +0x13C, +0x144, +0x14C, +0x130, +0x138; 938 of 938 equal to the port'),
    R('lights', 'cookies and caustics: Cold War\'s own pictures, tiling, scroll, rotation', 'cold_war', '12 of 12 zm_silver cookie pictures pixel-identical to the port'),
    R('lights', 'a quarter-turn cookie rotation made in the picture (cw_<cookie>_r90) instead of def_angle', 'tool_rule', 'same look as the port\'s def_angle 90'),
    R('lights', 'animated lights (effect controllers) as a scrolling cookie of the intensity curve', 'bo3_workaround', 'BO3 cannot animate a placed light; the stock cookie_flicker technique; random patterns differ pixel by pixel, same curves and period'),
    R('lights', 'a light with a flicker cookie of its own AND a controller: both brightness curves multiplied into one scrolling cookie', 'bo3_workaround', 'a BO3 light has one cookie; zm_silver: 27 of 27 lights (cookie_flicker x controller 0x1fdc), 10 s loop, 5 samples per 100 ms controller cycle; not seen in game'),
    R('lights', 'a light with a picture cookie (not a flicker) AND a controller keeps the cookie, loses the animation', 'bo3_workaround', 'a BO3 light has one cookie (none on zm_silver)'),
    R('lights', 'def_scroll written as the scroll rate of Cold War (texture widths per second)', 'tool_rule', 'BO3 describes def_scroll as seconds per width; Treyarch\'s values (caustics 0.1, flicker 0.17 .. 0.8 at def_tile 0.01) only make sense as a rate; NOT checked in game'),
    R('lights', 'cookie offset (+0x1DC) as def_offset, turned with the picture on a half / quarter turn', 'cold_war', 'the live capture\'s CookieTransform.Offset; mp_sm_game_show: 956 chase bulbs differ only by it (2026-11-28); NOT checked in game'),
    R('lights', 'spawnflags = 2 omni / 4 spot + 16 no shadow + 64 falloff', 'tool_rule', 'Treyarch zm_giant + mp_combine: 852 of 852 lights equal that sum of their keys; cod2map reads the keys, Radiant shows the boxes'),
    R('lights', 'OPT-IN CW_LIGHT_LOD=1: distance fade (+0x200 / +0x204, inches) as culling_falloff / culling_cutoff pixels (1080p, 39.3 degrees high)', 'tool_rule', 'BO3 culls by the light\'s radius on screen (Lighting_Parameters.pdf); the field of view BO3 measures with is not known'),
    R('lights', 'animmode loop / animscale 1 on lights with a cookie of their own, def_tile always written', 'port_choice', 'all 91 such lights of the port'),
    R('lights', 'volumetricSampleCount on every light, client_server ClientSide; volumetricIntensityBoost (stops) only when Cold War\'s boost is not 1', 'port_choice', 'the port wrote the boost on all 938 lights; BO3\'s unit and default are not known and Treyarch leaves the key out on 178 of 191 volumetric lights (2026-11-28)'),
    R('lights', 'script groups as BO3 exploders with Cold War\'s own delays and fades, exploderDisabled', 'cold_war', 'the light exploder table; 543 of 543 memberships equal to the port'),
    R('lights', 'Dark Aether groups (name has "dark_aether", not "_off") as lighting states 2 and 3, no exploder keys', 'bo3_workaround', 'keeps BO3 under its exploder trigger limit; the port\'s rule, 376 of 376 lights'),
    R('lights', 'group names: captured, else the hash-checked list (rules/cw_group_names.json), else cw_exploder_<hash>', 'cold_war', 'every listed name hashes to its group (FNV-1a 64)'),
    R('lights', 'cutscene lights kept, dark, in a layer of their own', 'tool_rule', 'the port leaves them out; nothing is dropped for its name'),
    # ---- placed effects
    R('fx', 'position, angles, effect state mask, groups with their delays', 'cold_war', '2,280 of 2,280 matched placements equal to the port on every key'),
    R('fx', 'start delay of each placed effect (record +0x20, ms) as the entity\'s "delay"', 'cold_war',
      'mp_sm_vault 305 placements -29897..0; Treyarch zm_giant + mp_combine 950 of 989 fx entities -29988..-15000 (2026-11-27; was 0 for all, every copy in step)'),
    R('fx', 'Dark Aether effect groups as fxstate2 / fxstate3', 'bo3_workaround', 'as the lights; the port\'s rule'),
    R('fx', 'cutscene and Dark Aether effects the port left out are kept', 'tool_rule', '197 more placements than the port'),
    # ---- effect files
    R('efx', 'elements, curves, flags, spawn, motion (the decoder\'s .efx)', 'cold_war', 'HydraX decoder; 73 of 206 zm_silver files identical to the port, the rest differ in the rows below'),
    R('efx', 'spot cone of lights inside effects = Cold War\'s stored FOV; volumetric samples', 'cold_war', 'lightDefStoredOuterFov / lightDefVolumetricSampleCounts; Cold War plays a FOV curve on some, which BO3 effect lights do not take'),
    R('efx', 'efUseBoundingBox dropped', 'port_choice', 'the port\'s 09-17 fix removed it from every effect existing then (Cold War stores no flag)'),
    R('efx', 'cookies of lights inside effects: def cwfx_<cookie> with the picture, tile, scroll, offset and rotation of Cold War', 'cold_war', 'lightDefCookie* of the effect light; BO3 effect lights take def (229 stock effects); zm_silver 8 lights'),
    R('efx', 'effects only scripts start (loaded with the map, in the zone of its placed effects, placed by nothing): in the package, registered by a generated client script, never played', 'tool_rule', 'zone of the placed effects; a zone of more than 1500 effects (shared by every map) is not taken; not yet compared with the 81 of the zm_silver port'),
    R('efx', 'beams: every setting from Cold War\'s beam record', 'cold_war', '147 of 149 keys equal to the port (the 2 others are asset names)'),
    R('efx', 'beams: breakAngle 180', 'port_choice', 'Cold War stores none'),
    R('efx', 'sounds emptied', 'bo3_workaround', 'Cold War sounds are not brought; the port has none either'),
    # ---- effect materials
    R('fx_materials', 'material type family from the shader set; glow from a colour ramp or a real mask', 'cold_war', '200 of 200 matched materials equal to the port (5 of them by the checked-type table)'),
    R('fx_materials', 'material type of 5 arc / bolt materials set emissive', 'port_choice', 'rules/cw_fx_brightness.json "types"'),
    R('fx_materials', 'mask + colour ramp looked up into one colour picture with alpha', 'bo3_workaround', 'BO3 has no ramp stage'),
    R('fx_materials', 'scaleRGB (brightness) of a material, picture or ramp the port has', 'port_choice', 'rules/cw_fx_brightness.json, learned from the port; no formula of Cold War\'s numbers gives them'),
    R('fx_materials', 'scaleRGB of a material the port does not have: rule for its kind + Cold War\'s stops', 'tool_rule', '114 of 218 right when scored as if never seen'),
    R('fx_materials', 'a material drawn at different Cold War stops: a variant (_s<stops>) for the elements at its highest stops', 'bo3_workaround', 'BO3 puts brightness on the material, Cold War on the element; the split_conflicted rule of the port'),
    R('fx_materials', 'scaleRGB of such a variant (emissive types only): the port\'s value, else base x 2^(its stops above the lowest others drawing it)', 'tool_rule',
      'Cold War adds element stops to the material\'s; the port\'s 5 variants are effect_lit_blend, whose scaleRGB BO3 never reads, so they check nothing (2026-11-27)'),
    R('fx_materials', 'no scaleRGB written on effect types that do not read it (effect_lit_blend*, cloud_lit_blend*, distortion, cloud_emissive_add); no variant for them', 'bo3_workaround',
      'BO3 techsetdefs: scaleRGB reaches the shader only through hdrScale, in the 19 emissive / lensflare effect techsets (2026-11-27)'),
    R('fx_materials', 'zFeather 0 when no element drawing the material feathers', 'cold_war', 'the elements\' own zFeather; 196 of 200 equal to the port'),
    R('fx_materials', 'trail materials: _nocull type, zFeather 0', 'port_choice', 'all 14 trail materials of the port'),
    R('fx_materials', 'distortion strength 0.4 x Cold War\'s', 'port_choice', '3 of 3 of the port'),
    R('fx_materials', 'premulAlpha when the picture is straight alpha', 'tool_rule', 'measured on the picture, the port\'s rule'),
    # ---- fx props
    R('fx_props', 'models, their LODs and the pictures they bind', 'cold_war', '43 of 43 zm_silver fx props'),
    R('fx_props', 'alpha mask baked into the colour picture; emissive picture -> colorMap00 and the glow type', 'bo3_workaround', 'BO3 geometry shaders read no reveal map with emissive'),
    R('fx_props', 'material type from the filled slots', 'tool_rule', '26 of 29 equal to the port'),
    R('fx_props', 'moving Cold War fx shaders (8 shader families) on the cw_fxp_scroll / portal types or stock lit_emissive_scroll', 'port_choice', 'the own shaders of the zm_silver port, translated from the Cold War pixel shaders; shipped in bo3_techsets'),
    R('fx_props', 'their scroll, rotation, zoom, distortion, flicker, tints: every Cold War number on the key of the same parameter', 'cold_war', 'zm_silver: 15 of 15 types and 1,030 of 1,073 keys equal to the port'),
    R('fx_props', 'distortionAmount above 1 clamped to 1 (not the portal types)', 'bo3_workaround', 'the BO3 parameter ranges 0..1'),
]


def write(out, kinds, say=print):
    """report/rules_used.txt + .json for the parts asked; one line per label in the export's own output"""
    parts = {'lights': ('lights',), 'fx': ('fx', 'efx', 'fx_materials', 'fx_props')}
    want = {p for k in kinds for p in parts.get(k, ())}
    rows = [r for r in RULES if r['part'] in want]
    if not rows:
        return None
    rep = Path(out) / 'report'
    rep.mkdir(parents=True, exist_ok=True)
    (rep / 'rules_used.json').write_text(json.dumps(dict(schema='cw-bo3-rule-sources-v1', labels=LABELS, rules=rows), indent=1), encoding='utf8')
    text = ['Where every rule of this export comes from.', '']
    for lab, desc in LABELS.items():
        sel = [r for r in rows if r['label'] == lab]
        if not sel:
            continue
        text += ['%s (%d rules)' % (desc.upper(), len(sel))]
        text += ['    [%s] %s\n          evidence: %s' % (r['part'], r['what'], r['evidence']) for r in sel] + ['']
        say('   rules %-62s %d' % (desc, len(sel)))
    (rep / 'rules_used.txt').write_text('\n'.join(text), encoding='utf8')
    return rep / 'rules_used.txt'
