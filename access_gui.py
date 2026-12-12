"""Launch the window-only wxPython Elite Dangerous Access GUI from this checkout."""
from __future__ import annotations

from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parent
for _p in (str(_ROOT / 'src'), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from elite_access.launcher_window import main


if __name__ == '__main__':
    raise SystemExit(main())
