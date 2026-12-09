"""
The app's own fonts: Inter for words, JetBrains Mono for numbers that line up. Both are under
the SIL Open Font License (Inter-OFL.txt, JetBrainsMono-OFL.txt in saga_pro/fonts).

They are loaded for this process only (AddFontResourceEx, FR_PRIVATE): nothing is installed in
Windows, and other programs do not see them. If they cannot be loaded, Ui falls back to
Segoe UI and Consolas.
"""

from __future__ import annotations

import ctypes
import glob
import os
import sys
from typing import List, Optional

from .. import diagnostics

FONTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")
FR_PRIVATE = 0x10

_loaded: Optional[List[str]] = None


def load() -> List[str]:
    """Load the bundled .ttf files once; returns the file names loaded."""
    global _loaded
    if _loaded is not None:
        return _loaded
    _loaded = []
    if sys.platform != "win32":
        return _loaded
    try:
        add = ctypes.windll.gdi32.AddFontResourceExW
        add.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_void_p]
        add.restype = ctypes.c_int
    except (AttributeError, OSError) as exc:
        diagnostics.log(f"Fonts: cannot load the app's fonts, using Segoe UI: {exc!r}")
        return _loaded
    paths = sorted(glob.glob(os.path.join(FONTS_DIR, "*.ttf")))
    for path in paths:
        if add(path, FR_PRIVATE, None):
            _loaded.append(os.path.basename(path))
    if len(_loaded) < len(paths) or not paths:
        missing = sorted(set(map(os.path.basename, paths)) - set(_loaded))
        diagnostics.log(f"Fonts: loaded {len(_loaded)} of {len(paths)} from {FONTS_DIR}"
                        + (f", not loaded: {', '.join(missing)}" if missing else ""))
    return _loaded
