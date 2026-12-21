"""(2026-12-17, cp_ger_hub: Cold War left the map while Greyhound exported its models; 1,030 came out as the game's stand-in box and were used)
Greyhound refuses a model whose record changed after its list read it ("REPLACED BY THE GAME"), and the models step says so loudly."""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


live = (HERE / 'cwbo3' / 'live.py').read_text(encoding='utf8')
check("startswith('REPLACED BY THE GAME')" in live and 'MODELS WERE SWAPPED BY THE GAME' in live, 'the models step says how many Greyhound refused')
cpp = next((c for c in (up / sub / 'WraithXCOD' / 'WraithXCOD' / 'games' / 'cold_war' / 'reader' / 'GameBlackOpsCW.cpp'
                        for up in HERE.parents for sub in ('.', 'src')) if c.is_file()), None)
if cpp is None:
    print('skip Greyhound source not beside this copy (a Release folder): the check is in Greyhound.exe')
else:
    src = cpp.read_text(encoding='utf8', errors='replace')
    read = src[src.find('GameBlackOpsCW::ReadXModel(const CoDModel_t* Model)'):]
    check('CWRememberListedModel(AssetOffset, Asset)' in src, 'Greyhound keeps each model\'s record as its list read it')
    check('throw std::runtime_error(Replaced)' in read and read.find('CWReplacedSinceListed') < read.find('BOCWXSkeleton'), 'and refuses a changed one before reading it')
    check('"REPLACED BY THE GAME: ' in src, 'with the words the models step looks for')
print('bad: %d' % bad)
sys.exit(1 if bad else 0)
