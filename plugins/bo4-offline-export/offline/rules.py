"""The BO3 side of the translation, as data (rules/bo3_rules.json, rebuilt by tools/build_rules.py) plus the few
functions that describe a BO4 material. docs: README.md "How a material is translated"."""
import gzip
import json
import os
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent

# BO4's engine default images. A material slot left at one of these is not authored.
DEFAULT_NAMES = {'$white_gloss', '$white_specular', '$white_ao', '$occlusion', '$reveal', '$gloss', '$black_thickness', '$thickness', '$specular_mask', '$gray',
                 '$spec_simple', '$occlusion_50', '$black', '$thickness_base', '$black_reveal', '$white_thickness', '$height', '$occlusion_black', '$half_reveal',
                 '$gray_32_one_channel', '$white_reveal', '$normal', '$white_diffuse', '$black_color', '$identitynormalmap', '$black_specular', '$color'}


def h(name):
    """BO4's asset-name hash: FNV-1a 64 of the lower-cased name, top bit cleared."""
    v = 0xcbf29ce484222325
    for c in name.lower().replace('\\', '/').encode():
        v = ((v ^ c) * 0x100000001b3) & 0xffffffffffffffff
    return v & 0x7fffffffffffffff


DEFAULTS = {f'bo4img:{h(n):x}' for n in DEFAULT_NAMES}


def authored(r):
    """slot -> image for the slots a BO4 material really authors (engine defaults and flat colours left out)"""
    out = {}
    for slot, s in r.get('slots', {}).items():
        i = s['image'].split('|')[0].replace(':invert', '')
        if i.startswith('bo4img:') and 'solid:' not in i and i not in DEFAULTS:
            out[slot] = i
    return out


def signature(r):
    return r.get('family', '?') + ' | ' + ' '.join(sorted(authored(r)))


class Rules:
    def __init__(self, path=None):
        data = json.loads(Path(path or PLUGIN / 'rules' / 'bo3_rules.json').read_text(encoding='utf-8'))
        if data.get('schema') != 'bo4-offline-rules-v1':
            raise ValueError('rules/bo3_rules.json has an unknown schema; rebuild it with tools/build_rules.py')
        self.tech = {n: {i: {'property': v[0], 'default': v[1], 'semantic': v[2]} for i, v in inputs.items()} for n, inputs in data['techsets'].items()}
        self.stock = set(data['stock'])
        self.stock_builtins = data['stock_builtins']
        self.gdt_fields = data['gdt_fields']
        self.input_semantics = data['input_semantics']
        self.bindings = data['bindings']
        self.learned = data['learned']
        self.code_images = set(self.learned.get('bo3_code_images', []))
        self.default_by_hash = {f'bo4img:{h(n):x}': n for n in DEFAULT_NAMES | self.code_images}


def load_names():
    """BO4 stores asset names as hashes. Every name in rules/known_names.txt.gz and in any names\\*.txt of the plugin's
    data folder (one name per line) is hashed, so an asset whose name is known is exported under it; the rest keep
    their hash (xmodel_<hash>, i_<hash>)."""
    names = set()
    packed = PLUGIN / 'rules' / 'known_names.txt.gz'
    if packed.is_file():
        with gzip.open(packed, 'rt', encoding='utf-8') as f:
            names |= {line.strip() for line in f if line.strip()}
    data = os.environ.get('GREYHOUND_PLUGIN_DATA')
    for folder in ([Path(data) / 'names'] if data else []) + [PLUGIN / 'names']:
        if folder.is_dir():
            for p in folder.glob('*.txt'):
                names |= {line.strip().lower() for line in p.read_text(encoding='utf-8', errors='replace').splitlines() if line.strip()}
    by_hash = {}
    for n in names:
        by_hash[f'{h(n):x}'] = n
    return by_hash
