"""(2026-12-20, the user: "plugins should be adaptive anyway") The material engine takes rules from other plug-ins without knowing them:
a plug-in's plugin.json lists "cwbo3_plan_hooks": ["module:function"], convert.plan runs them after its own rules, a hook that cannot be
loaded is said loudly and left out, and the engine's own code names no other plug-in's kind of asset. Made-up plug-ins in a temporary folder."""
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import convert  # noqa: E402

bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    for name, manifest, files in (
            ('a_good', {'id': 'a_good', 'cwbo3_plan_hooks': ['hooks_a_20261220:tag']},
             {'hooks_a_20261220.py': 'def tag(q, m):\n    q = dict(q)\n    q["tagged_by"] = "a_good"\n    return q\n'}),
            ('b_broken', {'id': 'b_broken', 'cwbo3_plan_hooks': ['no_such_module_20261220:fn']}, {}),
            ('c_none', {'id': 'c_none'}, {})):
        (root / name).mkdir()
        (root / name / 'plugin.json').write_text(json.dumps(manifest), encoding='utf8')
        for fn, text in files.items():
            (root / name / fn).write_text(text, encoding='utf8')
    before = list(convert.PLAN_HOOKS)
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        hooks = list(convert.plan_hooks(root))
    new = [h for h in hooks if h not in before]
    check(len(new) == 1 and new[0].__name__ == 'tag', 'the one loadable hook is taken (%s)' % [h.__name__ for h in new])
    check('b_broken' in said.getvalue() and 'NOT loaded' in said.getvalue(), 'a hook that cannot be loaded is said loudly: %s' % said.getvalue().strip()[:120])
    with contextlib.redirect_stdout(io.StringIO()):
        again = list(convert.plan_hooks(root))
    check(again == hooks, 'each plugins folder is read once')
    m = convert.finish_material('mc/mtl_plan_hooks_test', '0', {'colorMap': 'i_plan_hooks_test_c'}, {})
    try:
        q = convert.plan(m)
        check(q.get('tagged_by') == 'a_good', 'convert.plan runs the hook after its own rules')
    finally:
        convert.PLAN_HOOKS[:] = [h for h in convert.PLAN_HOOKS if h not in new]
    q = convert.plan(m)
    check('tagged_by' not in q, 'without the hook the plan is the engine\'s own')

src = (HERE / 'cwbo3' / 'convert.py').read_text(encoding='utf8').lower()
others = sorted(f.name.lower() for f in HERE.parent.iterdir() if (f / 'plugin.json').is_file() and f != HERE)
hooked = sorted({str(s).partition(':')[0].split('.')[0].lower() for f in HERE.parent.iterdir() if (f / 'plugin.json').is_file()
                 for s in (json.loads((f / 'plugin.json').read_text(encoding='utf8')).get('cwbo3_plan_hooks') or [])})
named = [w for w in others + hooked if w in src]
check(not named, 'the engine names no other plug-in (%d beside it, %d hook modules): %s' % (len(others), len(hooked), named or 'none'))
print('bad: %d' % bad)
sys.exit(1 if bad else 0)
