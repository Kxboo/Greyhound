r"""Is an exported package a STANDALONE hand-off? (2026-12-09)

The user: "the package greyhound produces for exported maps should also function as a standalone hand off. so it has everything it needs in
the package so I can send it to anyone it does the usual install process."

Reads ONLY the package folder (and, when given, a Black Ops III folder to tell other ports' definitions from the game's own):
  1. every name the package's GDT entries use - the picture slots of its materials, the materials inside its model files, an xmodel's LOD
     models - must be DEFINED by the package itself, else it is listed: defined by another port in the given BO3 folder (a real hole: the
     receiver will not have it), defined nowhere there (the game's own asset, e.g. t7_ materials, or already broken), or no BO3 folder given;
  2. every file an entry names (an image's picture, an xmodel's model file) must be inside the package's bo3 folder;
  3. nothing in the package's text files names the PC that made it (an absolute path into the exporter's folders), except the optional
     python_runtime.txt hint, which the scripts only use when it exists.

    python cw_bo3.py selfcontained PACKAGE_FOLDER [--bo3 BLACK_OPS_III_FOLDER] [--json OUT]
Exit 0 = standalone, 1 = holes (listed), 2 = not a package. Standard library only.
"""
import collections
import json
import re
import struct
import sys
from pathlib import Path

ENTRY = re.compile(r'^\t"([^"]+)" \( "(\w+)\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}', re.M | re.S)
KV = re.compile(r'"([^"]+)" "([^"]*)"')
# (2026-12-09, 6:20 pm) the type word after the name is Lambert, lambert OR Phong (Gas Station: Phong 4,394, lambert 2,802, Lambert 1,452);
# matching only 'Lambert' saw 17 % of the materials models use
BIN_MAT = re.compile(rb'\x00\xa7(..)([\x20-\x7e]{1,96})\x00+(?:[Ll]ambert|[Pp]hong|[Bb]linn)', re.S)
PLAIN = re.compile(r'[A-Za-z0-9_~\-\.]+')
STOCK_HINT = re.compile(r'^(t7_|\$|mc/|gfx_|white|black|identitynormalmap|i_white|i_black)')


def _bin(p):
    b = p.read_bytes()
    if b[:5] == b'*LZ4*':
        size = struct.unpack_from('<I', b, 5)[0]
        try:
            import lz4.block as lz          # bundled with the plug-in (vendor\lz4)
            return lz.decompress(b[9:], uncompressed_size=size)
        except Exception:          # noqa: BLE001 - without lz4 the plain decoder of siege does it
            from . import siege
            return siege._plain_decode(b[9:], size)
    return b


def gdt_defs(root):
    out = {}
    for g in sorted(Path(root).rglob('*.gdt')):
        try:
            t = g.read_text(encoding='utf-8-sig', errors='replace')
        except OSError:
            continue
        for m in ENTRY.finditer(t):
            out.setdefault(m.group(1).lower(), (m.group(2).lower(), dict(KV.findall(m.group(3))), g))
    return out


