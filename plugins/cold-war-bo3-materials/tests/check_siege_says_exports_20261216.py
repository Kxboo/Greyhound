"""(2026-12-16, Amsterdam: "siege: 0 of 88 animated placements written", 51 models "no export with the same N vertices", and the exports deleted
right after, so nothing could be compared without the game) the line now says what Greyhound DID export for that model (each file and its vertex
count), and when that happens the exports are kept in report/experimental/siege_models for a look."""
import sys
from pathlib import Path
PLUG = Path(__file__).resolve().parents[1]
s = (PLUG / 'cwbo3' / 'siege.py').read_text(encoding='utf8')
bad = 0
for cond, what in (
        ("no export with the same %d vertices (Greyhound exported %s)" in s, 'the line names what Greyhound exported'),
        ("got.append('%s %d' % (Path(e).name, len((cast_weights(e) if str(e).lower().endswith('.cast') else export_weights(e))[0])))" in s,
         'each export with its vertex count (CAST or XMODEL_EXPORT)'),
        ("exports of these models are KEPT for a look" in s and "if any('no export with the same' in str(m)" in s, 'the exports are kept when a model did not match'),
        ("shutil.rmtree(work / 'raw', ignore_errors=True)" in s, 'otherwise they are removed as before')):
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1
print('%d bad' % bad)
sys.exit(1 if bad else 0)
