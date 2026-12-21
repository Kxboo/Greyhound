"""Synthetic source evidence tests; stdlib runner needs no exporter dependencies."""
import copy
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest


ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    'bo4_material_review', ROOT / 'tools/black_ops_4/brushes/bo4_material_review.py')
review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)


def material(**values):
    return dict(dict(hash='0x123', source_name='wc/test', material='test',
                     identity_proven=True, status='complete', images=[]), **values)


class MaterialReviewTests(unittest.TestCase):
    def test_identity_uv_and_conversion_are_independent_and_pure(self):
        materials = [material(status='unresolved', reason='validation_failed',
                              uv_reference_semantic='0x12345678', uv_reference_image_hash='0xabc',
                              editor_reference={'semantic': 'new_semantic'}, editor_uv_status='unresolved',
                              texture_size=[32, 64])]
        surfaces = [dict(material_index=0, triangle_count=12, included_triangles=0)]
        before = copy.deepcopy((materials, surfaces))
        result = review.build_material_review(materials, surfaces)
        self.assertEqual((materials, surfaces), before)
        row = result['materials'][0]
        self.assertTrue(row['source']['identity_proven'])
        self.assertEqual(row['source_status'], 'unresolved')
        self.assertEqual(row['editor_uv']['assignment_status'], 'unresolved')
        self.assertEqual(row['editor_uv']['evidence']['editor_reference'], {'semantic': 'new_semantic'})
        self.assertEqual(row['target_shader_conversion'], 'not_performed')
        self.assertEqual(result['usage']['omitted_triangles'], 12)
        json.dumps(result, allow_nan=False)

    def test_glass_no_color_water_and_misleading_names(self):
        materials = [material(source_name='wc/clock_glass', techset_name='wc/glass#123', status='unresolved',
                              images=[dict(semantic='0x59D30D0F')]),
                     material(source_name='wc/water_muddy', techset_name='wc/lit_water_sim_flow#123',
                              uv_reference_semantic='0xD8BD9CD3', images=[dict(semantic='0xd8bd9cd3')]),
                     material(source_name='wc/water_stain', techset_name='wc/lit_decal#123'),
                     material(source_name='wc/fiberglass_ceiling', techset_name='wc/lit#123'),
                     material(source_name='wc/lamp', images=[dict(semantic='0x34614347')])]
        rows = review.build_material_review(materials)['materials']
        self.assertEqual(rows[0]['candidates'][0]['kind'], 'glass')
        self.assertTrue(rows[0]['no_color_map'])
        self.assertEqual(rows[1]['candidates'][0]['basis'], 'source_shader_or_surface_label')
        self.assertEqual(rows[1]['editor_uv']['assignment_status'], 'not_reported')
        self.assertEqual(rows[2]['candidates'][0]['basis'], 'source_name_only')
        self.assertEqual(rows[3]['classification'], 'unknown')
        self.assertEqual(rows[4]['candidates'][0]['basis'], 'source_image_semantic')
        named_color = review.build_material_review([material(images=[dict(semantic='colorMap')])])
        self.assertFalse(named_color['materials'][0]['no_color_map'])

    def test_hash_named_ocean_inputs_are_review_candidates_not_shader_proof(self):
        source=material(source_name='',name_resolved=False,status='unresolved',
                        techset_name='xtechset_123',images=[dict(semantic='0x59D30D0F',
                        image_name='i_t8_water_ocean_mp_offshore_far_n')])
        row=review.build_material_review([source])['materials'][0]
        self.assertEqual(row['candidates'][0]['kind'],'water')
        self.assertEqual(row['candidates'][0]['basis'],'source_image_name_only')
        self.assertEqual(row['source_status'],'unresolved')
        self.assertEqual(row['target_shader_conversion'],'not_performed')

    def test_surface_accounting_includes_partial_and_unknown(self):
        rows = [dict(material_index=0, triangle_count=n, included_triangles=i)
                for n, i in [(4, 4), (5, 0), (6, 2), (7, None)]]
        usage = review.build_material_review([material()], rows)['usage']
        self.assertEqual(usage, dict(source_surfaces=4, source_triangles=22,
                                    included_surfaces=1, omitted_surfaces=1, partial_surfaces=1,
                                    unknown_surfaces=1, included_triangles=6, omitted_triangles=9,
                                    unknown_triangles=7))
        self.assertEqual(review.build_material_review([material()], [dict(material_index=0, triangle_count=8)])['usage']['unknown_triangles'], 8)

    def test_bounds_and_bad_indices(self):
        for kwargs in (dict(max_materials=1), dict(max_images=1), dict(max_surfaces=1)):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                review.build_material_review([material(images=[{}, {}]), material()],
                                             [dict(material_index=0, triangle_count=1)] * 2, **kwargs)
        for row in (dict(material_index=2, triangle_count=1), dict(material_index=-1, triangle_count=1),
                    dict(material_index=0, triangle_count=-1), dict(material_index=0, triangle_count=True),
                    dict(material_index=0, triangle_count=1, included_triangles=2)):
            with self.subTest(row=row), self.assertRaises(ValueError):
                review.build_material_review([material()], [row])

    def test_sidecars_tint_provenance_and_status_conflicts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'mat.txt').write_text('Name: wc/test\nTechset: wc/glass#abc\nSurfaceType: glass\n'
                                        'ColorConstantsEncoding: native_linear_float_no_srgb_conversion\n'
                                        'semantic,image_name\nnormalMap,normal\n'
                                        'name,type,x,y,z,w\ncolorTint,float3,0.1,0.2,0.3,0\n', encoding='utf-8')
            (root / 'mat.source.json').write_text(json.dumps(dict(material=material(status='complete', named_settings_count=1))), encoding='utf-8')
            original = material(status='unresolved', metadata_file='mat.txt')
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            row = review.build_material_review([original], source_root=root)['materials'][0]
            self.assertEqual(row['source_status'], 'unresolved')
            self.assertEqual(row['named_settings_count'], 1)
            self.assertEqual(row['captured_text_settings_count'], 1)
            self.assertEqual(row['tint_evidence'][0]['setting']['values'], ['0.1', '0.2', '0.3', '0'])
            self.assertEqual(row['tint_evidence'][0]['source'], 'mat.txt')
            self.assertIn('sidecar differs: status', row['diagnostics'])
            self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir()})
            self.assertNotIn('named_settings_count', original)
            # A different identity must never fill fields from another material.
            (root / 'mat.source.json').write_text(json.dumps(dict(material=material(hash='0x456', named_settings_count=99))))
            row = review.build_material_review([original], source_root=root)['materials'][0]
            self.assertIsNone(row['named_settings_count'])
            self.assertTrue(any('hash mismatch' in d for d in row['diagnostics']))

    def test_missing_escaping_and_oversized_sidecars_are_diagnostics(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'big.txt').write_text('x' * 50)
            for filename, message in [('missing.txt', 'material text:'), ('../outside.txt', 'escapes'),
                                      ('big.txt', 'byte limit'), ('C:/outside.txt', 'relative')]:
                with self.subTest(filename=filename):
                    row = review.build_material_review([material(metadata_file=filename)], source_root=root,
                                                       max_sidecar_bytes=10)['materials'][0]
                    self.assertTrue(any(message in d for d in row['diagnostics']))

    def test_source_surface_reader_and_cli_preserve_capture(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'source'
            render = root / 'diagnostics/render'
            render.mkdir(parents=True)
            (root / 'metadata').mkdir()
            words = [0] * 24
            words[9] = 3 << 16
            words[18] = 0x1000
            (render / 'surfaces.bin').write_bytes(struct.pack('<24I', *words))
            capture = dict(map_hash='0x42', materials=[material(pointer='0x1000')], arrays=dict(
                surfaces=dict(count=1, stride=96, status='captured_stable', file='surfaces.bin')))
            (render / 'render_capture.json').write_text(json.dumps(capture))
            publication = dict(map_hash='0x42', materials=capture['materials'], omissions=[],
                               summary=dict(source_triangles=3, exported_triangles=3, omitted_triangles=0))
            published = root / 'metadata/visual_surfaces.json'
            published.write_text(json.dumps(publication))
            output = Path(folder) / 'review'
            before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
            review.main(['--source-root', str(root), '--output-dir', str(output)])
            result = json.loads((output / 'material_review.json').read_text())
            self.assertEqual(result['usage']['included_triangles'], 3)
            self.assertEqual(before, {p: p.read_bytes() for p in root.rglob('*') if p.is_file()})
            with self.assertRaises(FileExistsError):
                review.main(['--source-root', str(root), '--output-dir', str(output)])
            with self.assertRaises(ValueError):
                review.main(['--source-root', str(root), '--output-dir', str(root / 'review')])
            # Partial publication without surface evidence stays unknown.
            publication['omissions'] = [dict(material_hash='0x123', triangle_count=1)]
            publication['summary'].update(exported_triangles=2, omitted_triangles=1)
            published.write_text(json.dumps(publication))
            output2 = Path(folder) / 'partial'
            review.main(['--source-root', str(root), '--output-dir', str(output2)])
            self.assertEqual(json.loads((output2 / 'material_review.json').read_text())['usage']['unknown_triangles'], 3)
            with self.assertRaises(ValueError):
                review.read_source_surfaces(root, capture, max_surfaces=0)
            capture['materials'][0].update(status='unresolved', reason='source_became_unresolved')
            (render / 'render_capture.json').write_text(json.dumps(capture))
            output3 = Path(folder) / 'later'
            review.main(['--source-root', str(root), '--output-dir', str(output3)])
            self.assertEqual(json.loads((output3 / 'material_review.json').read_text())['materials'][0]['source_status'], 'unresolved')

    def test_brief_text_is_bounded_and_unknown_is_explicit(self):
        report = review.build_material_review([material(), material(), material()])
        text = review.format_material_review(report, max_items=1)
        self.assertEqual(text.count('\n- '), 1)
        self.assertIn('2 further materials in JSON', text)
        self.assertIn('Target shader conversion not performed', text)
        self.assertIn('unknown classification', text)
        row = review.build_material_review([dict(hash='0x123')])['materials'][0]
        self.assertIsNone(row['no_color_map'])

    def test_resolver_adapter_accounts_owner_material_and_degenerate_omissions(self):
        resolver = SimpleNamespace(materials=[material(), material(hash='0x456')],
                                   material_ids=[0, 0, 0, 1, 1, 0],
                                   surface_ids=[0, 0, 1, 2, 2, 3], owners=[0, 0, 0, 0, 0, 2])
        publication = dict(summary=dict(source_triangles=6, exported_triangles=2, omitted_triangles=4),
                           omissions=[dict(triangle_index=0, reason='degenerate_source_triangle'),
                                      dict(model_index=0, material_hash='0X456', triangle_count=2),
                                      dict(model_index=2, triangle_count=1)])
        before = copy.deepcopy((resolver.__dict__, publication))
        result = review.build_resolver_material_review(resolver, publication)
        self.assertEqual(result['publication_accounting'], 'reconciled')
        self.assertEqual(result['usage']['included_triangles'], 2)
        self.assertEqual(result['usage']['omitted_triangles'], 4)
        self.assertEqual(result['usage']['partial_surfaces'], 1)
        self.assertEqual((resolver.__dict__, publication), before)
        publication['summary']['exported_triangles'] = 3
        result = review.build_resolver_material_review(resolver, publication)
        self.assertEqual(result['usage']['unknown_triangles'], 6)
        with self.assertRaises(ValueError):
            review.build_resolver_material_review(resolver, publication, max_triangles=5)

    def test_new_reference_policy_and_surface_type_remain_explicit_evidence(self):
        source = material(status='unresolved', surface_type_name='glass',
                          uv_reference_policy='color_decal_emissive_gloss_v2',
                          uv_reference_semantic='0xE9817F0D', texture_size=[64, 32],
                          images=[dict(semantic='0xE9817F0D'), dict(semantic='0x6D0A6C98')])
        row = review.build_material_review([source])['materials'][0]
        self.assertEqual(row['candidates'][0]['basis'], 'source_shader_or_surface_label')
        self.assertEqual(row['editor_uv']['evidence']['uv_reference_policy'], 'color_decal_emissive_gloss_v2')
        self.assertEqual(row['source_status'], 'unresolved')
        self.assertEqual(row['editor_uv']['assignment_status'], 'not_reported')
        self.assertEqual(row['image_semantic_labels'], ['glossMap', 'glossMap'])

    def test_adapter_uv_assignment_requires_verified_reconciled_inclusion(self):
        resolver = SimpleNamespace(materials=[material(editor_uv_status='verified_on_included_triangles'),
                                             material(hash='0x456', status='unresolved')],
                                   material_ids=[0, 0, 1], surface_ids=[0, 0, 1], owners=[0, 0, 0])
        publication = dict(summary=dict(source_triangles=3, exported_triangles=1, omitted_triangles=2),
                           omissions=[dict(triangle_index=0), dict(material_hash='0x456', triangle_count=1)])
        for verified in (None, False, 1, 'true', True):
            with self.subTest(geometry_verified=verified):
                publication['geometry_verified'] = verified
                before = copy.deepcopy((resolver.__dict__, publication))
                result = review.build_resolver_material_review(resolver, publication)
                expected = 'verified_on_included_triangles' if verified is True else 'unknown'
                self.assertEqual(result['materials'][0]['editor_uv']['assignment_status'], expected)
                self.assertEqual(result['materials'][1]['editor_uv']['assignment_status'], 'no_published_triangles')
                self.assertEqual(result['materials'][1]['source_status'], 'unresolved')
                self.assertEqual(result['materials'][0]['target_shader_conversion'], 'not_performed')
                self.assertEqual((resolver.__dict__, publication), before)
        # Even a True verification flag cannot compensate for mismatched accounting.
        publication['summary']['exported_triangles'] = 2
        result = review.build_resolver_material_review(resolver, publication)
        self.assertEqual([r['editor_uv']['assignment_status'] for r in result['materials']], ['unknown', 'unknown'])
        self.assertIn('UV assignment=unknown', review.format_material_review(result))


if __name__ == '__main__':
    unittest.main()
