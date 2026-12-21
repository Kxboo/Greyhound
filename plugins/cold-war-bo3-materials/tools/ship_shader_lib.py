r"""Copy the shader include files the plugin's custom material types need, and that are not part of the stock Black Ops 3 mod tools, into bo3_techsets.

    python tools\ship_shader_lib.py [--check]

For every shader source in bo3_techsets\shaders_stable the #include closure is followed inside the Black Ops 3 install (local_paths.json "bo3", or CW_BO3).
A file is "stock" when the mod tools' own file list names it (share\raw\shaders_stable is compared with the list below: every name that starts with one
of OURS is ours); the others are copied next to the shader, same relative path, so a package can put them into any install.
--check: change nothing, exit 1 when a needed file is missing from bo3_techsets or differs from the install's copy.
"""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _local  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
SHIP = PLUGIN / 'bo3_techsets' / 'shaders_stable'
OURS = ('silver_cw_', 'cw_')          # name prefixes of include files written for the Cold War ports; everything else is the mod tools' own
INC = re.compile(r'^\s*#\s*include\s+"([^"]+)"', re.M)


def closure(start, roots):
    """every file reachable by #include from the start files -> {relative path: absolute path or None}"""
    seen, todo = {}, [(s.relative_to(SHIP).as_posix(), s) for s in start]
    while todo:
        rel, p = todo.pop()
        if rel in seen:
            continue
        seen[rel] = p
        if p is None:
            continue
        for inc in INC.findall(p.read_text(encoding='utf8', errors='replace')):
            cands = [(Path(rel).parent / inc).as_posix(), inc]          # relative to the including file, then to the shader root
            hit = next(((c, r / c) for c in cands for r in roots if (r / c).is_file()), None)
            todo.append(hit if hit else (cands[-1], None))
    return seen


def main():
    check = '--check' in sys.argv
    bo3 = Path(_local.folder('bo3')) / 'share' / 'raw' / 'shaders_stable'
    start = [p for p in SHIP.glob('*.hlsl')]
    found = closure(start, [SHIP, bo3])
    ours = {rel: p for rel, p in found.items() if Path(rel).name.startswith(OURS)}
    missing = sorted(rel for rel, p in found.items() if p is None)
    stock = sorted(rel for rel in found if rel not in ours and found[rel] is not None)
    bad = 0
    for rel, p in sorted(ours.items()):
        dst, src = SHIP / rel, bo3 / rel
        if not src.is_file():
            src = p
        data = src.read_bytes()
        if dst.is_file() and dst.read_bytes() == data:
            continue
        if check:
            print('differs from the install or missing in the plugin:', rel)
            bad += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        print('shipped', rel, len(data), 'bytes')
    print('%d shader sources, %d include files of ours (shipped), %d of the stock mod tools (not shipped), %d not found anywhere' % (len(start), len(ours) - len(start), len(stock), len(missing)))
    for rel in missing:
        print('   not found:', rel)
    if '--list' in sys.argv:
        for rel in stock:
            print('   stock:', rel)
    return 1 if bad or missing else 0


if __name__ == '__main__':
    sys.exit(main())
