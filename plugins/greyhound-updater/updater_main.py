"""Greyhound Updater: Diagnostics > Check for updates (2026-12-21; it lived in the Cold War Map Kit before).

    python updater_main.py update-check      this build and the newest Greyhound release on GitHub (JSON, for the card; only when clicked)
    python updater_main.py update            download the newest release, check its SHA-256, put it in this Greyhound's place (a window shows each step)
    python updater_main.py update-rollback   the previous version back in this folder's place (only when one is still beside this Greyhound)
    python updater_main.py doctor            what this plug-in needs and whether this PC has it (doctor.json)

As a Greyhound plugin: Greyhound.exe plugin run greyhound-updater <command>
"""
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent   # the bundled runtime's ._pth does not add the script folder to sys.path
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

if __name__ == '__main__' and sys.argv[1:2] == ['doctor']:          # before anything else is imported: it must answer on a PC that lacks things
    import doctor
    sys.exit(doctor.main())

import argparse  # noqa: E402
import json  # noqa: E402

import updater  # noqa: E402


def _answer(command, text):
    """a question's answer where Greyhound reads it: <plugin data>\\<command>.json (UiBridge plugins.query), never what is printed"""
    import os
    d = Path(os.environ.get('GREYHOUND_PLUGIN_DATA') or _HERE / 'plugin_data')
    try:
        d.mkdir(parents=True, exist_ok=True)
        (d / (command + '.json')).write_text(text, encoding='utf8')
    except OSError as e:
        print('!! %s.json was not written in %s (%s: %s): Greyhound cannot show this answer' % (command, d, type(e).__name__, e))


def cmd_whats_new(a):
    """the card's What's new button: the patch notes page in the user's browser"""
    import webbrowser
    p = updater.page()
    _answer('whats-new', json.dumps(dict(ok=bool(p) and webbrowser.open(p), page=p)))
    return 0


def cmd_update_check(a):
    """Diagnostics > Check for updates: this build, the newest release, newer or not (JSON for the card; only on click).
    (2026-12-21, the user's window: "Could not check: the plugin gave no answer (exit 0)") Greyhound reads a question's answer from
    <plugin data>\\update-check.json, never from what is printed: it was only printed, so the button never worked in the window
    (the 2026-12-13 Map Kit version neither). The answer goes into that file; it is printed too, for a command line."""
    r = updater.check()
    r['last'] = updater.last_result()
    text = json.dumps(r)
    _answer('update-check', text)
    print(text)
    return 0


def cmd_update(a):
    """the Update button: the full newest release, checked, put in this Greyhound's place; your settings and exports move over"""
    rc = updater.update()
    if rc:
        input('Press Enter to close')
    return rc


def cmd_update_rollback(a):
    """the previous version back in this Greyhound's place"""
    rc = updater.rollback()
    if rc:
        input('Press Enter to close')
    return rc


def main():
    ap = argparse.ArgumentParser(prog='updater_main.py', description='Greyhound Updater')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('update-check', help='Diagnostics > Check for updates: this build and the newest release (JSON)').set_defaults(fn=cmd_update_check)
    sub.add_parser('whats-new', help="the patch notes page in the browser").set_defaults(fn=cmd_whats_new)
    sub.add_parser('update', help="download the newest release, check it, put it in this Greyhound's place (settings and exports move over)").set_defaults(fn=cmd_update)
    sub.add_parser('update-rollback', help='put the previous version back').set_defaults(fn=cmd_update_rollback)
    sub.add_parser('doctor', help='what this plug-in needs and whether this PC has it')
    a = ap.parse_args()
    return a.fn(a)


if __name__ == '__main__':
    sys.exit(main())
