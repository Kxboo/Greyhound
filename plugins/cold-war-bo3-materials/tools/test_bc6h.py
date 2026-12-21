"""The plugin's own BC6H decoder (cwbo3/bc6h.py) against a reference decoder, bit for bit, on a real Cold War sky picture.
    python tools\test_bc6h.py SKY.dds [more.dds ...]
Skipped (and said) when the reference decoder (the Python package imagecodecs) is not on this PC or no picture is given."""
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import numpy as np  # noqa: E402

from cwbo3 import bc6h  # noqa: E402


def main():
    files = [Path(a) for a in sys.argv[1:]]
    try:
        import imagecodecs
    except ImportError:
        print('skipped: the reference decoder (imagecodecs) is not on this PC')
        return 0
    if not files:
        print('skipped: no BC6H picture given')
        return 0
    failed = 0
    for f in files:
        d = f.read_bytes()
        h, w = struct.unpack_from('<II', d, 12)
        ref = np.asarray(imagecodecs.bcn_decode(d[148:], 6, shape=(h, w, 3)), np.float32)
        mine, _, _ = bc6h.decode_dds(f)
        same = np.array_equal(ref, mine)
        if not same:
            bad = np.argwhere((ref != mine).any(2))
            blocks = {(int(y) // 4, int(x) // 4) for y, x in bad[:200000]}
            by, bx = sorted(blocks)[0]
            blk = d[148 + (by * (w // 4) + bx) * 16:][:16]
            print('FAIL  %s: %d pixels differ (%d blocks); first block (%d, %d) mode bits %s' % (f.name, len(bad), len(blocks), by, bx, bin(blk[0] & 31)))
            failed += 1
        else:
            print('ok    %s: %d x %d identical to the reference decoder (max %.2f)' % (f.name, w, h, float(mine.max())))
    print('%d failed' % failed)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
