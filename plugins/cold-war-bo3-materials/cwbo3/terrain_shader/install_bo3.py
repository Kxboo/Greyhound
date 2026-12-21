"""Install the per-pixel Cold War terrain material into a BO3 mod tools tree.

Writes, for one map (all new files; nothing existing is overwritten unless
--replace is given, and then only this map's own cw_terrain files):

* share/raw/shaders_stable{,_toolsgfx}/lib/cw_terrain_*  the translated composition,
  the resource layer and this map's data tables;
* share/raw/shaders_stable{,_toolsgfx}/cw_terrain_<map>.hlsl  the pixel shader;
* share/raw/techsetdefs_stable{,_toolsgfx}/geometry_custom/cw_terrain_<map>.techsetdef;
* texture_assets/superterrain/cw_terrain/<map>/  atlases and control images;
* source_data/superterrain/cw_terrain_<map>.gdt  image entries in exact formats
  and material <map>_terrain (GDT names carry no mc/ prefix; the
  linker strips it before the database lookup).

usage: install_bo3.py RESOURCES_DIR --map zm_silver --bo3 BO3_ROOT --origin -812 57
"""
import argparse
import json
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Texture name -> material image field. color_base/normal_base own colorMap/normalMap
# for their unused declarations (colorMap reuses colour atlas 0); the distortion uses detailMap.
SLOTS = (['cwColour0', 'cwColour1', 'cwNormal0', 'cwNormal1'] + [f'cwScalar{i}' for i in range(5)]
         + [f'cwControl{i}' for i in range(7)])
FIELDS = [f'colorMap{i:02d}' for i in range(16)]
SEMANTICS = {'cwColour': 'diffuseMap', 'cwScalar': 'One Channel'}


