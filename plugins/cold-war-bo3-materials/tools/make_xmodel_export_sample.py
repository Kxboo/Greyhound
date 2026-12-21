r"""Make a model export in Black Ops 3's own model formats from a captured CAST export, to test the plugin's XMODEL_BIN / XMODEL_EXPORT path
without the game running.

    python tools\make_xmodel_export_sample.py <captured model folder ...> --out <folder> [--bo3 <Black Ops III folder>]

For each model folder (the layout Greyhound writes: <model>[_LOD<n>].cast, _images, _mat_info) a folder of the same name is written with
    <model>_LOD<n>.XMODEL_EXPORT     the model text, made from the CAST file by cwbo3\cast.py (the code Greyhound's own writer was copied from)
    <model>_LOD<n>.XMODEL_BIN        made from that text by Black Ops 3's own converter, bin\export2bin.exe
    _images, _mat_info               copied as they are
and NO .cast file: what a Greyhound export with XMODEL_BIN and XMODEL_EXPORT switched on contains. It is not a Greyhound export - the mesh comes
through cast.py, not through Greyhound's XMODEL writer - so it proves the plugin's handling of these files, not Greyhound's writing of them.
The Black Ops III folder comes from --bo3, CW_BO3 or tools\local_paths.json ("bo3").
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import _local  # noqa: E402
from cwbo3 import cast  # noqa: E402


def main():
    a = sys.argv[1:]
    out = Path(a[a.index('--out') + 1])
    bo3 = _local.folder('bo3', a[a.index('--bo3') + 1] if '--bo3' in a else None)
    folders = [Path(x) for i, x in enumerate(a) if not x.startswith('--') and (i == 0 or a[i - 1] not in ('--out', '--bo3'))]
    exe = bo3 / 'bin' / 'export2bin.exe'
    if not exe.is_file():
        sys.exit('export2bin.exe not found in %s' % (bo3 / 'bin'))
    for src in folders:
        dst = out / src.name
        if dst.exists():
            shutil.rmtree(dst)
        dst.mkdir(parents=True)
        levels = 0
        for f in sorted(src.iterdir()):
            m = cast.NAME.match(f.name)
            if not m:
                continue
            res = cast.to_export(str(f))
            if res is None:
                continue
            (dst / ('%s_LOD%d.XMODEL_EXPORT' % (m['name'], int(m['n'] or 0)))).write_text(res[0], encoding='utf8', newline='\n')
            levels += 1
        for sub in ('_images', '_mat_info'):
            if (src / sub).is_dir():
                shutil.copytree(src / sub, dst / sub)
        r = subprocess.run([str(exe), '/nt=4', '*.XMODEL_EXPORT'], cwd=str(dst), capture_output=True, text=True, errors='replace')
        bins = len(list(dst.glob('*.XMODEL_BIN')))
        print('%-40s %d levels as text, %d converted by export2bin%s' % (src.name, levels, bins, '' if bins == levels else '  <- ' + (r.stdout + r.stderr).strip()[-200:]))


if __name__ == '__main__':
    main()
