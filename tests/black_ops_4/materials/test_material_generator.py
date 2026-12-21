"""Source-preserving conversion and collision regressions for staged BO3 GDTs."""
import sys
from pathlib import Path
TOOLS = Path(__file__).resolve().parents[3] / 'tools'
sys.path.insert(0, str(TOOLS))
import tool_bootstrap
tool_bootstrap.activate(TOOLS / 'tool_bootstrap.py')

import copy
import json
import struct
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from PIL import Image

import bo3_material_generator as gen
import bo4_material_source as source


class FakeCatalogue:
    def __init__(self, records=None):
        self.records = records or {}

    def lookup(self, kind, name):
        return copy.deepcopy(self.records.get((kind, name), []))

    def field_schema(self, kind, fields=None):
        return {'streamable': {'default': '1'}} if kind == 'image' else {}

    def validate_fields(self, kind, fields):
        return ['bad field'] if 'notAField' in fields else []


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'source'
        self.source.mkdir()
        self.raw = self.source / 'diagnostics/render'
        self.raw.mkdir(parents=True)
        self.bo3 = self.root / 'bo3'
        self.bo3.mkdir()
        self.output = self.root / 'generated'
        self.profile = {'id': 'plain', 'status': 'candidate', 'evidence': ['synthetic test'],
            'source_match': {'techset_families': ['wc/lit'], 'required_semantics': ['colorMap']},
            'target': {'template': 'material.template', 'materialType': 'lit', 'materialCategory': 'Geometry'},
            'bindings': [{'source_semantic': 'colorMap', 'target_slot': 'colorMap',
                          'image_fields': {'semantic': 'diffuseMap', 'coreSemantic': 'sRGB3chAlpha'}}],
            'constants': [{'source_name': 'colorTint', 'target_field': 'colorTint',
                           'conversion': 'linear_to_srgb', 'target_width': 4, 'alpha_default': 1}]}
        self.profiles = self.root / 'profiles.json'
        self.profiles.write_text(json.dumps({'profiles': [self.profile]}))

    def fixture(self, identity=0x1234, name='xmaterial_1234'):
        image = self.source / 'color.png'
        Image.new('RGBA', (2, 2), (20, 60, 100, 125)).save(image)
        header = bytearray(312)
        struct.pack_into('<Q', header, 0, identity)
        header[0x130] = 1
        (self.raw / f'{identity}.bin').write_bytes(header)
        binding = bytearray(32)
        struct.pack_into('<QI2f', binding, 0, 0x5000, source.SEMANTICS['colorMap'], 1, 1)
        (self.raw / f'{identity}_bindings.bin').write_bytes(binding)
        (self.source / f'{identity}.txt').write_text('name,type,x,y,z,w\ncolorTint,float3,0.25,0.5,0.75,0\n')
        return {'hash': hex(identity), 'identity_proven': True, 'source_hash_alias': name.startswith('xmaterial'),
                'material': name, 'techset_name': 'wc/lit#1234', 'techset_hash': '0x4000',
                'header_file': f'{identity}.bin', 'bindings_file': f'{identity}_bindings.bin',
                'metadata_file': f'{identity}.txt', 'dependencies_complete': True,
                'texture_size': [2, 2], 'images': [{'pointer': '0x5000', 'hash': '0x8000',
                    'semantic': '0xA0AB1041', 'file': 'color.png', 'image_name': 'test_color',
                    'width': 2, 'height': 2, 'status': 'exported'}]}

    def capture(self, *materials):
        path = self.raw / 'render_capture.json'
        path.write_text(json.dumps({'schema': 'bo4-brush-render-capture-v1', 'status': 'captured',
                                    'map_hash': '0x777', 'materials': materials}))
        return path

    def generate(self, catalogue=None, **kwargs):
        return gen.generate(self.source, self.output, self.bo3, profiles_path=self.profiles,
                            catalogue=catalogue or FakeCatalogue(), **kwargs)

    def test_float3_padding_does_not_become_transparent_alpha(self):
        row = {'values': [.25, .5, .75], 'raw_values': ['.25', '.5', '.75', '0']}
        value = gen.convert_constant(row, self.profile['constants'][0]).split()
        self.assertEqual(value[-1], '1')
        self.assertAlmostEqual(float(value[0]), .537098730, places=7)
        row['values'].append(.2)
        self.assertEqual(gen.convert_constant(row, self.profile['constants'][0]).split()[-1], '0.2')

    def test_unknown_or_ambiguous_techset_never_falls_back_to_lit(self):
        row = source.source_material(self.source, self.raw, self.fixture())
        row['techset_name'] = 'wc/glass#1234'
        self.assertEqual(gen.choose_profile(row, [self.profile], {})[1], 'unmapped_shader')
        row['techset_name'] = 'wc/lit#1234'
        other = dict(self.profile, id='another')
        self.assertTrue(gen.choose_profile(row, [self.profile, other], {})[1].startswith('ambiguous'))

    def test_unknown_semantic_prevents_silent_binding_loss(self):
        row = source.source_material(self.source, self.raw, self.fixture())
        row['images'].append({'semantic_value': 0x99999999})
        self.assertEqual(gen.choose_profile(row, [self.profile], {})[1], 'unmapped_shader')

    def test_gloss_components_are_split_without_using_padding(self):
        constant = {'values': [4, 10], 'raw_values': ['4', '10', '0', '0']}
        self.assertEqual(gen.convert_constant(constant, {'source_component': 0}), '4')
        self.assertEqual(gen.convert_constant(constant, {'source_component': 1}), '10')
        with self.assertRaisesRegex(ValueError, 'source width'):
            gen.convert_constant(constant, {'source_component': 2})

    def test_unavailable_database_never_looks_like_an_empty_catalogue(self):
        self.capture(self.fixture())
        catalogue = FakeCatalogue()
        catalogue.issues = [{'code': 'database_unavailable'}]
        with self.assertRaisesRegex(ValueError, 'duplicate safety'):
            self.generate(catalogue)

    def test_source_hash_and_binding_pointer_checked_independently(self):
        row = self.fixture()
        row['hash'] = '0x1235'
        with self.assertRaisesRegex(ValueError, 'header identity'):
            source.source_material(self.source, self.raw, row)
        row['hash'] = '0x1234'
        row['images'][0]['pointer'] = '0x5001'
        with self.assertRaisesRegex(ValueError, 'binding identity'):
            source.source_material(self.source, self.raw, row)

    def test_same_name_image_with_different_blue_alpha_gets_distinct_name(self):
        row = source.source_material(self.source, self.raw, self.fixture())
        installed = self.bo3 / 'near.png'
        Image.new('RGBA', (2, 2), (20, 60, 110, 255)).save(installed)
        fields = dict(self.profile['bindings'][0]['image_fields'], type='image', imageType='Texture')
        existing = {'id': 1, 'issues': [], 'effective_fields': dict(fields, baseImage=str(installed))}
        planner = gen.ImagePlanner(FakeCatalogue({('image', 'test_color'): [existing]}), self.output, self.bo3)
        name = planner.plan(row['images'][0], fields)
        self.assertTrue(name.startswith('test_color_gh_'))
        self.assertFalse(planner.evidence[0]['same_name_candidates'][0]['pixel_match'])

    def test_matching_pixels_with_wrong_semantic_are_not_reused(self):
        row = source.source_material(self.source, self.raw, self.fixture())
        fields = dict(self.profile['bindings'][0]['image_fields'], type='image', imageType='Texture')
        existing = {'id': 1, 'issues': [], 'effective_fields': dict(fields, coreSemantic='Linear4ch',
                      baseImage=row['images'][0]['source_file'])}
        planner = gen.ImagePlanner(FakeCatalogue({('image', 'test_color'): [existing]}), self.output, self.bo3)
        self.assertIn('_gh_', planner.plan(row['images'][0], fields))

    def test_equivalent_image_reused_only_with_one_unambiguous_registration(self):
        row = source.source_material(self.source, self.raw, self.fixture())
        fields = dict(self.profile['bindings'][0]['image_fields'], type='image', imageType='Texture')
        existing = {'id': 1, 'issues': [], 'effective_fields': dict(fields, baseImage=row['images'][0]['source_file'])}
        for n in (1, 2):
            with self.subTest(registrations=n):
                planner = gen.ImagePlanner(FakeCatalogue({('image', 'test_color'): [existing] * n}), self.output, self.bo3)
                name = planner.plan(row['images'][0], fields)
                self.assertEqual(name == 'test_color', n == 1)

    def test_package_readback_source_unchanged_and_owned_files_sealed(self):
        path = self.capture(self.fixture())
        before = path.read_bytes()
        result = self.generate()
        self.assertEqual(result['counts']['generated'], 1)
        self.assertEqual(path.read_bytes(), before)
        self.assertTrue(gen.verify_package(self.output)['independent_gdt_readback'])
        review = (self.output / 'review.html').read_text(encoding='utf-8')
        self.assertIn('Ready for APE test', review)
        self.assertIn('id="search"', review)
        with (self.output / 'materials.gdt').open('a') as stream:
            stream.write('// edited\n')
        with self.assertRaisesRegex(ValueError, 'package changed'):
            gen.verify_package(self.output)

    def test_existing_material_conflict_does_not_emit_orphan_images(self):
        self.capture(self.fixture())
        existing = {'id': 1, 'issues': [], 'effective_fields': {'materialType': 'glass'}}
        result = self.generate(FakeCatalogue({('material', 'xmaterial_1234'): [existing]}))
        self.assertEqual(result['counts']['conflict'], 1)
        self.assertEqual(result['counts']['generated_images'], 0)
        self.assertEqual(json.loads((self.output / 'assets.json').read_text()), [])

    def test_distinct_source_material_hashes_are_not_collapsed(self):
        self.capture(self.fixture(), self.fixture(0x1235, 'xmaterial_1235'))
        result = self.generate()
        self.assertEqual(result['counts']['generated'], 2)
        self.assertEqual(result['counts']['generated_images'], 1)

    def material_fields(self, color):
        return dict(self.profile['target'], colorMap=color, colorTint=gen.convert_constant(
            {'values': [.25, .5, .75]}, self.profile['constants'][0]))

    def installed_image(self):
        return {'id': 1, 'issues': [], 'effective_fields': dict(
            self.profile['bindings'][0]['image_fields'], type='image', imageType='Texture',
            baseImage=str(self.source / 'color.png'))}

    def test_numeric_asset_references_are_compared_as_names(self):
        row = self.fixture()
        row['images'][0]['image_name'] = '001'
        self.capture(row)
        cat = FakeCatalogue({('image', '001'): [self.installed_image()], ('material', 'xmaterial_1234'): [
            {'id': 2, 'issues': [], 'effective_fields': self.material_fields('1')}]})
        result = self.generate(cat)
        self.assertEqual(result['counts']['conflict'], 1)
        report = json.loads((self.output / 'report.json').read_text())
        self.assertIn('colorMap', report['materials'][0]['existing_candidates'][0]['field_differences'])

    def test_rejected_material_cannot_poison_later_registered_alias(self):
        first, second = self.fixture(name='first'), self.fixture(0x1235, 'second')
        first['images'][0]['image_name'] = 'image_a'
        second['images'][0]['image_name'] = 'image_b'
        cat = FakeCatalogue({('image', 'image_b'): [self.installed_image()],
            ('material', 'first'): [{'id': 2, 'issues': [], 'effective_fields': {'materialType': 'glass'}}],
            ('material', 'second'): [{'id': 3, 'issues': [], 'effective_fields': self.material_fields('image_b')}]})
        for n, order in enumerate(([first, second], [second, first])):
            with self.subTest(order=n):
                self.output = self.root / ('generated' + str(n))
                self.capture(*order)
                result = self.generate(cat)
                self.assertEqual(result['counts']['reused'], 1)
                self.assertEqual(result['counts']['conflict'], 1)
                self.assertEqual(result['counts']['generated_images'], 0)

    def test_registered_alias_wins_even_after_an_accepted_new_image(self):
        first, second = self.fixture(name='first'), self.fixture(0x1235, 'second')
        first['images'][0]['image_name'] = 'image_a'
        second['images'][0]['image_name'] = 'image_b'
        self.capture(first, second)
        cat = FakeCatalogue({('image', 'image_b'): [self.installed_image()],
            ('material', 'second'): [{'id': 3, 'issues': [], 'effective_fields': self.material_fields('image_b')}]})
        result = self.generate(cat)
        self.assertEqual(result['counts']['reused'], 1)
        self.assertEqual(result['counts']['generated'], 1)

    def test_material_reuse_does_not_silently_repair_missing_registered_image(self):
        self.capture(self.fixture())
        cat = FakeCatalogue({('material', 'xmaterial_1234'): [
            {'id': 2, 'issues': [], 'effective_fields': self.material_fields('test_color')}]})
        result = self.generate(cat)
        self.assertEqual(result['counts']['conflict'], 1)
        self.assertEqual(result['counts']['generated_images'], 0)
        report = json.loads((self.output / 'report.json').read_text())
        self.assertEqual(report['materials'][0]['reason'], 'registered_material_dependencies_unproven')

    def test_resolved_alias_checks_existing_hash_registration(self):
        self.capture(self.fixture(name='resolved_alias'))
        cat = FakeCatalogue({('material', 'xmaterial_1234'): [{'id': 2, 'issues': [], 'effective_fields': {}}]})
        result = self.generate(cat)
        self.assertEqual(result['counts']['conflict'], 1)
        self.assertEqual(result['counts']['generated_images'], 0)

    def test_partial_invalid_source_and_unsupported_shader_reported(self):
        bad = self.fixture()
        bad['images'][0]['status'] = 'failed'
        unknown = self.fixture(0x1235, 'xmaterial_1235')
        unknown['techset_name'] = 'unknown'
        self.capture(bad, unknown)
        result = self.generate()
        self.assertEqual(result['counts']['invalid_source'], 1)
        self.assertEqual(result['counts']['unmapped'], 1)
        self.assertEqual(result['counts']['generated_images'], 0)

    def test_nonidentity_uv_and_invalid_target_field_block_generation(self):
        self.capture(self.fixture())
        path = self.raw / '4660_bindings.bin'
        raw = bytearray(path.read_bytes())
        struct.pack_into('<f', raw, 12, 2)
        path.write_bytes(raw)
        result = self.generate()
        self.assertEqual(result['counts']['blocked'], 1)
        self.assertIn('UV transform', json.loads((self.output / 'report.json').read_text())['materials'][0]['reason'])

    def test_refuses_overwrite_and_install_location(self):
        self.capture(self.fixture())
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, 'Output must be new'):
            self.generate()
        with self.assertRaisesRegex(ValueError, 'separate'):
            gen.generate(self.source, self.bo3 / 'assets', self.bo3, profiles_path=self.profiles,
                         catalogue=FakeCatalogue())

    def test_escape_source_and_missing_pilot_hash_rejected(self):
        self.capture(self.fixture())
        with self.assertRaisesRegex(ValueError, 'escapes'):
            source.safe_file(self.source, '../outside')
        with self.assertRaisesRegex(ValueError, 'absent'):
            source.load_source(self.source, ['abcd'])

    def test_review_escapes_source_text_and_exposes_status(self):
        path = self.root / 'review.html'
        gen.write_review(path, {'counts': {'source_materials': 1}, 'materials': [
            {'status': 'blocked', 'source_name': '<script>bad()</script>', 'hash': '0x1234',
             'reason': 'bad <img onerror="bad()">', 'target_name': 'test'}]})
        page = path.read_text(encoding='utf-8')
        self.assertNotIn('<script>bad()', page)
        self.assertIn('&lt;script&gt;bad()', page)
        self.assertIn('data-status="blocked"', page)

    def test_edited_overrides_regenerate_without_overwriting_first_package(self):
        self.capture(self.fixture())
        self.generate()
        old_gdt = (self.output / 'materials.gdt').read_bytes()
        (self.output / 'overrides.json').write_text(json.dumps({'materials': {
            '1234': {'fields': {'colorTint': '0.2 0.3 0.4 1'}}}}))
        catalogue = MagicMock()
        catalogue.__enter__.return_value = FakeCatalogue()
        second = self.root / 'regenerated'
        with patch('bo3_gdt_catalogue.Bo3Catalogue', return_value=catalogue) as factory:
            factory.MAX_FILE_BYTES = 32 * 1024 * 1024
            result = gen.regenerate(self.output, second)
        self.assertEqual(result['counts']['generated'], 1)
        materials = [a for a in json.loads((second / 'assets.json').read_text()) if a['asset_type'] == 'material']
        self.assertEqual(materials[0]['fields']['colorTint'], '0.2 0.3 0.4 1')
        self.assertEqual((self.output / 'materials.gdt').read_bytes(), old_gdt)
        self.assertTrue(gen.verify_package(second)['independent_gdt_readback'])


if __name__ == '__main__':
    unittest.main()
