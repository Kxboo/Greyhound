"""(2026-12-17, mp_hijacked_rm: the export stopped with "NameError: name 'cap_no_terrain' is not defined" after a cleanup left one use of a
removed name behind) every function of the plug-in's modules only reads names it, its module or Python itself defines."""
import ast
import builtins
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]


def binds(node):
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            out.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, ast.arg):
            out.add(n.arg)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            out.update((a.asname or a.name).split('.')[0] for a in n.names)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            out.add(n.name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            out.update(n.names)
    return out


bad = []
files = sorted((HERE / 'cwbo3').glob('*.py')) + [HERE / 'cw_bo3.py']
for f in files:
    tree = ast.parse(f.read_text(encoding='utf8'))
    module = set(dir(builtins)) | {'__file__', '__name__', '__doc__', '__spec__', '__builtins__'}
    for n in tree.body:
        module |= {n.name} if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else binds(n)
    for fn in [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        local = binds(fn)
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in local and n.id not in module:
                bad.append('%s %s:%d %s' % (f.name, fn.name, n.lineno, n.id))
for b in bad:
    print('BAD  name never defined: ' + b)
print('ok   %d files: every function reads only names that exist' % len(files) if not bad else '%d bad' % len(bad))
sys.exit(1 if bad else 0)
