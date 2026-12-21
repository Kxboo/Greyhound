r"""Where the development tools find folders that are not part of the plugin. Nothing is written into the scripts:
  1. the command line argument, 2. the environment variable CW_<KEY>, 3. tools\local_paths.json (your own file, not shared), else a message.
Keys: techset_map (the review folder build_rules.py / test_parity.py read), cw_probe (the offline reader folder build_material_db.py reads)."""
import json, os, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def folder(key, arg=None, what=''):
    if arg:
        return Path(arg)
    v = os.environ.get('CW_' + key.upper())
    f = HERE / 'local_paths.json'
    if not v and f.is_file():
        v = json.loads(f.read_text(encoding='utf8')).get(key)
    if not v:
        sys.exit('%s not given: pass it as an argument, set CW_%s, or put {"%s": "<folder>"} in %s%s' % (key, key.upper(), key, f, ' (' + what + ')' if what else ''))
    return Path(v)
