"""The minimap of a Cold War MP map in Black Ops 3 (2026-12-02, mp_miami; the user: "the texture is blank and white in Black Ops 3").

How Treyarch's mp_combine does it (the reference in the mod tools):
  * scripts\\mp\\mp_combine.gsc:  #using scripts\\shared\\compass;  ...  compass::setupMiniMap( "compass_map_mp_combine" );
  * texture_assets\\hud.gdt: material compass_map_mp_combine, type 2d_add, colorMap = the minimap picture (i_compass_map_mp_combine_t7),
    colorMap00 noise2 / colorMap01 zebra / colorMap02 compass_map_mp_duga with their scroll values (the HUD's scan look)
  * texture_assets\\images_ui.gdt: the picture: semantic 2d, clamped both ways, no mip maps, no pic-mip, compressed
  * map: two script_origin entities, targetname minimap_corner, on layer 000_Global/minimap_corners: the corners the picture spans
BO3's MP template script has no setupMiniMap line, so a new map shows a blank white minimap.

Cold War keeps the same: the picture i_compass_map_<map> (1920 x 1080 on mp_miami, in no indexed zone of the game files: read from the running
game by every export) and two script_origin minimap_corner entities in the map data (cache entities). Their
rectangle matches the picture's shape (mp_miami 20,224 x 11,376 units = 16:9 = 1920 x 1080).
"""
import json
import re
import shutil
import uuid
from pathlib import Path
from . import trace as _trace

# Treyarch's compass_map_mp_combine (texture_assets\hud.gdt) is type 2d_add. 2d_add (2dd_base.techsetdef) has ONE picture slot, colorMap;
# the other fields of that entry (colorMap00 noise2, colorMap01 zebra, colorMap02 compass_map_mp_duga, cg00..cg09, waterScroll*) are left over
# from another type and not read - zebra and compass_map_mp_duga are not even in the mod tools' GDTs, so copying them broke the link check.
COMBINE = {'materialType': '2d_add'}
# Treyarch's i_compass_map_mp_combine_t7 (texture_assets\images_ui.gdt)
PICTURE = {'clampU': '1', 'clampV': '1', 'compressionMethod': 'compressed', 'coreSemantic': 'Linear4ch', 'imageType': 'Texture', 'mipBase': '1/1',
           'mipMode': 'Average', 'noMipMaps': '1', 'noPicMip': '1', 'semantic': '2d', 'streamable': '1'}


