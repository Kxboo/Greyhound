"""2026-12-05 regression: Nuketown's export made the terrain with a stand-in, so it kept its working files (11.2 GB) to be resumed; the later
`cw_bo3.py patch` made the terrain properly but never released them. patch.export_work: the export's own package complete -> the working
files go; a part still missing, or only a renamed copy patched -> kept and said with the size."""
import json, shutil, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import patch, mapexport


def export(tmp, tag, parts_not_made, missing_note=False):
    out = tmp / tag / '20261204_170243_bo3_map'
    work = tmp / 'work' / ('%s_%s' % (out.name, tag))
    (work / 'models').mkdir(parents=True)
    (work / 'models' / 'big.bin').write_bytes(b'x' * 4096)
    (out / 'parts').mkdir(parents=True)
    (out / 'parts' / mapexport.POINTER).write_text(str(work), encoding='utf8')
    (out / 'job.json').write_text(json.dumps(dict(name='mp_x')), encoding='utf8')
    own = out / 'mp_x_bo3_package'
    (own / 'report').mkdir(parents=True)
    (own / 'report' / 'map_report.json').write_text(json.dumps(dict(parts={p: True for p in mapexport.PARTS}, parts_not_made=parts_not_made)), encoding='utf8')
    if missing_note:
        (own / 'notes').mkdir()
        (own / 'notes' / 'missing_parts.txt').write_text('TERRAIN\n')
    copy = out / 'zm_x_bo3_package'
    copy.mkdir()
    return out, work, own, copy


tmp = Path(tempfile.mkdtemp(prefix='patch_export_work_'))
try:
    checks = []
    out, work, own, copy = export(tmp, 'complete', [])
    said = []
    line = patch.export_work(own, said.append)
    checks.append(('complete export: working files removed', not work.exists() and not (out / 'parts' / mapexport.POINTER).exists() and 'removed' in (line or '')))
    out, work, own, copy = export(tmp, 'standin', [dict(part='terrain', why='STAND-IN')], missing_note=True)
    said = []
    line = patch.export_work(own, said.append)
    checks.append(('part still missing: kept and said', work.is_dir() and any('still keeps its working files' in s and 'terrain' in s for s in said) and 'KEPT' in (line or '')))
    said = []
    line = patch.export_work(copy, said.append)          # a renamed copy patched: the export's own package decides (still missing)
    checks.append(('renamed copy patched: the own package decides', work.is_dir() and 'KEPT' in (line or '')))
    out2 = tmp / 'nopointer' / 'run'
    (out2 / 'pkg').mkdir(parents=True)
    checks.append(('no kept working files: nothing said', patch.export_work(out2 / 'pkg', said.append) is None))
    for name, ok in checks:
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
    if not all(ok for _, ok in checks):
        sys.exit(1)
    print('all ok')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
