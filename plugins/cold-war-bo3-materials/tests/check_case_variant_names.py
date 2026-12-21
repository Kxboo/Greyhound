"""2026-12-05 regression (Express): the Map Kit's model list had xmodel_2D2A0D09D3DCBCD and xmodel_2d2a0d09d3dcbcd (one asset, two letter cases).
The models part made it once; the other spelling counted as missing and was exported again and placed as a second copy. mapexport.case_aliases
maps a placed name to the model already made for the same name in another case."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import mapexport

made = {'xmodel_2d2a0d09d3dcbcd': 'xmodel_2d2a0d09d3dcbcd', 'p9_a': 'p9_a'}
got = mapexport.case_aliases(['xmodel_2D2A0D09D3DCBCD', 'xmodel_2d2a0d09d3dcbcd', 'p9_a', 'p9_b'], made)
checks = [('the other letter case uses the model already made', got == {'xmodel_2D2A0D09D3DCBCD': 'xmodel_2d2a0d09d3dcbcd'}),
          ('a model really missing stays missing', 'p9_b' not in got),
          ('nothing to alias: empty', mapexport.case_aliases(['p9_a'], made) == {})]
for what, ok in checks:
    print('%s  %s' % ('ok  ' if ok else 'FAIL', what))
sys.exit(0 if all(ok for _, ok in checks) else 1)
