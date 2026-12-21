"""Metadata identity, dependency separation, conflict and intake-bound tests."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] /
                       'tools/black_ops_4/materials'))
import bo4_model_material_source as source


class ModelMaterialSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def fixture(self, model='model', target='mtl_test', name='mc/test',
                extra='', bindings='colorMap,image_c', constants=None, confidence=True):
        path = self.root / model / '_mat_info' / (target + '.txt')
        path.parent.mkdir(parents=True, exist_ok=True)
        text = (('Name: ' + name + '\n') if name is not None else '')
        text += 'Techset: mc/lit#1234\n\n'
        if confidence:
            text += ('SettingsConfidence: native_named_constant_bindings\n'
                     'ColorConstantsEncoding: native_linear_float_no_srgb_conversion\n')
        text += 'AnonymousShaderScales: not_decoded\n' + extra
        text += '\nsemantic,image_name\n' + bindings + '\n'
        text += '\nname,type,x,y,z,w\n'
        text += constants if constants is not None else 'colorTint,float3,0.1,0.2,0.3,0\n'
        path.write_text(text, encoding='utf-8')
        return path

    def image(self, model='model', target='mtl_test', image='image_c.png'):
        path = self.root / model / '_images' / target / image
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'image payload must not be read')
        return path.resolve()

    def test_width_identity_and_provenance_with_missing_image(self):
        path = self.fixture()
        doc = source.load_model_source(self.root)
        self.assertEqual([], doc['failures'])
        row = doc['materials'][0]
        self.assertEqual([0.1, 0.2, 0.3], row['constants']['colorTint']['values'])
        self.assertEqual('0', row['constants']['colorTint']['raw_values'][-1])
        self.assertEqual('0x{:X}'.format(source._identity('mc/test')), row['hash'])
        self.assertEqual('0xa0ab1041', row['images'][0]['semantic'])
        self.assertEqual('missing_image', row['image_dependency_issues'][0]['status'])
        self.assertEqual('absent_from_txt', row['binding_uv_state'])
        self.assertEqual('native_named_constant_bindings', row['settings_confidence'])
        self.assertEqual('native_linear_float_no_srgb_conversion', row['color_constants_encoding'])
        self.assertEqual(row['color_constants_encoding'], row['constants_encoding'])
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), row['source_files'][0]['sha256'])
        self.assertEqual(1, doc['captured_materials'])

    def test_exact_native_hash_and_xmaterial_fallback(self):
        # Independent published FNV-1a vector; mask only after computing 64 bits.
        self.assertEqual(0xA430D84680AABD0B & source.MASK60, source._identity('hello'))
        self.fixture(name=None, target='xmaterial_ABC')
        row = source.load_model_source(self.root)['materials'][0]
        self.assertEqual('0xABC', row['hash'])
        self.assertEqual('xmaterial_ABC', row['target_name'])
        self.fixture(model='b', target='splm_variant', name='splm/Test')
        doc = source.load_model_source(self.root)
        self.assertEqual({'splm_variant', 'xmaterial_ABC'}, {v['target_name'] for v in doc['materials']})
        self.assertNotEqual(source._identity('splm/Test'), source._identity('splm/test'))

    def test_unknown_confidence_remains_unknown(self):
        self.fixture(confidence=False)
        row = source.load_model_source(self.root)['materials'][0]
        self.assertIsNone(row['settings_confidence'])
        self.assertIsNone(row['color_constants_encoding'])

    def test_native_name_is_hashed_exactly_without_case_or_space_folding(self):
        self.fixture(name='MC/Test ')
        row = source.load_model_source(self.root)['materials'][0]
        self.assertEqual('MC/Test ', row['source_name'])
        self.assertEqual(f'0x{source._identity("MC/Test "):X}', row['hash'])

    def test_missing_model_metadata_is_visible(self):
        model = self.root / 'model'
        model.mkdir()
        (model / 'model_LOD0.cast').write_bytes(b'never read')
        self.assertEqual('missing_model_metadata',
                         source.load_model_source(self.root)['failures'][0]['status'])
        (model / '_mat_info').mkdir()
        self.assertEqual('missing_model_metadata',
                         source.load_model_source(self.root)['failures'][0]['status'])

    def test_sections_can_be_reversed_without_binding_as_constant(self):
        path = self.fixture()
        path.write_text('Name: mc/test\nTechset: mc/lit\n'
                        'name,type,x,y,z,w\nvalue,float2,1,2,0,0\n\n'
                        'semantic,image_name\ncolorMap,image_c\n')
        row = source.load_model_source(self.root)['materials'][0]
        self.assertEqual({'value'}, set(row['constants']))
        self.assertEqual([1, 2], row['constants']['value']['values'])

    def test_all_declared_widths_and_uppercase_image_extension(self):
        self.fixture(constants='a,float,1,0,0,0\nb,float2,1,2,0,0\n'
                               'c,float3,1,2,3,0\nd,float4,1,2,3,4\n')
        image = self.image(image='image_c.PNG')
        row = source.load_model_source(self.root)['materials'][0]
        self.assertEqual([1, 2, 3, 4], [len(v['values']) for v in row['constants'].values()])
        self.assertEqual(str(image), row['images'][0]['source_file'])

    def test_missing_image_issue_keeps_original_model_witness(self):
        self.fixture()
        self.fixture(model='b')
        self.image(model='b')
        row = source.load_model_source(self.root)['materials'][0]
        self.assertEqual(['model'], row['image_dependency_issues'][0]['model_names'])

    def test_no_image_mode_never_inspects_image_paths(self):
        self.fixture()
        original = source._child

        def guard(root, parent, name):
            path = parent / name
            self.assertNotIn('_images', path.parts)
            return original(root, parent, name)

        with patch.object(source, '_child', guard):
            row = source.load_model_source(self.root, resolve_images=False)['materials'][0]
        self.assertFalse(row['image_dependencies_checked'])
        self.assertEqual('image_c', row['images'][0]['image_name'])
        self.assertFalse(row['images'][0]['candidate_files'])
        self.assertFalse(row['image_dependency_issues'])

    def test_selected_checks_all_metadata_but_only_selected_image_paths(self):
        self.fixture(model='chosen', name='mc/chosen')
        self.fixture(model='unselected', name='mc/unselected', target='other')
        original = source._child

        def guard(root, parent, name):
            path = parent / name
            if '_images' in path.parts:
                self.assertNotIn('unselected', path.parts)
            return original(root, parent, name)

        with patch.object(source, '_child', guard):
            doc = source.load_model_source(self.root, ['mc/chosen'])
        self.assertEqual(2, len(doc['source_files']))
        self.assertEqual(1, len(doc['materials']))
        self.assertTrue(doc['materials'][0]['image_dependencies_checked'])
        self.fixture(model='unselected', name='mc/chosen', target='other',
                     constants='colorTint,float3,1,1,1,0\n')
        doc = source.load_model_source(self.root, ['mc/chosen'], resolve_images=False)
        self.assertFalse(doc['materials'])
        self.assertTrue(any(f['status'] == 'conflicting_material' for f in doc['failures']))

    def test_dedup_folders_and_multiple_candidates_without_payload_reads(self):
        self.fixture()
        self.fixture(model='b')
        a = self.image()
        b = self.image(model='b')
        original = Path.open

        def guard(path, *args, **kwargs):
            self.assertEqual('.txt', path.suffix)
            return original(path, *args, **kwargs)

        with patch.object(Path, 'open', guard):
            doc = source.load_model_source(self.root)
        self.assertEqual(2, doc['captured_materials'])
        self.assertEqual(1, doc['selected_materials'])
        row = doc['materials'][0]
        self.assertEqual(['b', 'model'], row['model_names'])
        self.assertEqual(2, len(row['source_files']))
        self.assertEqual({str(a), str(b)}, set(row['images'][0]['candidate_files']))
        self.assertNotIn('source_file', row['images'][0])

    def test_unique_image_builtin_and_unresolved_semantics(self):
        self.fixture(bindings='strangeRole,image_c\nunk_semantic_0xAB,$white_reveal')
        image = self.image()
        row = source.load_model_source(self.root)['materials'][0]
        self.assertEqual(str(image), row['images'][0]['source_file'])
        self.assertEqual('strangeRole', row['images'][0]['semantic'])
        self.assertEqual('0xab', row['images'][1]['semantic'])
        self.assertTrue(row['images'][1]['builtin'])
        self.assertFalse(row['image_dependency_issues'])

    def test_conflicting_identity_is_excluded_with_full_witnesses(self):
        self.fixture()
        self.fixture(model='b', target='alternate_alias', constants='colorTint,float3,1,1,1,0\n')
        doc = source.load_model_source(self.root)
        self.assertFalse(doc['materials'])
        failure = doc['failures'][0]
        self.assertEqual('source_identity', failure['key_kind'])
        self.assertEqual(2, len(failure['witnesses']))
        self.assertIn('constants', failure['witnesses'][0])

    def test_conflicting_target_is_case_insensitive(self):
        self.fixture()
        self.fixture(model='b', target='MTL_TEST', name='mc/other')
        doc = source.load_model_source(self.root)
        self.assertFalse(doc['materials'])
        self.assertEqual('target_name', doc['failures'][0]['key_kind'])
        self.assertEqual('source_alias_conflict', doc['failures'][0]['status'])

    def test_unrelated_conflicts_are_counted_outside_selected_failures(self):
        self.fixture(model='chosen', name='mc/chosen', target='chosen_material')
        self.fixture(model='a')
        self.fixture(model='b', name='splm/test')
        doc = source.load_model_source(self.root, ['mc/chosen'], resolve_images=False)
        self.assertFalse(doc['failures'])
        self.assertEqual(1, doc['unselected_failures'])
        self.assertEqual({'source_alias_conflict': 1}, doc['unselected_failure_counts'])
        doc = source.load_model_source(self.root, ['mc/test'], resolve_images=False)
        self.assertEqual('source_alias_conflict', doc['failures'][0]['status'])
        self.assertEqual(2, len(doc['failures'][0]['witnesses']))

    def test_identical_identity_different_target_aliases_are_preserved(self):
        self.fixture()
        self.fixture(model='b', target='splm_mtl_test')
        doc = source.load_model_source(self.root)
        self.assertEqual(2, len(doc['materials']))
        self.assertFalse(doc['failures'])

    def test_malformed_rows_rejected(self):
        for contents in ('value,float2,1\n', 'value,float,NaN\n',
                         'value,float3,1,2,3,inf\n', 'value,int,1\n',
                         'value,float,1\nvalue,float,2\n', 'value,float,nope\n'):
            with self.subTest(contents=contents):
                self.fixture(constants=contents)
                doc = source.load_model_source(self.root)
                self.assertFalse(doc['materials'])
                self.assertEqual('invalid_source', doc['failures'][0]['status'])

    def test_duplicate_semantic_aliases_rejected(self):
        self.fixture(bindings='colorMap,image_c\nunk_semantic_0xA0AB1041,other')
        self.assertFalse(source.load_model_source(self.root)['materials'])

    def test_unknown_headers_retained_but_headers_in_sections_rejected(self):
        self.fixture(extra='NewNativeEvidence: untouched\n')
        self.assertEqual('untouched', source.load_model_source(self.root)['materials'][0]
                         ['metadata']['NewNativeEvidence'])
        self.fixture(bindings='Name: replacement')
        self.assertFalse(source.load_model_source(self.root)['materials'])

    def test_selection_empty_absent_and_hash(self):
        self.fixture()
        identity = source._identity('mc/test')
        for selector in (identity, f'0x{identity:X}', f'{identity:x}', 'mc/test', 'mtl_test',
                         f'black_ops_4:material:{identity:x}'):
            self.assertEqual(1, len(source.load_model_source(self.root, [selector])['materials']))
        self.assertFalse(source.load_model_source(self.root, [])['materials'])
        self.assertEqual('selection_absent', source.load_model_source(self.root, ['absent'])['failures'][0]['status'])
        with self.assertRaises(ValueError):
            source.load_model_source(self.root, 'mtl_test')

    def test_unsafe_image_and_outside_symlink_rejected(self):
        for image in ('../escape', 'C:\\escape', '..', 'NUL', 'x:stream'):
            self.fixture(bindings='colorMap,' + image)
            self.assertFalse(source.load_model_source(self.root)['materials'])
        with tempfile.TemporaryDirectory() as outside:
            link = self.root / 'outside'
            try:
                link.symlink_to(outside, target_is_directory=True)
            except OSError:
                return  # Windows may prohibit creating symlinks for this user.
            with self.assertRaises(ValueError):
                source.load_model_source(self.root)

    def test_size_count_and_total_bounds(self):
        self.fixture()
        with patch.object(source, 'MAX_METADATA_BYTES', 8):
            doc = source.load_model_source(self.root)
            self.assertEqual('invalid_source', doc['failures'][0]['status'])
        for bound in ('MAX_TOTAL_BYTES', 'MAX_METADATA_FILES', 'MAX_MODELS',
                      'MAX_DIRECTORY_ENTRIES'):
            with self.subTest(bound=bound), patch.object(source, bound, 0):
                with self.assertRaises(ValueError):
                    source.load_model_source(self.root)
        with patch.object(source, 'MAX_CONSTANTS', 0):
            self.assertFalse(source.load_model_source(self.root)['materials'])
        with patch.object(source, 'MAX_IMAGES', 0):
            self.assertFalse(source.load_model_source(self.root)['materials'])

    def test_inventory_is_stable_and_changes_when_metadata_changes(self):
        self.fixture()
        first = source.load_model_source(self.root)['inventory_digest']
        self.assertEqual(first, source.load_model_source(self.root)['inventory_digest'])
        self.fixture(constants='colorTint,float3,1,1,1,0\n')
        self.assertNotEqual(first, source.load_model_source(self.root)['inventory_digest'])

    def test_root_ancestor_change_is_rejected_at_end(self):
        self.fixture()
        with patch.object(source, '_root_snapshot', side_effect=[['before'], ['after']]):
            with self.assertRaisesRegex(ValueError, 'ancestor identity'):
                source.load_model_source(self.root, resolve_images=False)


if __name__ == '__main__':
    unittest.main()
