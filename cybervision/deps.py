"""Third-party dependency imports with a graceful missing-dependency error."""

import importlib.util
import sys
import tkinter as tk
from tkinter import messagebox

# Single try/except: if ANY package is absent the except handler always exits,
# so every name below is guaranteed to be bound once we pass this block.
try:
    import cv2
    import mss
    import numpy as np
    from PIL import Image, ImageTk
    from pynput.keyboard import Controller as _KbdCtrl
    from pynput.keyboard import GlobalHotKeys as _GlobalHotKeys
    from pynput.keyboard import Key
    from pynput.mouse import Button as _MouseBtn
    from pynput.mouse import Controller as _MouseCtrl
except ImportError:
    _dep_map = {
        "numpy": "numpy",
        "opencv-python": "cv2",
        "mss": "mss",
        "pynput": "pynput",
        "Pillow": "PIL",
    }
    _missing = [
        pip for pip, mod in _dep_map.items()
        if importlib.util.find_spec(mod) is None
    ]
    _hint = " ".join(_missing) if _missing else "numpy opencv-python mss pynput Pillow"
    _root = tk.Tk()
    _root.withdraw()
    messagebox.showerror(
        "缺少依赖",
        f"请先安装以下依赖包：\n\npip install {_hint}",
    )
    sys.exit(1)

__all__ = [
    "cv2",
    "mss",
    "np",
    "Image",
    "ImageTk",
    "_KbdCtrl",
    "_GlobalHotKeys",
    "Key",
    "_MouseBtn",
    "_MouseCtrl",
]
