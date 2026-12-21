r"""Rebuild rules/cw_fxp_techset_keys.json: for each BO3 material type the fx props are written with, the GDT keys that feed each shader
parameter and texture (resolved from the techsetdefs and their #include chain). The resolver is the zm_silver port's techset_keys.py.

    python tools/build_fxp_keys.py [BO3_FOLDER]          (else CW_BO3, else "bo3" in tools/local_paths.json)
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _local import folder  # noqa: E402
_BO3 = folder('bo3', sys.argv[1] if len(sys.argv) > 1 else None, 'the Black Ops III folder')
import re, json, sys
from pathlib import Path

ROOT = _BO3 / 'share' / 'raw' / 'techsetdefs_stable'
INDEX = {p.stem: p for p in ROOT.rglob('*.techsetdef')}


def text_closure(name, seen=None):
    seen = seen if seen is not None else []
    if name in seen or name not in INDEX:
        return ''
    seen.append(name)
    t = INDEX[name].read_text(errors='ignore')
    out = ''
    for inc in re.findall(r'^#include "([^"]+)"', t, re.M):
        out += text_closure(inc, seen)
    return out + '\n' + t


def blocks(t, head):
    """Yield (name, body) for `head( "name" ) ... { body }` with balanced braces."""
    for m in re.finditer(head + r'\(\s*"([^"]+)"\s*\)', t):
        i = t.find('{', m.end())
        j = t.find(';', m.end())
        if i < 0 or (0 <= j < i and '.tweak' in t[m.end():j]):
            continue
        depth, k = 0, i
        while k < len(t):
            if t[k] == '{':
                depth += 1
            elif t[k] == '}':
                depth -= 1
                if depth == 0:
                    break
            k += 1
        yield m.group(1), t[i:k + 1]


def resolve(name):
    t = text_closure(name)
    params, textures = {}, {}
    for kind in ('float1', 'float2', 'float3', 'float4', 'Bool'):
        for p, body in blocks(t, kind):
            keys = re.findall(r'<([A-Za-z0-9_]+)', body.split('tweak')[0])
            if keys:
                params[p] = keys
    semantics = {}
    for p, body in blocks(t, 'Texture'):
        m = re.search(r'<\s*([A-Za-z0-9_]+)', body)
        if m:
            textures[p] = m.group(1)
            s = re.search(r'semantic = "([^"]+)"', body)
            semantics[p] = s.group(1) if s else None
    lit = None
    for p, body in blocks(t, 'Technique'):
        if p == 'lit':
            lit = body
    state = re.search(r'state = "([^"]+)"', lit or '')
    defines = re.findall(r'"([A-Z0-9_]+)"', (re.search(r'defines =([^\n]+)', lit or '') or [None, ''])[1])
    cat = re.findall(r'category = "([^"]+)"', re.search(r'Globals\(\)\s*\{[^}]*\}', INDEX[name].read_text(errors='ignore')).group(0))
    return dict(params=params, textures=textures, texture_semantics=semantics, category=cat[0] if cat else None,
                lit_state=state.group(1) if state else None, lit_defines=defines)


TYPES = ('cw_fxp_scroll_transparent', 'cw_fxp_portal_transparent', 'cw_fxp_portal_transparent_nocull', 'lit_emissive_scroll_3layer',
         'lit_emissive_scroll_2layer', 'lit_emissive_scroll', 'lit_emissive_scroll_2layer_transparent')
if __name__ == '__main__':
    _out = {}
    for _n in TYPES:
        if _n not in INDEX:
            print('!! %s is not in %s: install the custom types of the plugin (bo3_techsets) first' % (_n, ROOT))
            continue
        _r = resolve(_n)
        _out[_n] = {k: _r[k] for k in ('params', 'textures', 'texture_semantics', 'category')}
    _f = Path(__file__).resolve().parents[1] / 'rules' / 'cw_fxp_techset_keys.json'
    _f.write_text(json.dumps(dict(schema='cw-fxp-techset-keys-v1', note='BO3 techsetdef parameter -> GDT keys, texture slot -> GDT key + semantic (tools/build_fxp_keys.py)', types=_out), indent=0), encoding='utf8')
    print('wrote', _f, len(_out), 'types')
