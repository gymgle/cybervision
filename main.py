"""CyberVision (赛博幻视) — entry point."""

import tkinter as tk

from cybervision.app import App
from cybervision.dpi import _enable_dpi_awareness, _get_dpi_scale


def main() -> None:
    _enable_dpi_awareness()
    root = tk.Tk()
    scale = _get_dpi_scale()
    # Tkinter's baseline is 72 DPI; scale * 96 gives the true screen DPI.
    root.tk.call('tk', 'scaling', scale * 96.0 / 72.0)
    App(root, scale)
    root.mainloop()


if __name__ == "__main__":
    main()
