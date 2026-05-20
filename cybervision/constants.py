"""Key/mouse maps, parse helpers, and application config paths."""

import os
import sys
from typing import Dict

from cybervision.deps import Key, _MouseBtn

# ── Key map ───────────────────────────────────────────────────────────────────
_KEY_MAP: Dict[str, Key] = {
    "space": Key.space,
    "enter": Key.enter,
    "tab": Key.tab,
    "backspace": Key.backspace,
    "delete": Key.delete,
    "esc": Key.esc,
    "escape": Key.esc,
    "shift": Key.shift,
    "ctrl": Key.ctrl,
    "alt": Key.alt,
    "up": Key.up,
    "down": Key.down,
    "left": Key.left,
    "right": Key.right,
    "home": Key.home,
    "end": Key.end,
    "pageup": Key.page_up,
    "pagedown": Key.page_down,
    "insert": Key.insert,
    "caps_lock": Key.caps_lock,
    "num_lock": Key.num_lock,
    "scroll_lock": Key.scroll_lock,
    "print_screen": Key.print_screen,
    **{f"f{i}": getattr(Key, f"f{i}") for i in range(1, 13)},
}


def parse_key(key_str: str):
    """Return a pynput Key or single character from *key_str*, or None."""
    s = key_str.strip().lower()
    if s in _KEY_MAP:
        return _KEY_MAP[s]
    if len(s) == 1:
        return s
    return None


# ── Mouse action map ──────────────────────────────────────────────────────────
_MOUSE_MAP: Dict[str, "_MouseBtn"] = {
    "click":         _MouseBtn.left,
    "left_click":    _MouseBtn.left,
    "right_click":   _MouseBtn.right,
    "middle_click":  _MouseBtn.middle,
}


def parse_mouse(key_str: str):
    """Return a pynput mouse Button if *key_str* is a mouse action, else None."""
    return _MOUSE_MAP.get(key_str.strip().lower())


# ── Config paths ──────────────────────────────────────────────────────────────
# When running as a PyInstaller --onefile bundle:
#   sys.executable  → path to the .exe (used for settings / profiles next to the exe)
#   sys._MEIPASS    → temp dir where bundled data files are extracted (used for icon)
if getattr(sys, "frozen", False):
    _APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    _ICON_PATH = os.path.join(sys._MEIPASS, "icon.ico")  # type: ignore[attr-defined]
else:
    # This file lives at cybervision/constants.py; go up one level to reach project root.
    _APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _ICON_PATH = os.path.join(_APP_DIR, "icon.ico")

_SETTINGS_PATH = os.path.join(_APP_DIR, "settings.json")  # active profile pointer
_PROFILES_DIR  = os.path.join(_APP_DIR, "profiles")        # managed profile library
