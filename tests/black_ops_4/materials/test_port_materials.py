"""Port review keeps converter evidence, installed assets and unrelated GDT fields intact."""
from pathlib import Path
import copy
import json
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[3] / 'tools'
sys.path.insert(0, str(TOOLS))
import tool_bootstrap
tool_bootstrap.activate(TOOLS / 'tool_bootstrap.py')
import bo3_port_materials as port


class Catalogue:
    issues = []

    def __init__(self, records=None):
        self.records = records or {}

    def lookup(self, kind, name):
        return copy.deepcopy(self.records.get(name, []))

    def field_schema(self, kind, fields=None):
        return {'colorTint': {'default': '1 1 1 1'}, 'glossRangeMin': {'default': '0'}}

    def validate_fields(self, kind, fields):
        return []


class PortReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'batch/bo4'
        (self.source / 'model/_mat_info').mkdir(parents=True)
        self.bo3 = self.root / 'bo3'
        self.gdt = self.bo3 / '_custom/user/models/t8/model/model.gdt'
        self.gdt.parent.mkdir(parents=True)
        self.gdt.write_bytes(b'\xef\xbb\xbf' + ('{\r\n// keep this comment\r\n'
            '"mat" ("material.gdf")\r\n{\r\n"materialType" "lit"\r\n"materialCategory" "Geometry"\r\n'
            '"colorMap" "image"\r\n}\r\n"model" ("xmodel.gdf")\r\n{\r\n'
            '"filename" "C:\\test\\n_path\\model.xmodel_bin"\r\n}\r\n}').encode())
        self.original = self.gdt.read_bytes()
        self.log = self.root / 'batch/aperion-log-test.txt'
        self.log.write_text('[Info] Game: bo4 -> t8 | 1 model(s)\n[Info] Author: user\n'
            '[Detail] model: 8 LOD(s) will convert from .cast to xmodel_bin\n'
            '[Detail] model/mat: lit (surface=metal) [maps=[Color] alpha=Opaque tier=basic]\n'
            '[Note] model/mat: cannot classify \'flickerLookupMap\' -> \'lookup\' - skipped\n'
            '[Detail] model/mat: occMap is not supported by lit - binding dropped\n')
        self.material = {'hash': '0x123', 'source_name': 'mc/mat', 'target_name': 'mat',
                         'techset_name': 'mc/lit#1234', 'source_files': [], 'constants': {
                         'colorTint': {'type': 'float3', 'values': [0.1, 0.2, 0.3]}},
                         'model_names': ['model'], 'images': []}

    def loader(self, root, selected=None):
        return {'source_root': str(root), 'materials': [copy.deepcopy(self.material)],
                'failures': [], 'selected_materials': 1}

    def planner(self, material, fields, bo3):
        return {'updates': {'colorTint': '0.35 0.48 0.58 1'}, 'transfers': [{'source_name': 'colorTint'}],
                'unmapped_source_constants': [], 'missing_source_constants': ['glossRange'], 'issues': [], 'evidence': []}

    def review(self, **kwargs):
        return port.review(self.log, self.root / 'review', bo3_root=self.bo3,
                           source_loader=self.loader, constants_planner=self.planner, **kwargs)

    def test_log_events_are_preserved_without_promoting_choices_to_proof(self):
        result = port.read_log(self.log)
        self.assertEqual(result['models'], ['model'])
        self.assertEqual(result['event_counts'], {'shader_selection': 1, 'unclassified_binding': 1, 'dropped_binding': 1})
        self.assertEqual(result['events']['mat'][1]['line'], 5)
        self.assertEqual(port.detect_source(self.log), self.source)

    def test_wrong_game_and_unsafe_author_are_rejected(self):
        self.log.write_text('[Info] Game: bocw -> t9 | 1 model(s)\n[Info] Author: user\n')
        with self.assertRaisesRegex(ValueError, 'BO4'):
            port.read_log(self.log)
        self.log.write_text('[Info] Game: bo4 -> t8 | 1 model(s)\n[Info] Author: ../escape\n')
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            port.read_log(self.log)

    def test_stages_byte_exact_before_and_only_planned_field_changes(self):
        result = self.review(catalogue=Catalogue())
        self.assertEqual(result['counts']['correction_candidate'], 1)
        self.assertEqual(self.gdt.read_bytes(), self.original)
        package = self.root / 'review'
        correction = json.loads((package / 'corrections.json').read_text())['files'][0]
        self.assertEqual((package / correction['before']).read_bytes(), self.original)
        after = (package / correction['after']).read_bytes()
        self.assertTrue(after.startswith(b'\xef\xbb\xbf'))
        self.assertIn(b'// keep this comment\r\n', after)
        self.assertIn(b'C:\\test\\n_path\\model.xmodel_bin', after)
        self.assertTrue(port.verify_package(package)['unrelated_gdt_fields_preserved'])
        report = json.loads((package / 'report.json').read_text())
        self.assertEqual(report['materials'][0]['missing_source_constants'], ['glossRange'])
        self.assertFalse(report['compiled'])

    def test_ambiguous_registered_and_unindexed_materials_never_stage(self):
        other = self.bo3 / 'duplicate.gdt'
        other.write_text('{"mat" ("material.gdf") {"materialType" "lit"}}')
        catalogue = Catalogue({'mat': [{'gdt_path': str(other), 'own_fields': {'materialType': 'lit'},
            'effective_fields': {'materialType': 'lit'}, 'provenance': {'line': 1}, 'issues': []}]})
        result = self.review(catalogue=catalogue)
        self.assertEqual(result['counts']['ambiguous_target'], 1)
        self.assertEqual(result['counts']['changed_gdts'], 0)

    def test_stale_registered_target_requires_review(self):
        catalogue = Catalogue({'mat': [{'gdt_path': str(self.gdt), 'own_fields': {},
            'effective_fields': {'materialType': 'lit'}, 'provenance': {'line': 3},
            'issues': [{'code': 'stale_index_value'}]}]})
        result = self.review(catalogue=catalogue)
        self.assertEqual(result['counts']['target_needs_review'], 1)

    def test_water_glass_and_unknown_techsets_do_not_get_blind_lit_repairs(self):
        for source in ('mc/lit_water_sim_flow_normal#aaa', 'mc/glass#aaa', 'techset_123'):
            with self.subTest(source=source):
                self.assertTrue(port.shader_concerns({'techset_name': source}, {'materialType': 'lit'}))
        self.material['techset_name'] = 'mc/glass#aaa'
        result = self.review(catalogue=Catalogue())
        self.assertEqual(result['counts']['shader_review_required'], 1)
        self.assertEqual(result['counts']['changed_gdts'], 0)

    def test_override_preserves_user_authored_field(self):
        overrides = self.root / 'overrides.json'
        overrides.write_text('{"materials":{"0x123":{"preserve_fields":["colorTint"]}}}')
        result = self.review(catalogue=Catalogue(), overrides_path=overrides)
        self.assertEqual(result['counts']['changed_gdts'], 0)
        self.assertEqual(self.gdt.read_bytes(), self.original)

    def test_no_output_inside_sources_or_install(self):
        with self.assertRaisesRegex(ValueError, 'separate'):
            port.review(self.log, self.bo3 / 'review', bo3_root=self.bo3, source_loader=self.loader)
        with self.assertRaisesRegex(ValueError, 'separate'):
            port.review(self.log, self.source / 'review', bo3_root=self.bo3, source_loader=self.loader)

    def test_parser_preserves_inherited_image_and_rejects_ambiguous_material(self):
        before = '{"image" ["base_image"] {"filename" "same"} "mat" ("material.gdf") {"colorTint" "1 1 1 1"}}'
        after = port.patch_gdt_text(before, {'mat': {'colorTint': '0.5 0.5 0.5 1'}})
        self.assertTrue(port.validate_patch(before, after, {'mat': {'colorTint': '0.5 0.5 0.5 1'}}))
        duplicate = '{"mat" ("material.gdf") {} "mat" ("material.gdf") {}}'
        with self.assertRaisesRegex(ValueError, 'Ambiguous'):
            port.patch_gdt_text(duplicate, {'mat': {'colorTint': '1 1 1 1'}})

    def test_modified_proposal_is_detected(self):
        self.review(catalogue=Catalogue())
        package = self.root / 'review'
        correction = json.loads((package / 'corrections.json').read_text())['files'][0]
        with (package / correction['after']).open('ab') as stream:
            stream.write(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed'):
            port.verify_package(package)

    def test_source_variant_collision_is_reported_without_a_material_patch(self):
        def collision_loader(root, selected=None):
            return {'source_root': str(root), 'materials': [], 'selected_materials': 2,
                'failures': [{'status': 'source_alias_conflict', 'key_kind': 'target_name', 'key': 'mat',
                    'witnesses': [dict(self.material, source_name='mc/mat'),
                                  dict(self.material, hash='0x456', source_name='splm/mat')]}]}
        result = port.review(self.log, self.root / 'review', bo3_root=self.bo3,
            source_loader=collision_loader, constants_planner=self.planner, catalogue=Catalogue())
        self.assertEqual(result['counts']['source_alias_conflict'], 1)
        self.assertNotIn('invalid_source', result['counts'])
        self.assertEqual(result['counts']['changed_gdts'], 0)
        self.assertEqual(self.gdt.read_bytes(), self.original)

    def test_reused_stock_definition_is_not_staged_as_an_owned_port(self):
        self.gdt.unlink()
        stock = self.bo3 / 'stock.gdt'
        stock.write_text('{"mat" ("material.gdf") {"materialType" "lit"}}')
        catalogue = Catalogue({'mat': [{'gdt_path': str(stock), 'own_fields': {'materialType': 'lit'},
            'effective_fields': {'materialType': 'lit', 'colorTint': '1 1 1 1'},
            'provenance': {'line': 1}, 'issues': []}]})
        result = self.review(catalogue=catalogue)
        self.assertEqual(result['counts']['existing_asset_review_required'], 1)
        self.assertEqual(result['counts']['changed_gdts'], 0)

    def test_large_shared_gdt_retains_only_requested_materials(self):
        shared = self.bo3 / 'shared.gdt'
        shared.write_text('{"mat" ("material.gdf") {"materialType" "lit"}' +
            ''.join('"unrelated_%d" ("material.gdf") {"materialType" "lit"}' % i for i in range(500)) + '}')
        index = port.TargetIndex([shared], Catalogue(), wanted_names={'mat'})
        self.assertEqual(set(index.by_name), {'mat'})
        self.assertEqual(len(index.lookup('mat')), 1)


if __name__ == '__main__':
    unittest.main()
