"""The plugin as one zip another user drops into their Greyhound folder: rules, material database, custom material types, code. Nothing of this PC.

    cw_bo3.py share [--out DIR] [--with-tests]        ->  <out>/cold-war-bo3-materials_<version>.zip   (unzip into <Greyhound>/plugins/)

Left out: your own files (tools/local_paths.json), caches, the recorded test captures unless --with-tests. Before the zip is written every file
that goes in is searched for absolute paths (also inside .gz / .xz); one hit and nothing is written.
"""
import gzip
import json
import lzma
import re
import zipfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SKIP_DIRS = {'__pycache__', 'plugin_data', '.git'}
SKIP_FILES = {'local_paths.json', 'cw_material_db.json.gz'}          # the user's own paths; the database in its older, larger form
ABS = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z]:[\\/]{1,2}[\w .()_\-\\/]+')
TEXT = ('.py', '.json', '.md', '.txt', '.hlsl', '.h', '.techsetdef', '.bat', '.ps1')


def files(with_tests=False):
    for p in sorted(PLUGIN.rglob('*')):
        rel = p.relative_to(PLUGIN)
        if not p.is_file() or set(rel.parts[:-1]) & SKIP_DIRS or p.name in SKIP_FILES or p.suffix in ('.bak', '.pyc'):
            continue
        if rel.parts[0] == 'tests' and not with_tests:
            continue
        yield p, rel


def absolute_paths(p):
    """absolute paths written in a file that is about to be shared; code may show example paths in its doc strings only"""
    raw = p.read_bytes()
    if p.suffix == '.gz':
        raw = gzip.decompress(raw)
    elif p.suffix == '.xz':
        raw = lzma.decompress(raw)
    elif p.suffix not in TEXT:
        return []
    text = raw.decode('utf8', 'replace')
    if p.suffix == '.py':
        text = re.sub(r'[rR]?("""|\'\'\')[\s\S]*?\1', '', text)
    return [m.group(0)[:80] for m in ABS.finditer(text)]


def build(out_dir, with_tests=False, say=print):
    version = json.loads((PLUGIN / 'plugin.json').read_text(encoding='utf8')).get('version', '0')
    chosen = list(files(with_tests))
    bad = [(rel, hits[0]) for p, rel in chosen for hits in [absolute_paths(p)] if hits]
    if bad:
        for rel, hit in bad:
            say('absolute path in %s: %s' % (rel, hit))
        say('nothing was written: take the paths out first')
        return None
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    z = out / ('cold-war-bo3-materials_%s.zip' % version)
    with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as f:
        for p, rel in chosen:
            f.write(p, (Path('cold-war-bo3-materials') / rel).as_posix())
    say('%s: %d files, %.1f MB. Unzip into <Greyhound>/plugins/ (needs Python with numpy and Pillow).' % (z, len(chosen), z.stat().st_size / 2 ** 20))
    return z
