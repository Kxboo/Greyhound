"""(2026-12-21) The text of the Cold War export card these tests check. The card is the Map Kit's own (ui\\export_card.js, found by the
Map Kit's plug-in id); until 12-21 it lived in Greyhound's ui\\app.js. '' (said in one line) when the Map Kit is not beside this plug-in."""
from pathlib import Path


def card_text():
    from cwbo3.siblings import plugin_dir
    kit = plugin_dir('cold-war-mapkit')
    f = Path(kit) / 'ui' / 'export_card.js' if kit else None
    if f is None or not f.is_file():
        print('card checks skipped: %s' % ('the Map Kit plug-in (cold-war-mapkit) is not beside this one' if kit is None else '%s is missing' % f))
        return ''
    return f.read_text(encoding='utf8', errors='replace')