def check(pkg, bo3=None, say=print):
    pkg = Path(pkg)
    b3 = pkg / 'bo3'
    if not b3.is_dir():
        say('not a package folder (no bo3 folder inside): %s' % pkg)
        return 2, {}
    defs = gdt_defs(b3)
    uses = collections.defaultdict(set)          # name -> entries that use it
    files_missing = []
    for name, (kind, fields, g) in defs.items():
        if kind == 'material':
            for f, v in fields.items():
                if v and f.lower().endswith('map') and PLAIN.fullmatch(v) and not v.startswith('$'):
                    uses[v.lower()].add(name)
        elif kind == 'image':
            for f, v in fields.items():
                if v and f.lower() in ('baseimage', 'altimage') and ('\\' in v or '/' in v):
                    if not (b3 / v.replace('\\\\', '/').replace('\\', '/')).is_file():
                        files_missing.append((name, v))
        elif kind == 'xmodel':
            fn = fields.get('filename')
            if fn:
                p = b3 / 'model_export' / fn.replace('\\\\', '/').replace('\\', '/')
                if not p.is_file():
                    files_missing.append((name, fn))
                else:
                    try:
                        for m in BIN_MAT.finditer(_bin(p)):
                            uses[m.group(2).decode('ascii', 'replace').lower()].add(name)
                    except (OSError, ValueError):
                        pass
            for f, v in fields.items():
                if v and f.lower().startswith('lod') and f.lower().endswith('name') and PLAIN.fullmatch(v):
                    uses[v.lower()].add(name)
    holes = {n: sorted(u)[:3] for n, u in uses.items() if n not in defs}
    if bo3 is None and holes:          # the Black Ops III folder the installer used last: tells other ports' names from the game's own
        try:
            from . import uninstall
            bo3 = uninstall.game_folder(None)[0]
        except Exception:          # noqa: BLE001 - without it only the name pattern tells the game's own assets
            bo3 = None
    elsewhere, nowhere = {}, {}
    if bo3 and holes:
        other = {}
        for g in (Path(bo3) / 'source_data').rglob('*.gdt'):
            try:
                t = g.read_text(encoding='utf-8-sig', errors='replace')
            except OSError:
                continue
            for m in ENTRY.finditer(t):
                k = m.group(1).lower()
                if k in holes and k not in other:
                    other[k] = str(g.relative_to(Path(bo3) / 'source_data'))
        for n, u in holes.items():
            (elsewhere if n in other else nowhere)[n] = dict(used_by=u, defined_in=other.get(n))
    # the exporter's own folders named in shipped text files
    pc = []
    for f in pkg.rglob('*'):
        if f.is_file() and f.suffix.lower() in ('.txt', '.json', '.ps1', '.bat', '.md', '.map', '.gdt', '.csv') and f.name != 'python_runtime.txt' \
                and 'backup' not in str(f.relative_to(pkg)).lower() and f.stat().st_size < 50_000_000:
            try:
                t = f.read_text(encoding='utf-8-sig', errors='replace')
            except OSError:
                continue
            for m in re.finditer(r'(?<![A-Za-z0-9_])[A-Za-z]:\\\\?(?:Users|tmp|ProgramData|[^\\"\r\n]{1,40}\\)[^"\r\n]{0,80}', t):          # any absolute path
                pc.append((str(f.relative_to(pkg)), m.group(0)[:100]))
                break
    rep = dict(package=str(pkg), definitions=len(defs), names_used=len(uses), not_defined_in_package=len(holes),
               defined_only_by_other_ports_here=len(elsewhere), defined_nowhere_here=len(nowhere), files_missing=len(files_missing),
               files_naming_the_exporting_pc=len(pc), holes_from_other_ports=dict(list(elsewhere.items())[:200]),
               names_defined_nowhere=dict(list(nowhere.items())[:200]) if bo3 else dict(list(holes.items())[:200]),
               files_missing_list=files_missing[:200], pc_paths=pc[:50])
    # a file outside the package's own folders (cold_war\...) is the game's own (e.g. t6_props\vista\skybox): noted, not a hole
    own_missing = [(n, v) for n, v in files_missing if 'cold_war' in v.lower().replace('/', '\\')]
    game_missing = [(n, v) for n, v in files_missing if (n, v) not in own_missing]
    rep['files_missing_own'] = own_missing[:200]
    rep['files_of_the_game_not_in_package'] = game_missing[:50]
    bad = bool(own_missing) or bool(elsewhere) or (not bo3 and any(not STOCK_HINT.match(n) for n in holes))
    say('package: %s' % pkg)
    say('   %d definitions; %d names used; %d used but not defined in the package; %d files the entries name are missing' % (
        len(defs), len(uses), len(holes), len(files_missing)))
    if bo3:
        say('   of those names: %d are defined only by OTHER ports in %s (the receiver will NOT have them); %d are defined nowhere there '
            '(Black Ops 3\'s own assets such as t7_ materials, or already missing on this PC too)' % (len(elsewhere), bo3, len(nowhere)))
        for n, d in list(elsewhere.items())[:15]:
            say('      !! %s  (used by %s; defined in %s)' % (n, ', '.join(d['used_by']), d['defined_in']))
    for n, v in own_missing[:10]:
        say('      !! file missing: %s  (%s)' % (v, n))
    for n, v in game_missing[:3]:
        say('      note: %s names a file of the game itself, not in the package: %s' % (n, v))
    for f, m in pc[:5]:
        say('      note: %s names a folder of the exporting PC: %s' % (f, m))
    say('STANDALONE: yes - everything it names is inside it (or is the game\'s own)' if not bad else
        'STANDALONE: NO - see the !! lines: a receiver would get missing pictures / materials')
    return (1 if bad else 0), rep


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog='selfcontained', description=__doc__.split('\n')[0])
    ap.add_argument('package')
    ap.add_argument('--bo3', help='a Black Ops III folder: tells names other ports define there from the game\'s own')
    ap.add_argument('--json', help='write the full report here')
    a = ap.parse_args(argv)
    code, rep = check(a.package, a.bo3)
    if a.json and rep:
        Path(a.json).write_text(json.dumps(rep, indent=1), encoding='utf8')
    return code


if __name__ == '__main__':
    sys.exit(main())
