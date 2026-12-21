"""(2026-12-16, the user: "why is that fences part a toggle in greyhound ... it never worked and it was regressive") the fences / railings
see-through to Umbra test (CWBO3_UMBRA_ROLES) is taken out: no card row, no export step, no patch step; setting it is SAID, nothing changes.
umbra_roles._faces stays (terrain_contact reads model faces with it)."""
import sys
from pathlib import Path

PLUG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUG))
sys.path.append(str(Path(__file__).resolve().parent))          # the tests folder (python -I leaves it out)
from _card_text import card_text  # noqa: E402  (2026-12-21) the Map Kit's own export card
from cwbo3 import umbra_roles, patch  # noqa: E402

bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


ui = card_text()
if ui:
    ok('CWBO3_UMBRA_ROLES' not in ui, 'the card has no row for it (export_card.js)')
me = (PLUG / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
ok('umbra_roles.apply(' not in me and 'CWBO3_UMBRA_ROLES IS TAKEN OUT' in me, 'the export no longer runs it and says so when it is set')
ok('umbra_roles' not in patch.STEPS and 'umbra_roles' not in patch.NO_MODEL_STEPS, 'no patch step umbra_roles')
pt = (PLUG / 'cwbo3' / 'patch.py').read_text(encoding='utf8')
ok('STEP umbra_roles IS TAKEN OUT' in pt and 'umbra_roles.apply(' not in pt, 'asking patch for it is said, nothing is done')
ok(bool(umbra_roles.RETIRED) and callable(getattr(umbra_roles, '_faces', None)), 'the reason is kept; _faces stays for terrain_contact')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
