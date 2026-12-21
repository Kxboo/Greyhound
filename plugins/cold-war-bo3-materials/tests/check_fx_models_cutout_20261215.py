"""(2026-12-15, the user on mp_drive: "this tumble weed type fx or something is wrong fix it universal" - a dark solid blob) fxmodels:
a Cold War built-in name ($reveal ...) never goes into a BO3 slot; a two-sided Cold War techset (rules/cw_techset_cull.json) whose colour
picture's alpha has a shape is a cut-out on BO3's two-sided alpha-test type; other two-sided shaders get their two-sided twin; Cold War's
colorTint is carried; patch step 'fx_models' (refresh_materials) replaces only the material entries of the GDT, in place, line endings kept.
Synthetic effect models only (no game files)."""
import json
import sys
import tempfile
from pathlib import Path

PLUG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUG))
from PIL import Image  # noqa: E402
from cwbo3 import convert, fxmodels  # noqa: E402

bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


cull = convert._cull_table()
TWO = 'techset_23b74ba460122b75'          # the tumbleweed's foliage-card shader: two-sided in Cold War's table
ONE = 'techset_' + next(k for k, v in sorted(cull.items()) if v == 1)
ok(cull.get('3b74ba460122b75') == 0, 'Cold War\'s table: the foliage-card shader is two-sided')


def model(eff, tok, mat, techset, alpha):
    d = eff / 'models' / tok
    (d / '_mat_info').mkdir(parents=True)
    (d / '_images' / mat).mkdir(parents=True)
    (d / (tok + '.xmodel_bin')).write_bytes(b'*LZ4*\0\0\0\0')
    im = Image.new('RGBA' if alpha else 'RGB', (8, 8), (90, 60, 30, 255) if alpha else (90, 60, 30))
    if alpha:
        for x in range(8):
            for y in range(4):
                im.putpixel((x, y), (90, 60, 30, 0))
    im.save(d / '_images' / mat / 'branch_c.png')
    Image.new('RGB', (8, 8), (128, 128, 255)).save(d / '_images' / mat / 'branch_n.png')
    (d / '_mat_info' / (mat + '.txt')).write_text('Name: %s\n\nTechset: %s\n\nsemantic,image_name\naoMap,$occlusion\ntintMask,$reveal\n'
                                                   'normalMap,branch_n\ncolorMap,branch_c\nspecColorMapThick,$reveal\nglossMap,$white_gloss\n\n'
                                                   'name,type,x,y,z,w\ncolorTint,float3,1,0.882460177,0.775822937,0\n' % (mat, techset), encoding='utf8')


with tempfile.TemporaryDirectory() as td:
    eff, out = Path(td) / 'fx_effects', Path(td) / 'out'
    model(eff, 'xmodel_1', 'xmaterial_cut', TWO, True)
    model(eff, 'xmodel_2', 'xmaterial_culled', ONE, True)
    model(eff, 'xmodel_3', 'xmaterial_solid2', TWO, False)
    (eff / 'models.json').write_text(json.dumps({'xmodel_1': 'a', 'xmodel_2': 'b', 'xmodel_3': 'c'}), encoding='utf8')
    c = fxmodels.Models(eff, out, 'mp_test')
    for t in ('xmodel_1', 'xmodel_2', 'xmodel_3'):
        c.model(t, t)
    cut, culled, solid = c.materials['cw_fxm_xmaterial_cut'], c.materials['cw_fxm_xmaterial_culled'], c.materials['cw_fxm_xmaterial_solid2']
    ok(cut['materialType'] == 'lit_alphatest_nocull_plus' and cut.get('doubleSidedLighting') == '1', 'two-sided + alpha shape -> lit_alphatest_nocull_plus, doubleSidedLighting (%s)' % cut['materialType'])
    ok(not any(str(v).startswith('$') for k, v in cut.items() if k != 'normalMap'), 'no Cold War built-in name ($reveal, $occlusion, $white_gloss) in any slot')
    ok(cut['colorTint'].startswith('1 0.94'), 'Cold War\'s colorTint carried, as sRGB (%s)' % cut['colorTint'])
    ok(culled['materialType'] == 'lit_plus' and 'doubleSidedLighting' not in culled, 'a culled shader with the same picture stays opaque one-sided (%s)' % culled['materialType'])
    ok(solid['materialType'] == 'lit_nocull_plus', 'two-sided without an alpha shape -> the two-sided twin, not a cut-out (%s)' % solid['materialType'])
    ok(c.records['cw_fxm_xmaterial_cut']['cut_out'] is True and c.records['cw_fxm_xmaterial_cut']['two_sided'] is True, 'the record says cut-out + two-sided')
    # refresh in place: an old GDT (the broken entry, CRLF) gets the material made again, nothing else changes
    root = Path(td) / 'bo3'
    g = root / 'source_data' / 'cold_war' / 'mp_test' / 'mp_test_cw_fx_models.gdt'
    g.parent.mkdir(parents=True)
    img = '\t"%s" ( "image.gdf" )\r\n\t{\r\n\t\t"semantic" "diffuseMap"\r\n\t}\r\n'
    old = ('{\r\n' + img % 'cw_fxm_branch_c_diffusemap' + img % 'cw_fxm_branch_n_normalmap' +
           '\t"cw_fxm_xmaterial_cut" ( "material.gdf" )\r\n\t{\r\n\t\t"colorMap" "cw_fxm_branch_c_diffusemap"\r\n\t\t"materialType" "lit_advanced"\r\n'
           '\t\t"specColorMap" "$reveal"\r\n\t}\r\n\t"cw_fxm_1" ( "xmodel.gdf" )\r\n\t{\r\n\t\t"filename" "x"\r\n\t}\r\n}\r\n')
    g.write_bytes(old.encode('utf8'))
    rep = fxmodels.refresh_materials(root, 'mp_test', eff, say=lambda *a: None, backup=Path(td) / 'bk')
    new = g.read_bytes().decode('utf8')
    ok(rep['changed'] == {'lit_advanced -> lit_alphatest_nocull_plus': 1}, 'refresh: the broken entry made again (%s)' % rep['changed'])
    ok('$reveal' not in new and '"lit_alphatest_nocull_plus"' in new and '"cw_fxm_1" ( "xmodel.gdf" )' in new and new.count('image.gdf') == 2, 'only the material entry changed')
    ok(new.count('\n') == new.count('\r\n'), 'line endings kept (CRLF)')
    ok((Path(td) / 'bk' / 'source_data' / 'cold_war' / 'mp_test' / 'mp_test_cw_fx_models.gdt').read_bytes() == old.encode('utf8'), 'the old GDT saved in the backup folder')
    rep2 = fxmodels.refresh_materials(root, 'mp_test', eff, say=lambda *a: None)
    ok(not rep2['changed'] and rep2['same'] == 1 and g.read_bytes().decode('utf8') == new, 'second run: nothing changes')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
