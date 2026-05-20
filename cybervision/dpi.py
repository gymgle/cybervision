"""Windows DPI awareness helpers."""

import ctypes
import sys


def _enable_dpi_awareness() -> None:
    """Declare per-monitor DPI awareness so Windows reports the true DPI."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per Monitor DPI Aware (Win 8.1+)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()   # Fallback (Win Vista+)
        except (AttributeError, OSError):
            pass


def _get_dpi_scale() -> float:
    """Return DPI scale factor relative to 96-DPI baseline.

    Uses the GDI device context on Windows so the value is correct even before
    the Tk window is mapped to a physical monitor (winfo_fpixels is unreliable
    at that early stage under Per Monitor DPI Awareness).
    """
    if sys.platform != "win32":
        return 1.0
    try:
        _LOGPIXELSX = 88
        dc = ctypes.windll.user32.GetDC(0)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(dc, _LOGPIXELSX)
        ctypes.windll.user32.ReleaseDC(0, dc)
        return dpi / 96.0
    except (AttributeError, OSError):
        return 1.0