def gdt_entry(name, gdf, fields):
    body = ''.join(f'\t\t"{k}" "{v}"\r\n' for k, v in fields.items())
    return f'\t"{name}" ( "{gdf}" )\r\n\t{{\r\n{body}\t}}\r\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('resources', type=Path)
    parser.add_argument('--map', required=True)
    parser.add_argument('--bo3', required=True, type=Path)
    parser.add_argument('--origin', nargs=2, type=float, default=(0.0, 0.0),
                        help='where the terrain prefab is placed in the BO3 map (x y)')
    parser.add_argument('--surface', default='snow')
    parser.add_argument('--replace', action='store_true')
    # (2026-12-09) Cold War's ground lift (its terrain domain shader adds the layers' push to the ground's z), written as depth by the BO3
    # shader. Off by default from noon to about 1:25 pm on 2026-12-09: the tessellated terrain drew the ground as streaks in game on Gas Station (it had been
    # made the default after compile checks only). CWBO3_TERRAIN_LIFT=depth (or --lift depth): the lift as depth from the pixel shader, SEEN WORKING
    # in game on Gas Station 2026-12-09 about 12:55 pm (the user) and THE DEFAULT since about 1:25 pm (the user: test it as the default with
    # Nuketown's full export); it costs frame rate. CWBO3_TERRAIN_LIFT=off (or --no-lift): the flat ground. =tess: BROKEN in game (the domain stage
    # computes garbage heights), a test only. The fade distances are ours (Cold War's were not read): CWBO3_TERRAIN_LIFT_FADE
    # "start end" in units changes them.
    parser.add_argument('--no-lift', action='store_true')
    # (2026-12-10, the user: "update lift for the export, I don't want parallax, how it is in my Nuketown is perfect") baked: the lift picture
    # terrain_lift.py made (--lift-page PNG --lift-square X0 Y0 UNITS), written as depth at the drawn point (no parallax), only in the game
    parser.add_argument('--lift-page', type=Path)
    parser.add_argument('--lift-square', nargs=3, type=float)
    parser.add_argument('--lift', choices=('tess', 'depth', 'off', 'baked'), help='depth (default): the lift written as depth by the pixel shader (seen working in game on '
                        'Gas Station 2026-12-09; costs frame rate); off: the flat ground; tess: Cold War\'s tessellation on BO3\'s hull / domain stages, '
                        'BROKEN in game 2026-12-09, a test only')
    parser.add_argument('--tess-pixels', type=float, help='the screen length of one tessellation segment, pixels of a 1920 x 1080 screen (default 8; ours)')
    parser.add_argument('--lift-fade', nargs=2, type=float)
    # (2026-12-09, about 3 pm) the lift is held between 0 and this many units (0 = no cap; ours, see the shader template)
    parser.add_argument('--lift-cap', type=float)
    args = parser.parse_args(argv)
    bo3, name, res = args.bo3, args.map, args.resources
    manifest = json.loads((res / 'resources.json').read_text(encoding='utf8'))
    if not (bo3 / 'share' / 'raw' / 'shaders_stable').is_dir():
        raise SystemExit('Not a BO3 mod tools root: ' + str(bo3))
    written = []

    def put(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and not args.replace:
            raise SystemExit(f'Refusing to overwrite {path}; pass --replace to update this map\'s files.')
        if isinstance(data, Path):
            shutil.copyfile(data, path)
        else:
            path.write_bytes(data.encode('utf8') if isinstance(data, str) else data)
        written.append(str(path))

    import os
    # (2026-12-09 ~3:50 pm, the user: "terrain lift ... should be defaulted to off. the user should be able to select that option in advanced
    # settings") OFF by default; the export card's Advanced options > Terrain lift: On sets CWBO3_TERRAIN_LIFT=depth
    mode = (args.lift or os.environ.get('CWBO3_TERRAIN_LIFT', '') or 'off').strip().lower()
    mode = 'off' if args.no_lift or mode in ('off', '0', 'no') else {'tess': 'tess', '2': 'tess', 'baked': 'baked'}.get(mode, 'depth')
    if mode == 'baked' and not (args.lift_page and args.lift_page.is_file() and args.lift_square):
        mode = 'off'          # no picture for this material (not the one under the play area, or the bake did not run): the flat ground
    lift = mode != 'off'
    # (2026-12-09 3:15 pm) tried 300 - 900 units: the rise stayed (its cause is the camera-dependent read, not the distance), so back to 1024 - 2048 at 3:25 pm: the user, Gas Station: "the higher the player goes the terrain raises no
    # matter what". The lift is a near-camera effect as Cold War's tessellation is; moving up / away never adds lift. Ours, not read from Cold War.
    fade = args.lift_fade or [float(x) for x in (os.environ.get('CWBO3_TERRAIN_LIFT_FADE') or '1024 2048').replace(',', ' ').split()[:2]]
    tess_pixels = float(args.tess_pixels or os.environ.get('CWBO3_TERRAIN_TESS_PIXELS') or 8)
    # default: NO cap (2026-12-09 3 pm: the lift the user approved in game at 12:55 pm had none; the 2-unit cap is an option, not seen in game)
    cap = args.lift_cap if args.lift_cap is not None else float(os.environ.get('CWBO3_TERRAIN_LIFT_CAP') or 0.0)
    cap = 1.0e6 if cap <= 0 else cap
    shader = (HERE / 'cw_terrain_ps.hlsl.in').read_text(encoding='utf8').replace('@MAP@', name)
    shader = shader.replace('@LIFT@', {'off': '0', 'depth': '1', 'tess': '2', 'baked': '1'}[mode]).replace('@LIFT_FADE@', '%r, %r' % (float(fade[0]), float(fade[1])))
    shader = shader.replace('@LIFT_BAKED@', '1' if mode == 'baked' else '0').replace('@LIFT_PAGE@', '%r, %r, %r, %r' % (
        (float(args.lift_square[0]), float(args.lift_square[1]), 1.0 / float(args.lift_square[2]), 1.0 / float(args.lift_square[2])) if mode == 'baked' else (0.0, 0.0, 0.0, 0.0)))
    shader = shader.replace('@TESS_PIXELS@', repr(tess_pixels)).replace('@LIFT_CAP@', repr(float(cap)))
    print('terrain shader: Cold War\'s ground lift is %s' % (
        {'tess': '!! A TEST SWITCH, NOT PROVEN IN GAME (it drew the ground as streaks on Gas Station, 2026-12-09): ON, by TESSELLATION (BO3\'s hull / domain stages, Cold War\'s factors; one segment every %g pixels of a 1080p screen, at most Cold War\'s '
                 '15 a grid cell)' % tess_pixels,
         'depth': 'ON (asked for: Advanced options > Terrain lift), written as DEPTH by the pixel shader (no geometry moves; Radiant shows the flat ground). Seen working in '
                  'game on Gas Station 2026-12-09; terrain decals can look fainter on the raised ground (their share of the lift is not in yet); it costs frame '
                  'rate (about 124 against 153 fps at one spot there)',
         'baked': 'ON, BAKED (Advanced options > Terrain lift): Cold War\'s lift baked into a picture over the play area, written as DEPTH at the drawn '
                  'point, no parallax; Radiant shows the flat ground',
         'off': 'OFF (the default; Advanced options > Terrain lift: On, or CWBO3_TERRAIN_LIFT=depth, turns it on): the ground meets world meshes and models along straight lines; '
                '=tess is BROKEN in game, a test only'}[mode]
        + ('; it fades out %g - %g units from the eye. NOT read from Cold War, ours: those two distances%s. Switch: CWBO3_TERRAIN_LIFT=tess / depth / off'
           % (fade[0], fade[1], ' and the segment length' if mode == 'tess' else '') if lift else '')
        + ('; held between 0 and %s units (CWBO3_TERRAIN_LIFT_CAP; ours: Cold War\'s own reaches 3 - 8 units in rocky / sandy ground and covers '
           'its props there)' % ('no cap' if cap >= 1.0e6 else '%g' % cap) if lift else '')))
    texture_lines = []
    if mode == 'baked':
        texture_lines.append('Texture( "cwLiftPage" )\n{\n    image = Image( <causticMap> )\n    semantic = "2d"\n}')
    # An image's semantic must equal its Texture's, and the semantic picks the
    # format family (deffiles/image.awi): colour atlases are diffuseMap (sRGB
    # decoded in hardware, as the bake's BC1-sRGB sources), scalar atlases
    # One Channel (Linear1ch, BC4 like the bake's), the rest 2d (Linear4ch, BC7).
    for slot, field in zip(SLOTS, FIELDS):
        semantic = SEMANTICS.get(slot.rstrip('0123456789'), '2d')
        texture_lines.append(f'Texture( "{slot}" )\n{{\n    image = Image( <{field}> )\n    semantic = "{semantic}"\n}}')
    texture_lines.append('Texture( "cwDistortion" )\n{\n    image = Image( <detailMap> )\n    semantic = "2d"\n}')
    techset = (HERE / 'cw_terrain.techsetdef.in').read_text(encoding='utf8').replace('@MAP@', name)
    techset = techset.replace('@TEXTURES@', '\n'.join(texture_lines))
    # (2026-12-09) the gbuffer pass: plain, or through BO3's tessellation stages (the syntax of lit_tess by Noot_1337, itself from Treyarch's
    # effect_base.techsetdef). Radiant / APE (TOOLSGFX) keep the plain vertex shader.
    source = 'cw_terrain_%s.hlsl' % name
    if mode == 'tess':
        stages = ('LocalShader( "ls_cw_terrain" )\n{\n#if TOOLSGFX == "1"\n    vertexDecl = "generic"\n#endif\n    source = "%s"\n    primitiveType = "patch"\n}\n'
                  'HullShader( "hs_cw_terrain" )\n{\n    source = "%s"\n}\nDomainShader( "ds_cw_terrain" )\n{\n    source = "%s"\n}\n' % (source, source, source))
        gbuffer = ('#if TOOLSGFX == "1"\n    vs = VertexShader() : "vs_generic"\n    {\n        source = "%s"\n    }\n#else\n'
                   '    ls = LocalShader() : "ls_cw_terrain" {}\n    hs = HullShader() : "hs_cw_terrain" {}\n    ds = DomainShader() : "ds_cw_terrain" {}\n#endif\n'
                   '    ps = PixelShader() : "ps_generic"\n    {\n        source = "%s"\n    }' % (source, source))
    else:
        stages = ''
        gbuffer = '    source = "%s"\n    vs = "vs_generic"\n    ps = "ps_generic"' % source
    techset = techset.replace('@TESS_STAGES@', stages).replace('@GBUFFER_SHADERS@', gbuffer)
    for variant in ('', '_toolsgfx'):
        shaders = bo3 / 'share' / 'raw' / f'shaders_stable{variant}'
        # The linker only opens includes under lib/ with a .hlsl or .h extension.
        put(shaders / 'lib' / 'cw_terrain_composition.hlsl', HERE / 'cw_terrain_composition.hlsli')
        put(shaders / 'lib' / 'cw_terrain_resources.hlsl', HERE / 'cw_terrain_resources.hlsli')
        put(shaders / 'lib' / f'cw_terrain_{name}_data.hlsl', res / 'cw_terrain_data.hlsli')
        put(shaders / f'cw_terrain_{name}.hlsl', shader)
        put(bo3 / 'share' / 'raw' / f'techsetdefs_stable{variant}' / 'geometry_custom' / f'cw_terrain_{name}.techsetdef', techset)

    textures = bo3 / 'texture_assets' / 'superterrain' / 'cw_terrain' / name
    relative = f'texture_assets\\\\superterrain\\\\cw_terrain\\\\{name}\\\\'
    images = {}
    # (semantic, compressionMethod, colorSRGB, noMipMaps). Each kind gets the bake's
    # own block format: colour BC7_SRGB, normal BC7 ('compressed' on Linear4ch;
    # 'compressed high color' exists only for sRGB semantics), scalar BC4
    # ('compressed' on Linear1ch). Control data stays uncompressed: Loads are byte-exact.
    formats = {'colour': ('diffuseMap', 'compressed high color', '1', '0'),
               'normal': ('2d', 'compressed', '0', '0'),
               'scalar': ('One Channel', 'compressed', '0', '0')}
    slot_images = {}
    for atlas in manifest['atlases']:
        image = f'cw_terrain_{name}_{atlas["kind"]}{atlas["index"]}'
        put(textures / atlas['file'], res / atlas['file'])
        images[image] = (atlas['file'], *formats[atlas['kind']])
        slot = {'colour': 'cwColour', 'normal': 'cwNormal', 'scalar': 'cwScalar'}[atlas['kind']] + str(atlas['index'])
        slot_images[slot] = image
    for control in manifest['controls']:
        image = f'cw_terrain_{name}_control{control["slot"]}'
        put(textures / control['file'], res / control['file'])
        images[image] = (control['file'], '2d', 'uncompressed', '0', '1')
        slot_images[f'cwControl{control["slot"]}'] = image
    distortion = manifest['distortion']
    put(textures / distortion['file'], res / distortion['file'])
    images[f'cw_terrain_{name}_distortion'] = (distortion['file'], '2d', 'uncompressed', '0', '0')

    if mode == 'baked':          # the lift picture: a texture of the set like the atlases; every copy of the material (surface types) names it too
        put(textures / f'{name}_cw_liftpage.png', args.lift_page)
        images[f'cw_terrain_{name}_liftpage'] = (f'{name}_cw_liftpage.png', '2d', 'compressed', '0', '0')
    entries = []
    for image, (file, semantic, compression, srgb, nomips) in images.items():
        # Atlases stream from the xpak like any map texture: kept in the fastfile,
        # ~600 MB of uncompressed 4096s crash the game while zm_silver.ff loads.
        # Control images are small and read with exact Loads, so they stay resident.
        streamable = '0' if '_control' in image else '1'
        entries.append(gdt_entry(image, 'image.gdf', {
            'baseImage': relative + file, 'semantic': semantic,
            'compressionMethod': compression, 'colorSRGB': srgb, 'imageType': 'Texture', 'type': 'image',
            'noMipMaps': nomips, 'noPicMip': '1', 'streamable': streamable}))
    material = {'materialCategory': 'Geometry Custom', 'materialType': f'cw_terrain_{name}',
                'template': 'material.template', 'usage': 'terrain', 'surfaceType': args.surface,
                'cg00_x': repr(args.origin[0]), 'cg00_y': repr(args.origin[1]),
                'colorMap': f'cw_terrain_{name}_colour0', 'detailMap': f'cw_terrain_{name}_distortion'}
    if mode == 'baked':
        material['causticMap'] = f'cw_terrain_{name}_liftpage'
    for slot, field in zip(SLOTS, FIELDS):
        # Unused slots still need a real image of the slot's semantic: reuse one of
        # the same kind, else the first control image (2d).
        kind = slot.rstrip('0123456789')
        same = [image for s, image in slot_images.items() if s.startswith(kind)]
        material[field] = slot_images.get(slot, same[0] if same else slot_images['cwControl0'])
    entries.append(gdt_entry(f'{name}_terrain', 'material.gdf', material))
    put(bo3 / 'source_data' / 'superterrain' / f'cw_terrain_{name}.gdt', '{\r\n' + ''.join(entries) + '}\r\n')
    report = {'schema': 'superterrain-cw-terrain-install-v1', 'map': name, 'material': f'{name}_terrain', 'ground_lift': mode, 'ground_lift_fade': fade, 'tessellation_pixels': tess_pixels,
              'techset': f'cw_terrain_{name}', 'origin': list(args.origin), 'files': written}
    (res / f'install_{name}.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf8')
    print(json.dumps({k: v for k, v in report.items() if k != 'files'} | {'files': len(written)}))


if __name__ == '__main__':
    main()
