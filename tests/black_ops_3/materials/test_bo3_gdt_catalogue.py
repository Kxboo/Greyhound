"""Synthetic catalogue tests; all fixtures live in pytest's configured D: root."""
import importlib.util
from pathlib import Path
import sqlite3

import pytest

MODULE = Path(__file__).resolve().parents[3] / 'tools/black_ops_3/materials/bo3_gdt_catalogue.py'
spec = importlib.util.spec_from_file_location('bo3_gdt_catalogue', MODULE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
Bo3Catalogue = module.Bo3Catalogue


# Literal tables/branch syntax from installed BO3 deffiles/image.awi. This
# deliberately retains its lowercase "emblem" condition rather than repairing
# the source's case mismatch against the "Emblem" semantic enum.
IMAGE_AWI = '''
string semanticStr = Asset.GetEntryValue("semantic");
string semantics = "2d|diffuseMap|effectMap|normalMap|LutTpage|Emblem|HDR|Eye Caustic|Custom";
string compMethodSRGB = "Best color compression{compressed high color}|Better alpha compression{compressed low color}|Low quality color compression with no Alpha{compressed no alpha}|Uncompressed{uncompressed}";
string compMethodDefault = "compressed{compressed}|uncompressed{uncompressed}";
string compMethodUncompressed = "uncompressed{uncompressed}";
string compMethodHDR = "compressed|shared exponent|uncompressed";
string compMethodCustom = "R8|R16|BC7|BC7_SRGB";
string compressionMethodStr = compMethodDefault;
if ((semanticStr == "diffuseMap") || (semanticStr == "effectMap"))
    compressionMethodStr = compMethodSRGB;
else if ((semanticStr == "LutTpage") || (semanticStr == "emblem"))
    compressionMethodStr = compMethodUncompressed;
else if ((semanticStr == "HDR") || (semanticStr == "Eye Caustic"))
    compressionMethodStr = compMethodHDR;
else if (semanticStr == "Custom")
    compressionMethodStr = compMethodCustom;
Asset.AddEntry_Combo("compressionMethod", compressionMethodStr).SetTitle("Compression:");
'''


@pytest.fixture
def fixture_db(tmp_path):
    (tmp_path / 'gdtdb').mkdir()
    (tmp_path / 'deffiles').mkdir()
    (tmp_path / 'deffiles/image.awi').write_text(IMAGE_AWI)
    db = sqlite3.connect(tmp_path / 'gdtdb/gdt.db')
    db.executescript('''
      CREATE TABLE _gdf(PK_id INTEGER PRIMARY KEY, name TEXT);
      INSERT INTO _gdf VALUES(1,'material'),(2,'image');
      CREATE TABLE _gdt(PK_id INTEGER PRIMARY KEY, name TEXT);
      CREATE TABLE _entity(PK_id INTEGER PRIMARY KEY, name TEXT, FK_gdf INT,
        FK_gdt INT, FK_parent_id INT, _gdt_linenum INT);
      CREATE INDEX entity_name ON _entity(name, FK_gdf);
      CREATE TABLE _meta(_name TEXT, _key TEXT, _type TEXT, _default TEXT,
        _enums TEXT, _min TEXT, _max TEXT, _index INT);
      INSERT INTO _meta VALUES
        ('material','surfaceType','enum','default','default|glass|water','','',-1),
        ('material','colorTint','color','1 1 1 1','','','',-1),
        ('image','baseImage','string','','','','',-1),
        ('image','semantic','enum','2d','2d|normalMap|diffuseMap|effectMap|LutTpage|Emblem|HDR|Eye Caustic|Custom','','',-1),
        ('image','coreSemantic','string','Linear4ch','','','',-1),
        ('image','streamable','bool','0','','','',-1),
        ('image','compressionMethod','string','compressed','','','',-1);
      CREATE TABLE material(PK_id INTEGER, surfaceType TEXT, colorTint TEXT);
      CREATE TABLE image(PK_id INTEGER, baseImage TEXT, semantic TEXT);
    ''')
    counter = [0]

    def add(name, kind, body, parent=None, path=None, indexed=None):
        counter[0] += 1
        n = counter[0]
        path = path or ('asset%d.gdt' % n)
        (tmp_path / path).write_text('{"' + name + '" ' +
            ('["' + parent + '"]' if parent else '("' + kind + '.gdf")') +
            ' {' + body + '}}', encoding='utf-8')
        db.execute('INSERT INTO _gdt VALUES(?,?)', (n, path))
        db.execute('INSERT INTO _entity VALUES(?,?,?,?,?,?)', (n, name, 1 if kind == 'material' else 2, n,
            parent and db.execute('SELECT PK_id FROM _entity WHERE name=?', (parent,)).fetchone()[0], 100))
        fields = indexed if indexed is not None else dict(__import__('re').findall(r'"([^"]*)"\s*"([^"]*)"', body))
        if kind == 'material':
            db.execute('INSERT INTO material(PK_id,surfaceType,colorTint) VALUES(?,?,?)', (n, fields.get('surfaceType', 'default'), fields.get('colorTint', '1 1 1 1')))
        else:
            db.execute('INSERT INTO image(PK_id,baseImage,semantic) VALUES(?,?,?)', (n, fields.get('baseImage', ''), fields.get('semantic', '2d')))
        db.commit()
        return n

    yield tmp_path, db, add
    db.close()


def codes(record):
    return {i['code'] for i in record['issues']}


def test_exact_full_name_and_type_defaults_and_image_source(fixture_db):
    root, db, add = fixture_db
    add('folder/shared', 'material', '"surfaceType" "water"')
    add('folder/shared', 'image', '"baseImage" "images/a.png" "semantic" "normalMap"')
    with Bo3Catalogue(root) as c:
        material, = c.lookup('material', 'folder/shared')
        image, = c.lookup('image', 'folder/shared')
        assert material['name'] == 'folder/shared'
        assert c.lookup('material', 'shared') == []
        assert material['effective_fields']['colorTint'] == '1 1 1 1'
        assert 'colorTint' not in material['own_fields']
        assert image['effective_fields']['streamable'] == '0'
        assert image['source_file'] == str(root / 'images/a.png')
        assert not material['issues'] and not image['issues']
        assert image['provenance']['line'] == 1
        assert image['provenance']['indexed_line'] == 100
        material['effective_fields']['colorTint'] = 'mutated'
        assert c.lookup('material', 'folder/shared')[0]['effective_fields']['colorTint'] == '1 1 1 1'


def test_duplicate_definitions_are_never_selected(fixture_db):
    root, db, add = fixture_db
    add('same', 'material', '"surfaceType" "glass"')
    add('same', 'material', '"surfaceType" "water"')
    with Bo3Catalogue(root) as c:
        rows = c.lookup('material', 'same')
        assert len(rows) == 2
        assert {r['effective_fields']['surfaceType'] for r in rows} == {'glass', 'water'}
        assert all(r['ambiguous'] and 'duplicate_definitions' in codes(r) for r in rows)


def test_inheritance_and_ambiguous_parent(fixture_db):
    root, db, add = fixture_db
    add('base', 'material', '"surfaceType" "glass" "colorTint" "0 0 0 1"')
    add('child', 'material', '"surfaceType" "water"', parent='base', indexed={'surfaceType': 'water', 'colorTint': '0 0 0 1'})
    with Bo3Catalogue(root) as c:
        child, = c.lookup('material', 'child')
        assert child['effective_fields'] == {'surfaceType': 'water', 'colorTint': '0 0 0 1'}
        assert not child['issues']
        assert child['provenance']['parent_chain'][0]['name'] == 'base'
    add('base', 'material', '"surfaceType" "water"')
    with Bo3Catalogue(root) as c:
        assert 'ambiguous_parent' in codes(c.lookup('material', 'child')[0])


def test_cycles_missing_parent_and_cache_do_not_hide_issues(fixture_db):
    root, db, add = fixture_db
    a = add('a', 'material', '')
    b = add('b', 'material', '', parent='a')
    (root / 'asset1.gdt').write_text('{"a" ["b"] {}}')
    db.execute('UPDATE _entity SET FK_parent_id=? WHERE PK_id=?', (b, a))
    db.commit()
    with Bo3Catalogue(root) as c:
        assert 'parent_cycle' in codes(c.lookup('material', 'a')[0])
        assert 'parent_cycle' in codes(c.lookup('material', 'b')[0])
    (root / 'asset1.gdt').write_text('{"a" ["missing"] {}}')
    with Bo3Catalogue(root) as c:
        assert 'missing_parent' in codes(c.lookup('material', 'a')[0])


def test_stale_source_missing_file_and_changed_value(fixture_db):
    root, db, add = fixture_db
    add('stale', 'material', '"surfaceType" "water"', indexed={'surfaceType': 'glass'})
    with Bo3Catalogue(root) as c:
        row, = c.lookup('material', 'stale')
        assert row['effective_fields']['surfaceType'] == 'water'
        assert 'stale_index_value' in codes(row)
    (root / 'asset1.gdt').write_text('{"other" ("material.gdf") {}}')
    with Bo3Catalogue(root) as c:
        assert 'stale_index_missing_definition' in codes(c.lookup('material', 'stale')[0])
    (root / 'asset1.gdt').unlink()
    with Bo3Catalogue(root) as c:
        assert 'source_unavailable' in codes(c.lookup('material', 'stale')[0])


def test_removed_authored_value_is_stale_and_partial_schema_is_explicit(fixture_db):
    root, db, add = fixture_db
    add('stale', 'material', '', indexed={'surfaceType': 'glass'})
    with Bo3Catalogue(root) as c:
        row, = c.lookup('material', 'stale')
        assert row['effective_fields']['surfaceType'] == 'default'
        assert 'stale_index_value' in codes(row)
    db.execute("DELETE FROM _meta WHERE _key='surfaceType'")
    db.commit()
    with Bo3Catalogue(root) as c:
        assert 'partial_schema' in codes(c.lookup('material', 'stale')[0])


def test_same_file_duplicate_blocks_and_unknown_fields(fixture_db):
    root, db, add = fixture_db
    add('same', 'material', '"surfaceType" "water"')
    path = root / 'asset1.gdt'
    path.write_text(path.read_text()[:-1] + '"same" ("material.gdf") {"unknown" "x"}}')
    with Bo3Catalogue(root) as c:
        rows = c.lookup('material', 'same')
        assert len(rows) == 2 and all(r['ambiguous'] for r in rows)
        assert 'unknown_field' in codes(rows[1])


def test_validation_schema_missing_database_and_partial_awi(tmp_path):
    (tmp_path / 'deffiles').mkdir()
    (tmp_path / 'deffiles/image.awi').write_text('Asset.AddEntry_CheckBox("streamable", false);')
    with Bo3Catalogue(tmp_path) as c:
        assert c.issues[0]['code'] == 'database_missing'
        assert c.lookup('image', 'anything') == []
        assert c.field_schema('image')['streamable']['default'] == '0'
        assert {'partial_schema', 'invalid_bool'} <= {i['code'] for i in c.validate_fields('image', {'streamable': '2'})}
    with pytest.raises(RuntimeError):
        c.lookup('image', 'anything')


def test_validation_rejects_enum_vector_unknown_and_nan(fixture_db):
    root, db, add = fixture_db
    with Bo3Catalogue(root) as c:
        issues = c.validate_fields('material', {'surfaceType': 'oops', 'colorTint': 'nan 1 1 1', 'unknown': 'x'})
        assert {i['code'] for i in issues} == {'invalid_enum', 'invalid_value', 'unknown_field'}


def test_connection_is_read_only_even_with_parser_workaround(fixture_db):
    root, db, add = fixture_db
    add('m', 'material', '')
    before = (root / 'gdtdb/gdt.db').read_bytes()
    with Bo3Catalogue(root) as c:
        for sql in ('DELETE FROM _entity', 'PRAGMA query_only=OFF',
                    "UPDATE sqlite_master SET sql=''", "ATTACH DATABASE ':memory:' AS writeable"):
            with pytest.raises(sqlite3.DatabaseError):
                c._db.execute(sql)
        assert len(c.lookup('material', 'm')) == 1
    assert (root / 'gdtdb/gdt.db').read_bytes() == before


def test_snapshot_is_stable_in_wal_mode(fixture_db):
    root, db, add = fixture_db
    db.execute('PRAGMA journal_mode=WAL')
    add('before', 'material', '')
    with Bo3Catalogue(root) as c:
        add('after', 'material', '')
        assert c.lookup('material', 'after') == []
    with Bo3Catalogue(root) as c:
        assert len(c.lookup('material', 'after')) == 1


def test_unrelated_overwide_table_does_not_break_catalogue(fixture_db):
    root, db, add = fixture_db
    add('m', 'material', '"surfaceType" "water"')
    # Reproduce a schema authored by a SQLite build with a larger column limit.
    # Only the disposable fixture writer touches sqlite_schema.
    columns = ','.join('c%d TEXT' % n for n in range(2500))
    db.execute('PRAGMA writable_schema=ON')
    db.execute("INSERT INTO sqlite_schema(type,name,tbl_name,rootpage,sql) VALUES('table','scriptbundle','scriptbundle',0,?)",
               ('CREATE TABLE scriptbundle(' + columns + ')',))
    db.commit()
    with Bo3Catalogue(root) as c:
        assert not c.issues
        row, = c.lookup('material', 'm')
        assert row['effective_fields']['surfaceType'] == 'water'
        assert not row['issues']


def test_parser_comments_escapes_and_duplicate_fields():
    rows = module._parse(r'''{ // ignore "bad"
        "full/name" ("image.gdf") { /* ignore { } */
          "baseImage" "images\\foo.png" "x" "a\"b" "x" "last"
        }}''')
    assert rows[0]['own_fields']['baseImage'] == 'images\\foo.png'
    assert rows[0]['issues'][0]['code'] == 'duplicate_field'


def test_public_parser_json_escapes_and_malformed_input(tmp_path):
    path = tmp_path / 'staged.gdt'
    path.write_text(r'''{"image/\u2603" ("image.gdf") {"baseImage" "D:/stage/a.png" "description" "quote\" newline\n"}}''')
    row, = module.parse_gdt(path)
    assert row['name'] == 'image/\u2603'
    assert row['type'] == row['asset_type'] == 'image'
    assert row['parent'] is None
    assert row['own_fields']['description'] == 'quote" newline\n'
    for text in ('{} garbage', '{"x" ("image.gdf") {"a"}}', '{"x" ("image.gdf") {',
                 '{"x" ("image.gdf") {"a" "unterminated } }'):
        path.write_text(text)
        with pytest.raises(ValueError):
            module.parse_gdt(path)


@pytest.mark.parametrize('body,expected', [
    (r'C:\new\test.png', r'C:\new\test.png'),
    (r'C:\\new\\test.png', r'C:\new\test.png'),
    (r'..\new\test.png', r'..\new\test.png'),
    (r'images\new\test.png', r'images\new\test.png'),
    (r'C:\new\quoted\"name.png', 'C:\\new\\quoted"name.png'),
    (r'D:/stage/\u2603.png', 'D:/stage/\u2603.png'),
])
def test_windows_path_separators_are_not_json_control_characters(tmp_path, body, expected):
    path = tmp_path / 'paths.gdt'
    path.write_text('{"i" ("image.gdf") {"baseImage" "' + body + '"}}')
    row, = module.parse_gdt(path)
    assert row['own_fields']['baseImage'] == expected
    assert '\n' not in row['own_fields']['baseImage']
    assert '\t' not in row['own_fields']['baseImage']


@pytest.mark.parametrize('reference,relative_target', [
    ('../_custom/new/test.png', '_custom/new/test.png'),
    (r'..\_custom\new\test.png', '_custom/new/test.png'),
    ('_custom/new/test.png', '_custom/new/test.png'),
])
def test_image_parent_relative_paths_originate_in_bin(fixture_db, reference, relative_target):
    root, db, add = fixture_db
    add('i', 'image', '"baseImage" "' + reference + '"', indexed={'baseImage': reference})
    with Bo3Catalogue(root) as c:
        row, = c.lookup('image', 'i')
        assert row['effective_fields']['baseImage'] == reference
        assert row['source_file'] == str((root / relative_target).resolve())
        assert not row['issues']


@pytest.mark.parametrize('indexed', [
    r'model_export\\_midgetblaster\\props\\p7_common\\_images\\glass.png',
    'model_export//_midgetblaster/props//p7_common/_images/glass.png',
])
def test_indexed_image_separator_escaping_is_not_stale(fixture_db, indexed):
    root, db, add = fixture_db
    current = r'model_export\_midgetblaster\props\p7_common\_images\glass.png'
    import json
    add('i', 'image', '"baseImage" ' + json.dumps(current), indexed={'baseImage': indexed})
    with Bo3Catalogue(root) as c:
        row, = c.lookup('image', 'i')
        assert not row['issues']
        assert row['own_fields']['baseImage'] == current
        assert row['effective_fields']['baseImage'] == current
        assert row['source_file'] == str(root / 'model_export/_midgetblaster/props/p7_common/_images/glass.png')


@pytest.mark.parametrize('indexed', ['images/other.png', 'Images/glass.png', 'images/../images/glass.png'])
def test_path_comparison_retains_actual_path_changes(fixture_db, indexed):
    root, db, add = fixture_db
    add('i', 'image', '"baseImage" "images/glass.png"', indexed={'baseImage': indexed})
    with Bo3Catalogue(root) as c:
        assert 'stale_index_value' in codes(c.lookup('image', 'i')[0])


def test_filename_comparison_folds_only_separator_runs(fixture_db):
    root, db, add = fixture_db
    db.execute("INSERT INTO _meta VALUES('material','filename','string','','','','',-1)")
    db.execute("ALTER TABLE material ADD COLUMN filename TEXT DEFAULT ''")
    n = add('m', 'material', '"filename" "models/foo.xmodel_bin"')
    db.execute('UPDATE material SET filename=? WHERE PK_id=?', (r'models\\foo.xmodel_bin', n))
    db.commit()
    with Bo3Catalogue(root) as c:
        assert not c.lookup('material', 'm')[0]['issues']


def test_numeric_payload_formatting_is_schema_aware(fixture_db):
    root, db, add = fixture_db
    db.execute("INSERT INTO _meta VALUES('material','testScale','float','0','','','',-1)")
    db.execute("ALTER TABLE material ADD COLUMN testScale TEXT DEFAULT '0.0'")
    add('m', 'material', '"colorTint" "0 0.5 1 1" "testScale" "0"',
        indexed={'colorTint': '0.0   .50 1.0 1e0'})
    with Bo3Catalogue(root) as c:
        assert not c.lookup('material', 'm')[0]['issues']
    db.execute("UPDATE material SET colorTint='0 .6 1 1'")
    db.commit()
    with Bo3Catalogue(root) as c:
        assert 'stale_index_value' in codes(c.lookup('material', 'm')[0])


@pytest.mark.parametrize('indexed,current', [(r'a\\b', r'a\b'), ('0.0', '0')])
def test_non_path_strings_are_not_canonicalized(fixture_db, indexed, current):
    root, db, add = fixture_db
    db.execute("ALTER TABLE image ADD COLUMN coreSemantic TEXT DEFAULT ''")
    import json
    n = add('i', 'image', '"coreSemantic" ' + json.dumps(current))
    db.execute('UPDATE image SET coreSemantic=? WHERE PK_id=?', (indexed, n))
    db.commit()
    with Bo3Catalogue(root) as c:
        row, = c.lookup('image', 'i')
        assert any(i['code'] == 'stale_index_value' and i['field'] == 'coreSemantic' for i in row['issues'])


@pytest.mark.parametrize('semantic,compression,valid', [
    ('diffuseMap', 'compressed high color', True),
    ('effectMap', 'compressed high color', True),
    ('diffuseMap', 'compressed low color', True),
    ('diffuseMap', 'compressed no alpha', True),
    ('diffuseMap', 'uncompressed', True),
    ('normalMap', 'compressed high color', False),
    ('diffuseMap', 'compressed', False),
    ('effectMap', 'compressed', False),
    ('normalMap', 'compressed', True),
    ('HDR', 'shared exponent', True),
    ('normalMap', 'shared exponent', False),
    ('Custom', 'BC7_SRGB', True),
    ('diffuseMap', 'BC7_SRGB', False),
    ('LutTpage', 'compressed', False),
    ('LutTpage', 'uncompressed', True),
])
def test_compression_enums_are_semantic_contextual(fixture_db, semantic, compression, valid):
    root, db, add = fixture_db
    with Bo3Catalogue(root) as c:
        issues = c.validate_fields('image', {'semantic': semantic, 'compressionMethod': compression})
        assert (not issues) == valid
        if not valid:
            assert any(i['code'] == 'invalid_enum' and i['field'] == 'compressionMethod' for i in issues)


def test_contextual_defaults_and_awi_hash_are_exposed(fixture_db):
    root, db, add = fixture_db
    import hashlib
    with Bo3Catalogue(root) as c:
        srgb = c.field_schema('image', {'semantic': 'diffuseMap'})['compressionMethod']
        normal = c.field_schema('image', {'semantic': 'normalMap'})['compressionMethod']
        assert srgb['default'] == 'compressed high color'
        assert srgb['indexed_default'] == 'compressed'
        assert normal['default'] == 'compressed'
        assert srgb['provenance']['sha256'] == hashlib.sha256((root / 'deffiles/image.awi').read_bytes()).hexdigest()
        assert normal['provenance']['table'] == 'compMethodDefault'


def test_existing_srgb_candidate_and_inherited_semantic_are_valid(fixture_db):
    root, db, add = fixture_db
    db.execute("ALTER TABLE image ADD COLUMN compressionMethod TEXT DEFAULT 'compressed high color'")
    add('parent', 'image', '"semantic" "diffuseMap"')
    add('child', 'image', '"compressionMethod" "compressed high color"', parent='parent', indexed={'semantic': 'diffuseMap'})
    with Bo3Catalogue(root) as c:
        parent, = c.lookup('image', 'parent')
        child, = c.lookup('image', 'child')
        assert not parent['issues'] and not child['issues']
        assert parent['effective_fields']['compressionMethod'] == 'compressed high color'
        assert child['effective_fields']['semantic'] == 'diffuseMap'
        assert child['provenance']['compression_schema']['provenance']['table'] == 'compMethodSRGB'


def test_static_index_default_does_not_make_unauthored_context_default_stale(fixture_db):
    root, db, add = fixture_db
    db.execute("ALTER TABLE image ADD COLUMN compressionMethod TEXT DEFAULT 'compressed'")
    add('i', 'image', '"semantic" "diffuseMap"')
    add('explicit', 'image', '"semantic" "diffuseMap" "compressionMethod" "compressed high color"')
    db.execute("UPDATE image SET compressionMethod='compressed high color' WHERE PK_id=2")
    db.commit()
    with Bo3Catalogue(root) as c:
        for name in ('i', 'explicit'):
            row, = c.lookup('image', name)
            assert not row['issues']
            assert row['effective_fields']['compressionMethod'] == 'compressed high color'


def test_semantic_override_recontexts_only_unauthored_compression_default(fixture_db):
    root, db, add = fixture_db
    add('parent', 'image', '"semantic" "normalMap"')
    add('child', 'image', '"semantic" "diffuseMap"', parent='parent')
    with Bo3Catalogue(root) as c:
        child, = c.lookup('image', 'child')
        assert not child['issues']
        assert child['effective_fields']['compressionMethod'] == 'compressed high color'
    # An explicitly inherited choice cannot be silently rewritten to a default.
    (root / 'asset1.gdt').write_text('{"parent" ("image.gdf") {"semantic" "normalMap" "compressionMethod" "compressed"}}')
    with Bo3Catalogue(root) as c:
        child, = c.lookup('image', 'child')
        assert child['effective_fields']['compressionMethod'] == 'compressed'
        assert any(i['code'] == 'invalid_enum' and i['field'] == 'compressionMethod' for i in child['issues'])


@pytest.mark.parametrize('replace,replacement', [
    ('compressionMethodStr = compMethodSRGB;', 'compressionMethodStr = PickCompression();'),
    ('semanticStr == "diffuseMap"', 'GetSemantic() == "diffuseMap"'),
    ('string compMethodDefault =', 'string renamedDefault ='),
    ('Asset.GetEntryValue("semantic")', 'Asset.GetEntryValue("other")'),
    ('SetTitle("Compression:")', 'SetValue("compressed")'),
])
def test_unrecognized_awi_layout_fails_explicitly(fixture_db, replace, replacement):
    root, db, add = fixture_db
    (root / 'deffiles/image.awi').write_text(IMAGE_AWI.replace(replace, replacement))
    with Bo3Catalogue(root) as c:
        issues = c.validate_fields('image', {'semantic': 'normalMap', 'compressionMethod': 'compressed'})
        assert 'image_compression_rules_unavailable' in {i['code'] for i in issues}
        spec = c.field_schema('image', {'semantic': 'normalMap'})['compressionMethod']
        assert spec['issues'][0]['code'] == 'image_compression_rules_unavailable'
        assert len(spec['awi_provenance']['sha256']) == 64