def corners(cache):
    """the two minimap_corner script origins of the Cold War map (cache entities) -> [(x, y, z), (x, y, z)] or []"""
    f = Path(cache) / 'source' / 'entities' / 'entitylist' / 'class_script_origin.json'
    try:
        t = json.loads(f.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return []
    out = []

    def walk(o):
        if isinstance(o, dict):
            if o.get('targetname') == 'minimap_corner' and isinstance(o.get('origin'), list) and len(o['origin']) == 3:
                out.append(tuple(float(v) for v in o['origin']))
                return
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(t)
    return sorted(set(out))


def picture(cache, zone):
    """the minimap picture of the Cold War map, read from the running game by THIS export (2026-12-17: never one an earlier export left)"""
    d = Path(cache) / 'source' / 'minimap'
    want = 'i_compass_map_%s' % zone
    f = d / (want + '.png')
    f.unlink(missing_ok=True)
    try:
        from . import world
        _c, gh = world._mapkit()
        d.mkdir(parents=True, exist_ok=True)
        nf = d / 'names.json'
        nf.write_text(json.dumps([want]), encoding='utf8')
        gh.run(['assets', 'export', '--type', 'image', '--names-file', str(nf), '--bo4-name-database', gh.NAME_DB, '--image-format', 'png', '--export-root', str(d / 'export'), '--json'], timeout=600)
        got = next(iter(sorted((d / 'export').rglob(want + '.png'))), None)
        if got is not None:
            shutil.move(str(got), str(f))
            shutil.rmtree(d / 'export', ignore_errors=True)
            return f, 'read from the running game'
    except Exception as e:          # noqa: BLE001 - said by the caller
        return None, 'the running game could not be asked (%s)' % e
    return None, 'the running game does not hold %s (load the map in Cold War and export again)' % want


@_trace.step('minimap')          # (2026-12-10) timed in the log: a user's step 16 took 4 min with no part timed
def build(final, name, cache, zone, say=print, picture_file=None):
    """the minimap into the package (picture, material, corners) -> map.json entry dict or None (said)"""
    final = Path(final)
    bo3 = final / 'bo3'
    if not name.startswith('mp_'):
        return None          # zombies maps have no minimap in Black Ops 3's HUD
    cs = corners(cache)
    if len(cs) > 2:
        # (2026-12-10, mp_tundra: 4 minimap_corner entities, an outer and an inner rectangle, "MINIMAP NOT MADE") the rectangle that bounds them
        # all (the whole map); which pair Cold War's own HUD uses per mode is in its scripts, not in the map data: said
        xs, ys = [c[0] for c in cs], [c[1] for c in cs]
        say('   minimap: the Cold War map data has %d minimap_corner entities; the rectangle that bounds them all is used: x %.0f .. %.0f, y %.0f .. %.0f '
            '(if the minimap looks offset in game, its own corners are another pair of them)' % (len(cs), min(xs), max(xs), min(ys), max(ys)))
        cs = [(min(xs), min(ys), cs[0][2]), (max(xs), max(ys), cs[-1][2])]
    if len(cs) != 2:
        say('!! MINIMAP NOT MADE: the Cold War map data has %d minimap_corner entities (2 are needed)' % len(cs))
        return None
    # (2026-12-08, mp_kgb uploaded: fatal "Scr_RandomFloatRange parms: 400.000000 -536.000000" at match start) Treyarch's killstreak code
    # (_airsupport.gsc GetRandomMapPoint, used by the Counter-UAV) takes the corner with the smaller x as the one with the smaller y too; Cold War's
    # corners can sit on the other diagonal (KGB -1664 800 / 1664 -1072, Gas Station -4248 2776 / 4136 -1940). The same rectangle on the
    # min / max diagonal: compass.gsc takes either diagonal ("all we know is that corner0 is opposite of corner1"), so the minimap is unchanged.
    cs = [(min(cs[0][0], cs[1][0]), min(cs[0][1], cs[1][1]), cs[0][2]), (max(cs[0][0], cs[1][0]), max(cs[0][1], cs[1][1]), cs[1][2])]
    src, how = (Path(picture_file), 'given') if picture_file else picture(cache, zone)
    if src is None or not Path(src).is_file():
        say('!! MINIMAP NOT MADE: no minimap picture: %s' % how)
        return None
    mat, img = 'compass_map_%s' % name, 'i_compass_map_%s_cw' % name
    rel = Path('texture_assets') / 'cold_war' / name / 'minimap' / (img + '.png')
    (bo3 / rel).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, bo3 / rel)
    # (2026-12-07, mp_kgb: "the scale doesn't seem right ... on the map it says I'm in the bookshelf") BO3's load_shared.gsc sets
    # scr_RequiredMapAspectratio 1: compass.gsc grows the map area to a SQUARE about its middle, so Cold War's 16:9 picture was stretched to it
    # and the marker drifted away from the middle line. The picture is padded to a square, centred, with its own corner colour.
    try:
        from PIL import Image
        im = Image.open(bo3 / rel).convert('RGBA')
        w, h = im.size
        if w != h:
            s = max(w, h)
            sq = Image.new('RGBA', (s, s), im.getpixel((0, 0)))
            sq.paste(im, ((s - w) // 2, (s - h) // 2))
            sq.save(bo3 / rel)
            say('minimap: picture padded from %d x %d to %d x %d (BO3 draws the minimap area square: scr_RequiredMapAspectratio 1)' % (w, h, s, s))
    except Exception as e:          # noqa: BLE001 - said; the minimap still works, drawn stretched
        say('!! minimap: the picture could not be padded to a square (%s): BO3 stretches it and the marker drifts north / south' % e)
    pic = dict(PICTURE, baseImage=str(rel).replace('/', '\\').replace('\\', '\\\\'))
    m = dict(COMBINE, materialCategory='2D', template='material.template', usage='<not in editor>', colorMap=img)
    gdt = ('{\n\t"%s" ( "image.gdf" )\n\t{\n%s\t}\n\t"%s" ( "material.gdf" )\n\t{\n%s\t}\n}\n' % (
        img, ''.join('\t\t"%s" "%s"\n' % kv for kv in sorted(pic.items())), mat, ''.join('\t\t"%s" "%s"\n' % kv for kv in sorted(m.items()))))
    g = bo3 / 'source_data' / 'cold_war' / name / ('%s_minimap.gdt' % name)
    g.parent.mkdir(parents=True, exist_ok=True)
    g.write_bytes(gdt.replace('\n', '\r\n').encode('utf8'))
    # the corners: two script_origin minimap_corner entities in the map's prefab (as mp_combine.map)
    master = bo3 / 'map_source' / '_prefabs' / 'cold_war' / name / ('%s_cold_war.map' % name)
    from .patch import _append
    layer = '000_Global/minimap_corners'
    bodies = ['\n'.join(['guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/minimap_corner/%d' % (name, k))).upper(), 'layer "%s"' % layer,
                         '"classname" "script_origin"', '"origin" "%g %g %g"' % c, '"targetname" "minimap_corner"', '"client_server" "ClientSide"'])
              for k, c in enumerate(cs)]
    added, had = _append(master, bodies, {layer}, say)
    span = (abs(cs[0][0] - cs[1][0]), abs(cs[0][1] - cs[1][1]))
    say('minimap: %s (%s) as %s, the corners of Cold War (%s .. %s, %d x %d units)%s; install.bat adds compass::setupMiniMap to the map\'s script' % (
        Path(src).name, how, mat, cs[0][:2], cs[1][:2], span[0], span[1], '' if added else ' (already placed)'))
    return dict(material=mat, using='#using scripts\\shared\\compass;', call='compass::setupMiniMap( "%s" );' % mat, zone='material,%s' % mat)
