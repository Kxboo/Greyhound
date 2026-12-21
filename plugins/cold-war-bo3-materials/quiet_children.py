"""Start helper programs without a console window flashing up (Windows). Imported once by the plugin's entry script."""
import os
import subprocess
import sys

if os.name == 'nt' and not getattr(subprocess, '_cw_quiet', False):
    _init = subprocess.Popen.__init__
    _NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)

    def _quiet_init(self, *a, **kw):
        first = a[0] if a else kw.get('args')
        name = os.path.basename(str(first[0] if isinstance(first, (list, tuple)) and first else first or '')).lower()
        collected = kw.get('stdout') is not None or kw.get('stderr') is not None
        no_console = sys.stdout is None or not hasattr(sys.stdout, 'isatty') or not sys.stdout.isatty()
        if 'creationflags' not in kw and name not in ('explorer', 'explorer.exe') and (collected or no_console):
            kw['creationflags'] = _NO_WINDOW
        _init(self, *a, **kw)

    subprocess.Popen.__init__ = _quiet_init
    subprocess._cw_quiet = True
