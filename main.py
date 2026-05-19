"""Auto Player — Screen recognition and auto-key-press tool."""

import ctypes
import importlib.util
import json
import os
import queue
import shutil
import sys
import threading
import time
import tkinter as tk
from dataclasses import dataclass, field
from tkinter import filedialog, messagebox, ttk
from typing import Dict, List, Optional

# ── Third-party imports with graceful missing-dependency error ─────────────────
# Single try/except: if ANY package is absent the except handler always exits,
# so Pylance knows every name below is bound once we pass this block.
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


# ── Mouse action map ───────────────────────────────────────────────────────────────
_MOUSE_MAP: Dict[str, "_MouseBtn"] = {
    "click":         _MouseBtn.left,
    "left_click":    _MouseBtn.left,
    "right_click":   _MouseBtn.right,
    "middle_click":  _MouseBtn.middle,
}


def parse_mouse(key_str: str):
    """Return a pynput mouse Button if *key_str* is a mouse action, else None."""
    return _MOUSE_MAP.get(key_str.strip().lower())


# ── Config paths ─────────────────────────────────────────────────────────────
# When running as a PyInstaller --onefile bundle:
#   sys.executable  → path to the .exe (used for settings / profiles next to the exe)
#   sys._MEIPASS    → temp dir where bundled data files are extracted (used for icon)
if getattr(sys, "frozen", False):
    _APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    _ICON_PATH = os.path.join(sys._MEIPASS, "icon.ico")  # type: ignore[attr-defined]
else:
    _APP_DIR = os.path.dirname(os.path.abspath(__file__))
    _ICON_PATH = os.path.join(_APP_DIR, "icon.ico")
_SETTINGS_PATH = os.path.join(_APP_DIR, "settings.json")  # active profile pointer
_PROFILES_DIR = os.path.join(_APP_DIR, "profiles")        # managed profile library


# ── Data model ────────────────────────────────────────────────────────────────
@dataclass
class Rule:
    name: str
    image_path: str
    key: str
    threshold: float = 0.90
    cooldown: float = 1.0
    enabled: bool = True
    # Pixel offset from the matched-region centre.  (0, 0) = click centre.
    click_offset_x: int = 0
    click_offset_y: int = 0
    last_triggered: float = field(default=0.0, init=False, repr=False, compare=False)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "image_path": self.image_path,
            "key": self.key,
            "threshold": self.threshold,
            "cooldown": self.cooldown,
            "enabled": self.enabled,
            "click_offset_x": self.click_offset_x,
            "click_offset_y": self.click_offset_y,
        }

    @staticmethod
    def from_dict(d: dict) -> "Rule":
        return Rule(
            name=str(d.get("name", "")),
            image_path=str(d.get("image_path", "")),
            key=str(d.get("key", "")),
            threshold=float(d.get("threshold", 0.90)),
            cooldown=float(d.get("cooldown", 1.0)),
            enabled=bool(d.get("enabled", True)),
            click_offset_x=int(d.get("click_offset_x", 0)),
            click_offset_y=int(d.get("click_offset_y", 0)),
        )


# ── Scanner thread ────────────────────────────────────────────────────────────
class Scanner(threading.Thread):
    """Background thread: capture screen → template match → press keys."""

    def __init__(
        self,
        rules: List[Rule],
        interval_ms: int,
        monitor_idx: int,
        log_q: "queue.Queue[str]",
    ) -> None:
        super().__init__(daemon=True)
        self.rules = rules
        self.interval_ms = interval_ms
        self.monitor_idx = monitor_idx
        self.log_q = log_q
        self._stop_evt = threading.Event()
        self._kbd = _KbdCtrl()
        self._mouse = _MouseCtrl()

    def stop(self) -> None:
        self._stop_evt.set()

    def _log(self, msg: str) -> None:
        self.log_q.put(f"[{time.strftime('%H:%M:%S')}] {msg}")

    def _trigger(self, key_str: str, cx: int, cy: int) -> None:
        """Execute *key_str* action. Mouse actions click at screen position (cx, cy)."""
        btn = parse_mouse(key_str)
        if btn is not None:
            self._mouse.position = (cx, cy)
            self._mouse.click(btn)
            return
        key = parse_key(key_str)
        if key is None:
            self._log(f"⚠ 未知动作: '{key_str}'")
            return
        self._kbd.press(key)
        self._kbd.release(key)

    def run(self) -> None:
        self._log("扫描已启动")
        with mss.MSS() as sct:
            monitors = sct.monitors  # [0]=all screens, [1..n]=individual
            n = len(monitors)
            while not self._stop_evt.is_set():
                t0 = time.perf_counter()
                try:
                    idx = min(self.monitor_idx, n - 1)
                    raw = sct.grab(monitors[idx])
                    img = np.asarray(raw)
                    gray = cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
                    now = time.time()

                    for rule in self.rules:
                        if not rule.enabled:
                            continue
                        if not rule.image_path or not os.path.isfile(rule.image_path):
                            continue
                        if now - rule.last_triggered < rule.cooldown:
                            continue

                        tmpl = cv2.imread(rule.image_path, cv2.IMREAD_GRAYSCALE)
                        if tmpl is None:
                            self._log(f"⚠ '{rule.name}': 无法读取图片")
                            continue

                        th, tw = tmpl.shape[:2]
                        gh, gw = gray.shape[:2]
                        if th > gh or tw > gw:
                            self._log(f"⚠ '{rule.name}': 模板图片大于屏幕截图")
                            continue

                        res = cv2.matchTemplate(gray, tmpl, cv2.TM_CCOEFF_NORMED)
                        _, max_val, _, max_loc = cv2.minMaxLoc(res)

                        if max_val >= rule.threshold:
                            # Compute absolute screen coordinates of the match centre
                            # plus any per-rule offset.
                            mon = monitors[idx]
                            cx = mon["left"] + max_loc[0] + tw // 2 + rule.click_offset_x
                            cy = mon["top"]  + max_loc[1] + th // 2 + rule.click_offset_y
                            self._trigger(rule.key, cx, cy)
                            rule.last_triggered = time.time()
                            self._log(
                                f"✓ '{rule.name}': 匹配成功 ({max_val:.3f}) → '{rule.key}'"
                            )

                except Exception as exc:  # noqa: BLE001
                    self._log(f"✗ 错误: {exc}")

                elapsed = time.perf_counter() - t0
                wait = max(0.0, self.interval_ms / 1000.0 - elapsed)
                self._stop_evt.wait(wait)

        self._log("扫描已停止")


# ── Translations ─────────────────────────────────────────────────────────────
_TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "zh": {
        "menu_file": "文件",
        "menu_new_profile": "新建规则文件",
        "menu_load_profile": "加载规则文件",
        "menu_save_profile": "保存规则文件",
        "menu_import_profile": "导入规则文件",
        "menu_export_profile": "导出规则文件",
        "menu_exit": "退出",
        "menu_language": "语言",
        "lang_zh": "中文",
        "lang_en": "English",
        "btn_start": "▶  开始",
        "btn_stop": "■  停止",
        "lbl_interval": "扫描间隔 (ms):",
        "lbl_monitor": "显示器:",
        "lbl_start_key": "启动键:",
        "lbl_stop_key": "停止键:",
        "btn_set": "设置",
        "status_ready": "● 就绪",
        "status_running": "● 运行中",
        "status_stopped": "● 已停止",
        "frame_rules": "规则列表",
        "frame_config": "规则配置",
        "btn_add": "＋ 添加",
        "btn_remove": "－ 删除",
        "col_name": "规则名称",
        "col_key": "按键",
        "col_threshold": "阈值",
        "col_cooldown": "冷却",
        "col_status": "状态",
        "lbl_rule_name": "规则名称:",
        "lbl_template": "模板图片:",
        "lbl_trigger_key": "触发按键:",
        "hint_key": "支持键盘按键或鼠标动作",
        "lbl_threshold": "匹配阈值:",
        "lbl_cooldown": "冷却时间 (s):",
        "chk_enable": "启用此规则",
        "lbl_offset": "点击偏移 (px):",
        "hint_offset": "相对模板中心的像素偏移，(0, 0) 即点击中心",
        "no_image": "未选择图片",
        "btn_apply": "保存修改",
        "frame_log": "运行日志",
        "btn_clear": "清除",
        "monitor_all": "全部屏幕",
        "monitor_n": "显示器 {}",
        "preview_fail": "预览失败",
    },
    "en": {
        "menu_file": "File",
        "menu_new_profile": "New Profile",
        "menu_load_profile": "Load Profile",
        "menu_save_profile": "Save Profile",
        "menu_import_profile": "Import Profile",
        "menu_export_profile": "Export Profile",
        "menu_exit": "Exit",
        "menu_language": "Language",
        "lang_zh": "中文",
        "lang_en": "English",
        "btn_start": "▶  Start",
        "btn_stop": "■  Stop",
        "lbl_interval": "Interval (ms):",
        "lbl_monitor": "Monitor:",
        "lbl_start_key": "Start Key:",
        "lbl_stop_key": "Stop Key:",
        "btn_set": "Set",
        "status_ready": "● Ready",
        "status_running": "● Running",
        "status_stopped": "● Stopped",
        "frame_rules": "Rules",
        "frame_config": "Rule Config",
        "btn_add": "+ Add",
        "btn_remove": "- Remove",
        "col_name": "Rule Name",
        "col_key": "Key",
        "col_threshold": "Threshold",
        "col_cooldown": "Cooldown",
        "col_status": "Status",
        "lbl_rule_name": "Rule Name:",
        "lbl_template": "Template:",
        "lbl_trigger_key": "Trigger Key:",
        "hint_key": "Keyboard key or mouse action",
        "lbl_threshold": "Threshold:",
        "lbl_cooldown": "Cooldown (s):",
        "chk_enable": "Enable Rule",
        "lbl_offset": "Click Offset (px):",
        "hint_offset": "Pixel offset from template center, (0, 0) = center",
        "no_image": "No image selected",
        "btn_apply": "Apply Changes",
        "frame_log": "Log",
        "btn_clear": "Clear",
        "monitor_all": "All Screens",
        "monitor_n": "Monitor {}",
        "preview_fail": "Preview failed",
    },
}


# ── GUI application ───────────────────────────────────────────────────────────
class App:
    def __init__(self, root: tk.Tk, scale: float = 1.0) -> None:
        self.root = root
        self.root.title("Auto Player")
        self._set_icon(self.root)
        # Scale factor relative to a 96-DPI baseline (e.g. 2.0 on a 192-DPI display).
        self._scale: float = scale
        self.root.minsize(int(780 * self._scale), int(500 * self._scale))
        # Treeview row height is a fixed pixel value in the ttk theme and is NOT
        # automatically affected by tk.scaling — set it explicitly.
        ttk.Style().configure("Treeview", rowheight=int(22 * self._scale))

        self.rules: List[Rule] = []
        self.scanner: Optional[Scanner] = None
        self.log_q: "queue.Queue[str]" = queue.Queue()
        self._sel_idx: Optional[int] = None

        # Active profile (basename of the .json file in _PROFILES_DIR, or None)
        self._current_profile: Optional[str] = None

        # Global hotkey settings (defaults; overridden by saved config)
        self._start_hotkey: str = "f9"
        self._stop_hotkey: str = "f10"
        self._hotkey_listener: "Optional[_GlobalHotKeys]" = None

        self._lang: str = self._read_lang_setting()
        self._status_key: str = "status_ready"

        self._build_menu()
        self._build_toolbar()
        self._build_main()
        self._build_log()

        self._load_rules()
        self._poll_log()
        self._setup_hotkey_listener()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ── Menu ──────────────────────────────────────────────────────────────────
    def _build_menu(self) -> None:
        mb = tk.Menu(self.root)
        self._menu_bar = mb
        fm = tk.Menu(mb, tearoff=False)
        self._menu_file = fm
        fm.add_command(label=self._t("menu_new_profile"), command=self._new_profile)
        fm.add_command(label=self._t("menu_load_profile"), command=self._pick_profile)
        fm.add_command(label=self._t("menu_save_profile"), command=self._save_rules, accelerator="Ctrl+S")
        fm.add_separator()
        fm.add_command(label=self._t("menu_import_profile"), command=self._import_rules)
        fm.add_command(label=self._t("menu_export_profile"), command=self._export_rules)
        fm.add_separator()
        fm.add_command(label=self._t("menu_exit"), command=self._on_close)
        mb.add_cascade(label=self._t("menu_file"), menu=fm)

        lm = tk.Menu(mb, tearoff=False)
        self._menu_lang = lm
        self._lang_var = tk.StringVar(value=self._lang)
        lm.add_radiobutton(label=self._t("lang_zh"), value="zh",
                           variable=self._lang_var,
                           command=lambda: self._set_lang("zh"))
        lm.add_radiobutton(label=self._t("lang_en"), value="en",
                           variable=self._lang_var,
                           command=lambda: self._set_lang("en"))
        mb.add_cascade(label=self._t("menu_language"), menu=lm)

        self.root.config(menu=mb)
        self.root.bind_all("<Control-s>", lambda _: self._save_rules())

    def _update_title(self) -> None:
        if self._current_profile:
            name = os.path.splitext(self._current_profile)[0]
            self.root.title(f"Auto Player - {name}")
        else:
            self.root.title("Auto Player")

    # ── Language helpers ──────────────────────────────────────────────────────
    def _t(self, key: str) -> str:
        """Return the translated string for *key* in the current language."""
        return _TRANSLATIONS[self._lang][key]

    def _read_lang_setting(self) -> str:
        """Read the saved language from settings.json (default: 'zh')."""
        try:
            if os.path.isfile(_SETTINGS_PATH):
                with open(_SETTINGS_PATH, "r", encoding="utf-8") as f:
                    s = json.load(f)
                lang = s.get("language", "zh")
                if lang in _TRANSLATIONS:
                    return lang
        except (OSError, json.JSONDecodeError):
            pass
        return "zh"

    def _set_lang(self, lang: str) -> None:
        """Switch the UI language and persist the preference."""
        if lang == self._lang:
            return
        self._lang = lang
        if hasattr(self, "_lang_var"):
            self._lang_var.set(lang)
        self._apply_lang()
        self._save_settings()

    def _apply_lang(self) -> None:
        """Update all persistent UI widget text to the current language."""
        # Rebuild file menu entries (entryconfigure -label is unreliable on Windows)
        self._menu_file.delete(0, tk.END)
        self._menu_file.add_command(label=self._t("menu_new_profile"), command=self._new_profile)
        self._menu_file.add_command(label=self._t("menu_load_profile"), command=self._pick_profile)
        self._menu_file.add_command(label=self._t("menu_save_profile"), command=self._save_rules, accelerator="Ctrl+S")
        self._menu_file.add_separator()
        self._menu_file.add_command(label=self._t("menu_import_profile"), command=self._import_rules)
        self._menu_file.add_command(label=self._t("menu_export_profile"), command=self._export_rules)
        self._menu_file.add_separator()
        self._menu_file.add_command(label=self._t("menu_exit"), command=self._on_close)
        # Rebuild menu bar cascades to update their labels
        self._menu_bar.delete(0, tk.END)
        self._menu_bar.add_cascade(label=self._t("menu_file"), menu=self._menu_file)
        self._menu_bar.add_cascade(label=self._t("menu_language"), menu=self._menu_lang)

        # Toolbar
        self._btn_start.config(text=self._t("btn_start"))
        self._btn_stop.config(text=self._t("btn_stop"))
        self._lbl_interval.config(text=self._t("lbl_interval"))
        self._lbl_monitor.config(text=self._t("lbl_monitor"))
        self._lbl_start_key.config(text=self._t("lbl_start_key"))
        self._btn_set_start.config(text=self._t("btn_set"))
        self._lbl_stop_key.config(text=self._t("lbl_stop_key"))
        self._btn_set_stop.config(text=self._t("btn_set"))
        self._var_status.set(self._t(self._status_key))

        # LabelFrames
        self._lf_rules.config(text=self._t("frame_rules"))
        self._lf_config.config(text=self._t("frame_config"))
        self._lf_log.config(text=self._t("frame_log"))

        # Rules panel
        self._btn_add.config(text=self._t("btn_add"))
        self._btn_remove.config(text=self._t("btn_remove"))
        for col, key in zip(
            ("name", "key", "threshold", "cooldown", "status"),
            ("col_name", "col_key", "col_threshold", "col_cooldown", "col_status"),
        ):
            self._tree.heading(col, text=self._t(key))

        # Settings panel
        for key, widget in self._settings_row_labels.items():
            widget.config(text=self._t(key))
        self._btn_set_key.config(text=self._t("btn_set"))
        self._lbl_hint_key.config(text=self._t("hint_key"))
        self._lbl_hint_offset.config(text=self._t("hint_offset"))
        self._chk_enabled.config(text=self._t("chk_enable"))
        self._btn_apply.config(text=self._t("btn_apply"))

        # Preview label — update placeholder text if no image is loaded
        if getattr(self._lbl_preview, "image", None) is None:
            cur = self._lbl_preview.cget("text")
            for key in ("no_image", "preview_fail"):
                if any(cur == _TRANSLATIONS[lng][key] for lng in _TRANSLATIONS):
                    self._lbl_preview.config(text=self._t(key))
                    break

        # Log panel
        self._btn_clear_log.config(text=self._t("btn_clear"))

        # Monitor combobox — repopulate with translated values, preserving selection
        self._populate_monitors()

    # ── Toolbar ───────────────────────────────────────────────────────────────
    def _build_toolbar(self) -> None:
        bar = ttk.Frame(self.root, padding=(4, 2, 4, 0))
        bar.pack(fill=tk.X)

        self._btn_start = ttk.Button(bar, text=self._t("btn_start"), command=self._start, width=10)
        self._btn_start.pack(side=tk.LEFT, padx=(0, 2))

        self._btn_stop = ttk.Button(
            bar, text=self._t("btn_stop"), command=self._stop, width=10, state=tk.DISABLED
        )
        self._btn_stop.pack(side=tk.LEFT, padx=(0, 10))

        ttk.Separator(bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=2)

        self._lbl_interval = ttk.Label(bar, text=self._t("lbl_interval"))
        self._lbl_interval.pack(side=tk.LEFT)
        self._var_interval = tk.IntVar(value=1000)
        ttk.Spinbox(
            bar, from_=50, to=9999, textvariable=self._var_interval, width=7
        ).pack(side=tk.LEFT, padx=(2, 10))

        self._lbl_monitor = ttk.Label(bar, text=self._t("lbl_monitor"))
        self._lbl_monitor.pack(side=tk.LEFT)
        self._var_monitor = tk.StringVar()
        self._cb_monitor = ttk.Combobox(
            bar, textvariable=self._var_monitor, width=12, state="readonly"
        )
        self._cb_monitor.pack(side=tk.LEFT, padx=(2, 0))
        self._populate_monitors()

        ttk.Separator(bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6, pady=2)

        self._lbl_start_key = ttk.Label(bar, text=self._t("lbl_start_key"))
        self._lbl_start_key.pack(side=tk.LEFT, padx=(0, 2))
        self._var_start_hotkey = tk.StringVar(value=self._start_hotkey.upper())
        ttk.Label(
            bar, textvariable=self._var_start_hotkey, width=6,
            relief="sunken", anchor=tk.CENTER,
        ).pack(side=tk.LEFT)
        self._btn_set_start = ttk.Button(
            bar, text=self._t("btn_set"), width=4,
            command=lambda: self._configure_hotkey("start"),
        )
        self._btn_set_start.pack(side=tk.LEFT, padx=(2, 8))

        self._lbl_stop_key = ttk.Label(bar, text=self._t("lbl_stop_key"))
        self._lbl_stop_key.pack(side=tk.LEFT, padx=(0, 2))
        self._var_stop_hotkey = tk.StringVar(value=self._stop_hotkey.upper())
        ttk.Label(
            bar, textvariable=self._var_stop_hotkey, width=6,
            relief="sunken", anchor=tk.CENTER,
        ).pack(side=tk.LEFT)
        self._btn_set_stop = ttk.Button(
            bar, text=self._t("btn_set"), width=4,
            command=lambda: self._configure_hotkey("stop"),
        )
        self._btn_set_stop.pack(side=tk.LEFT, padx=(2, 0))

        self._var_status = tk.StringVar(value=self._t("status_ready"))
        ttk.Label(bar, textvariable=self._var_status).pack(side=tk.RIGHT, padx=8)

    def _populate_monitors(self) -> None:
        # Preserve current selection when repopulating (e.g., on language change)
        cur_idx = -1
        try:
            cur_idx = self._cb_monitor.current()
        except Exception:  # noqa: BLE001
            pass
        try:
            with mss.MSS() as sct:
                n = len(sct.monitors) - 1
                values = [self._t("monitor_all")] + [
                    self._t("monitor_n").format(i) for i in range(1, n + 1)
                ]
        except Exception:  # noqa: BLE001
            values = [self._t("monitor_n").format(1)]
        self._cb_monitor["values"] = values
        restore = cur_idx if 0 <= cur_idx < len(values) else min(1, len(values) - 1)
        self._cb_monitor.current(restore)

    def _get_monitor_idx(self) -> int:
        val = self._var_monitor.get()
        if val == self._t("monitor_all"):
            return 0
        try:
            return int(val.split()[-1])
        except (ValueError, IndexError):
            return 1

    # ── Main area (paned) ─────────────────────────────────────────────────────
    def _build_main(self) -> None:
        pw = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        pw.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        self._lf_rules = ttk.LabelFrame(pw, text=self._t("frame_rules"), padding=4)
        pw.add(self._lf_rules, weight=3)
        self._build_rules_panel(self._lf_rules)

        self._lf_config = ttk.LabelFrame(pw, text=self._t("frame_config"), padding=8)
        pw.add(self._lf_config, weight=2)
        self._build_settings_panel(self._lf_config)

    # ── Rules panel ───────────────────────────────────────────────────────────
    def _build_rules_panel(self, parent: ttk.LabelFrame) -> None:
        btn_row = ttk.Frame(parent)
        btn_row.pack(fill=tk.X, pady=(0, 2))
        self._btn_add = ttk.Button(btn_row, text=self._t("btn_add"), command=self._add_rule)
        self._btn_add.pack(side=tk.LEFT, padx=(0, 4))
        self._btn_remove = ttk.Button(btn_row, text=self._t("btn_remove"), command=self._remove_rule)
        self._btn_remove.pack(side=tk.LEFT)

        cols = ("name", "key", "threshold", "cooldown", "status")
        headers = (
            self._t("col_name"), self._t("col_key"), self._t("col_threshold"),
            self._t("col_cooldown"), self._t("col_status"),
        )
        widths = tuple(int(w * self._scale) for w in (150, 70, 70, 70, 55))

        frame = ttk.Frame(parent)
        frame.pack(fill=tk.BOTH, expand=True)

        self._tree = ttk.Treeview(
            frame, columns=cols, show="headings", selectmode="browse"
        )
        for col, hdr, w in zip(cols, headers, widths):
            self._tree.heading(col, text=hdr)
            self._tree.column(col, width=w, anchor=tk.CENTER, stretch=False)
        self._tree.column("name", anchor=tk.W, stretch=True)

        vsb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=vsb.set)
        self._tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)

        self._tree.bind("<<TreeviewSelect>>", self._on_select)

    # ── Settings panel ────────────────────────────────────────────────────────
    def _build_settings_panel(self, parent: ttk.LabelFrame) -> None:
        g = ttk.Frame(parent)
        g.pack(fill=tk.BOTH, expand=True)
        g.columnconfigure(1, weight=1)

        self._settings_row_labels: Dict[str, ttk.Label] = {}

        def lbl(row: int, key: str) -> None:
            w = ttk.Label(g, text=self._t(key))
            w.grid(row=row, column=0, sticky=tk.W, pady=2, padx=(0, 6))
            self._settings_row_labels[key] = w

        # Name
        lbl(0, "lbl_rule_name")
        self._var_name = tk.StringVar()
        ttk.Entry(g, textvariable=self._var_name).grid(
            row=0, column=1, sticky=tk.EW, pady=2
        )

        # Image path
        lbl(1, "lbl_template")
        img_row = ttk.Frame(g)
        img_row.grid(row=1, column=1, sticky=tk.EW, pady=2)
        img_row.columnconfigure(0, weight=1)
        self._var_image = tk.StringVar()
        ttk.Entry(img_row, textvariable=self._var_image).grid(
            row=0, column=0, sticky=tk.EW
        )
        ttk.Button(img_row, text="…", width=3, command=self._browse_image).grid(
            row=0, column=1, padx=(3, 0)
        )

        # Key
        lbl(2, "lbl_trigger_key")
        self._var_key = tk.StringVar()
        key_row = ttk.Frame(g)
        key_row.grid(row=2, column=1, sticky=tk.EW, pady=2)
        key_row.columnconfigure(0, weight=1)
        ttk.Label(
            key_row, textvariable=self._var_key,
            relief="sunken", anchor=tk.W, padding=(4, 2),
        ).grid(row=0, column=0, sticky=tk.EW)
        self._btn_set_key = ttk.Button(
            key_row, text=self._t("btn_set"), width=4,
            command=self._capture_rule_key,
        )
        self._btn_set_key.grid(row=0, column=1, padx=(3, 0))
        self._lbl_hint_key = ttk.Label(
            g,
            text=self._t("hint_key"),
            foreground="gray",
            font=("TkDefaultFont", 8),
        )
        self._lbl_hint_key.grid(row=3, column=1, sticky=tk.W)

        # Threshold
        lbl(4, "lbl_threshold")
        thr_row = ttk.Frame(g)
        thr_row.grid(row=4, column=1, sticky=tk.EW, pady=2)
        thr_row.columnconfigure(0, weight=1)
        self._var_threshold = tk.DoubleVar(value=0.90)
        self._lbl_thr = ttk.Label(thr_row, text="0.90", width=5)
        ttk.Scale(
            thr_row,
            from_=0.50,
            to=1.00,
            variable=self._var_threshold,
            orient=tk.HORIZONTAL,
            command=lambda v: self._lbl_thr.config(text=f"{float(v):.2f}"),
        ).grid(row=0, column=0, sticky=tk.EW)
        self._lbl_thr.grid(row=0, column=1, padx=(4, 0))

        # Cooldown
        lbl(5, "lbl_cooldown")
        self._var_cooldown = tk.DoubleVar(value=1.0)
        ttk.Spinbox(
            g,
            from_=0.1,
            to=60.0,
            increment=0.1,
            textvariable=self._var_cooldown,
            width=8,
            format="%.1f",
        ).grid(row=5, column=1, sticky=tk.W, pady=2)

        # Enabled
        self._var_enabled = tk.BooleanVar(value=True)
        self._chk_enabled = ttk.Checkbutton(g, text=self._t("chk_enable"), variable=self._var_enabled)
        self._chk_enabled.grid(row=6, column=1, sticky=tk.W, pady=2)

        # Click offset
        lbl(7, "lbl_offset")
        offset_row = ttk.Frame(g)
        offset_row.grid(row=7, column=1, sticky=tk.W, pady=2)
        self._var_offset_x = tk.IntVar(value=0)
        self._var_offset_y = tk.IntVar(value=0)
        ttk.Label(offset_row, text="X:").pack(side=tk.LEFT)
        ttk.Spinbox(
            offset_row, from_=-9999, to=9999, textvariable=self._var_offset_x, width=6
        ).pack(side=tk.LEFT, padx=(2, 8))
        ttk.Label(offset_row, text="Y:").pack(side=tk.LEFT)
        ttk.Spinbox(
            offset_row, from_=-9999, to=9999, textvariable=self._var_offset_y, width=6
        ).pack(side=tk.LEFT, padx=(2, 0))
        self._lbl_hint_offset = ttk.Label(
            g,
            text=self._t("hint_offset"),
            foreground="gray",
            font=("TkDefaultFont", 8),
        )
        self._lbl_hint_offset.grid(row=8, column=1, sticky=tk.W)

        ttk.Separator(g, orient=tk.HORIZONTAL).grid(
            row=9, column=0, columnspan=2, sticky=tk.EW, pady=6
        )

        # Preview
        self._lbl_preview = ttk.Label(
            g,
            text=self._t("no_image"),
            anchor=tk.CENTER,
            relief="groove",
        )
        self._lbl_preview.grid(
            row=10, column=0, columnspan=2, sticky=tk.EW, pady=(0, 4), ipady=20
        )

        # Apply button
        self._btn_apply = ttk.Button(g, text=self._t("btn_apply"), command=self._apply_changes)
        self._btn_apply.grid(row=11, column=0, columnspan=2, sticky=tk.EW)

    # ── Log panel ─────────────────────────────────────────────────────────────
    def _build_log(self) -> None:
        self._lf_log = ttk.LabelFrame(self.root, text=self._t("frame_log"), padding=2)
        self._lf_log.pack(fill=tk.BOTH, padx=4, pady=(0, 4))

        self._btn_clear_log = ttk.Button(self._lf_log, text=self._t("btn_clear"), command=self._clear_log)
        self._btn_clear_log.pack(anchor=tk.W, pady=(0, 2))

        log_frame = ttk.Frame(self._lf_log)
        log_frame.pack(fill=tk.BOTH, expand=True)

        self._log_txt = tk.Text(
            log_frame,
            height=6,
            state=tk.DISABLED,
            wrap=tk.WORD,
            bg="#1e1e1e",
            fg="#d4d4d4",
            font=("Consolas", 9),
            insertbackground="white",
        )
        vsb = ttk.Scrollbar(log_frame, orient=tk.VERTICAL, command=self._log_txt.yview)
        self._log_txt.configure(yscrollcommand=vsb.set)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self._log_txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    # ── Rule management ───────────────────────────────────────────────────────
    def _refresh_tree(self) -> None:
        self._tree.delete(*self._tree.get_children())
        for rule in self.rules:
            self._tree.insert(
                "",
                tk.END,
                values=(
                    rule.name,
                    rule.key,
                    f"{rule.threshold:.2f}",
                    f"{rule.cooldown:.1f}s",
                    "ON" if rule.enabled else "OFF",
                ),
            )

    def _add_rule(self) -> None:
        rule = Rule(name=f"规则 {len(self.rules) + 1}", image_path="", key="")
        self.rules.append(rule)
        self._refresh_tree()
        last = self._tree.get_children()[-1]
        self._tree.selection_set(last)
        self._tree.see(last)
        self._on_select(None)

    def _remove_rule(self) -> None:
        sel = self._tree.selection()
        if not sel:
            return
        idx = self._tree.index(sel[0])
        del self.rules[idx]
        self._sel_idx = None
        self._refresh_tree()
        self._clear_settings()
        self._save_rules()

    def _on_select(self, _event) -> None:
        sel = self._tree.selection()
        if not sel:
            return
        idx = self._tree.index(sel[0])
        if idx >= len(self.rules):
            return
        self._sel_idx = idx
        r = self.rules[idx]
        self._var_name.set(r.name)
        self._var_image.set(r.image_path)
        self._var_key.set(r.key)
        self._var_threshold.set(r.threshold)
        self._lbl_thr.config(text=f"{r.threshold:.2f}")
        self._var_cooldown.set(r.cooldown)
        self._var_enabled.set(r.enabled)
        self._var_offset_x.set(r.click_offset_x)
        self._var_offset_y.set(r.click_offset_y)
        self._update_preview(r.image_path)

    def _apply_changes(self) -> None:
        if self._sel_idx is None:
            messagebox.showinfo("提示", "请先在列表中选择一条规则。")
            return
        r = self.rules[self._sel_idx]
        name = self._var_name.get().strip()
        r.name = name if name else r.name
        r.image_path = self._var_image.get().strip()
        r.key = self._var_key.get().strip()
        r.threshold = round(max(0.0, min(1.0, self._var_threshold.get())), 3)
        try:
            r.cooldown = max(0.0, float(self._var_cooldown.get()))
        except (ValueError, tk.TclError):
            pass
        r.enabled = self._var_enabled.get()
        try:
            r.click_offset_x = int(self._var_offset_x.get())
            r.click_offset_y = int(self._var_offset_y.get())
        except (ValueError, tk.TclError):
            pass
        self._refresh_tree()
        self._save_rules()
        self._append_log(f"规则 '{r.name}' 已保存。")

    def _capture_rule_key(self) -> None:
        """Open a dialog to capture a keyboard key or select a mouse action."""
        dlg = tk.Toplevel(self.root)
        dlg.title("设置触发按键")
        dlg.resizable(False, False)
        dlg.grab_set()
        dlg.focus_set()
        self._set_icon(dlg)

        def _centre() -> None:
            dlg.update_idletasks()
            w, h = dlg.winfo_width(), dlg.winfo_height()
            rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
            rw, rh = self.root.winfo_width(), self.root.winfo_height()
            dlg.geometry(f"+{rx + (rw - w) // 2}+{ry + (rh - h) // 2}")
        dlg.after(0, _centre)

        captured_key: list = []
        captured_var = tk.StringVar(value="等待按键…")

        # ── Keyboard section ───────────────────────────────────────────────────
        kb_frame = ttk.LabelFrame(dlg, text="键盘按键", padding=(12, 6))
        kb_frame.pack(fill=tk.X, padx=12, pady=(12, 6))
        ttk.Label(kb_frame, text="按下任意键盘按键以捕获:").pack(anchor=tk.W)
        ttk.Label(
            kb_frame, textvariable=captured_var,
            foreground="#0078d4", font=("TkDefaultFont", 12, "bold"),
            anchor=tk.CENTER, width=18,
        ).pack(pady=(4, 0))

        _KEYSYM_REMAP: dict = {
            "Return": "enter", "Escape": "esc", "space": "space",
            "Tab": "tab", "BackSpace": "backspace", "Delete": "delete",
            "Insert": "insert", "Home": "home", "End": "end",
            "Prior": "pageup", "Next": "pagedown",
            "Up": "up", "Down": "down", "Left": "left", "Right": "right",
            "Caps_Lock": "caps_lock", "Num_Lock": "num_lock",
            "Scroll_Lock": "scroll_lock", "Print": "print_screen",
            **{f"F{i}": f"f{i}" for i in range(1, 13)},
        }
        _IGNORE = {
            "Shift_L", "Shift_R", "Control_L", "Control_R",
            "Alt_L", "Alt_R", "Super_L", "Super_R",
        }

        def on_key(event: tk.Event) -> None:
            if event.keysym in _IGNORE:
                return
            key = _KEYSYM_REMAP.get(event.keysym)
            if key is None:
                key = event.keysym.lower() if len(event.keysym) > 1 else event.char or event.keysym.lower()
            captured_key.clear()
            captured_key.append(key)
            captured_var.set(key.upper())

        dlg.bind("<Key>", on_key)

        # ── Mouse section ──────────────────────────────────────────────────────
        ms_frame = ttk.LabelFrame(dlg, text="鼠标动作", padding=(12, 6))
        ms_frame.pack(fill=tk.X, padx=12, pady=(0, 6))
        ttk.Label(ms_frame, text="或点击以选择鼠标动作:").pack(anchor=tk.W, pady=(0, 4))
        mouse_btn_row = ttk.Frame(ms_frame)
        mouse_btn_row.pack()

        def pick_mouse(action: str) -> None:
            captured_key.clear()
            captured_key.append(action)
            captured_var.set(action.replace("_", " ").upper())

        ttk.Button(mouse_btn_row, text="左键点击", width=10,
                   command=lambda: pick_mouse("click")).pack(side=tk.LEFT, padx=3)
        ttk.Button(mouse_btn_row, text="右键点击", width=10,
                   command=lambda: pick_mouse("right_click")).pack(side=tk.LEFT, padx=3)
        ttk.Button(mouse_btn_row, text="中键点击", width=10,
                   command=lambda: pick_mouse("middle_click")).pack(side=tk.LEFT, padx=3)

        # ── Confirm / Cancel ───────────────────────────────────────────────────
        def confirm() -> None:
            if captured_key:
                self._var_key.set(captured_key[0])
            dlg.destroy()

        action_row = ttk.Frame(dlg, padding=(12, 4, 12, 12))
        action_row.pack()
        ttk.Button(action_row, text="确认", command=confirm, width=8).pack(side=tk.LEFT, padx=4)
        ttk.Button(action_row, text="取消", command=dlg.destroy, width=8).pack(side=tk.LEFT, padx=4)
        dlg.wait_window()

    def _browse_image(self) -> None:
        path = filedialog.askopenfilename(
            title="选择模板图片",
            filetypes=[
                ("图片文件", "*.png *.jpg *.jpeg *.bmp *.tiff"),
                ("所有文件", "*.*"),
            ],
        )
        if path:
            self._var_image.set(path)
            self._update_preview(path)

    def _update_preview(self, path: str) -> None:
        if not path or not os.path.isfile(path):
            self._lbl_preview.config(image="", text=self._t("no_image"))
            self._lbl_preview.image = None  # type: ignore[attr-defined]
            return
        try:
            img = Image.open(path)
            img.thumbnail((int(220 * self._scale), int(90 * self._scale)))
            photo = ImageTk.PhotoImage(img)
            self._lbl_preview.config(image=photo, text="")
            self._lbl_preview.image = photo  # type: ignore[attr-defined]  # prevent GC
        except Exception:  # noqa: BLE001
            self._lbl_preview.config(image="", text=self._t("preview_fail"))
            self._lbl_preview.image = None  # type: ignore[attr-defined]

    def _clear_settings(self) -> None:
        for var in (self._var_name, self._var_image, self._var_key):
            var.set("")
        self._var_threshold.set(0.90)
        self._lbl_thr.config(text="0.90")
        self._var_cooldown.set(1.0)
        self._var_enabled.set(True)
        self._var_offset_x.set(0)
        self._var_offset_y.set(0)
        self._lbl_preview.config(image="", text=self._t("no_image"))
        self._lbl_preview.image = None  # type: ignore[attr-defined]

    # ── Scanner control ───────────────────────────────────────────────────────
    def _start(self) -> None:
        if self.scanner and self.scanner.is_alive():
            return

        active = [
            r for r in self.rules if r.enabled and r.image_path and r.key
        ]
        if not active:
            messagebox.showwarning(
                "无可用规则",
                "请至少添加一条已启用、且配置了图片和按键的规则。",
            )
            return

        bad_keys = [r.name for r in active if parse_key(r.key) is None and parse_mouse(r.key) is None]
        if bad_keys:
            messagebox.showwarning(
                "按键无效",
                f"以下规则的按键无法识别，请修正后再开始：\n{', '.join(bad_keys)}",
            )
            return

        self.scanner = Scanner(
            rules=self.rules,
            interval_ms=self._var_interval.get(),
            monitor_idx=self._get_monitor_idx(),
            log_q=self.log_q,
        )
        self.scanner.start()
        self._btn_start.config(state=tk.DISABLED)
        self._btn_stop.config(state=tk.NORMAL)
        self._status_key = "status_running"
        self._var_status.set(self._t("status_running"))

    def _stop(self) -> None:
        if self.scanner:
            self.scanner.stop()
            self.scanner = None
        self._btn_start.config(state=tk.NORMAL)
        self._btn_stop.config(state=tk.DISABLED)
        self._status_key = "status_stopped"
        self._var_status.set(self._t("status_stopped"))

    # ── Global hotkey listener ─────────────────────────────────────────────────
    def _to_pynput_hotkey(self, hotkey: str) -> str:
        """Convert 'ctrl+f9' style string to pynput GlobalHotKeys format '<ctrl>+<f9>'."""
        _REMAP = {"return": "enter", "escape": "esc", "prior": "page_up", "next": "page_down"}
        parts = hotkey.lower().split("+")
        converted = []
        for p in parts:
            p = p.strip()
            p = _REMAP.get(p, p)
            converted.append(p if len(p) == 1 else f"<{p}>")
        return "+".join(converted)

    def _stop_hotkey_listener(self) -> None:
        if self._hotkey_listener is not None:
            try:
                self._hotkey_listener.stop()
            except Exception:  # noqa: BLE001
                pass
            self._hotkey_listener = None

    def _setup_hotkey_listener(self) -> None:
        """(Re)start the global hotkey listener with current hotkey settings."""
        self._stop_hotkey_listener()
        try:
            start_key = self._to_pynput_hotkey(self._start_hotkey)
            stop_key = self._to_pynput_hotkey(self._stop_hotkey)
            mapping: dict = {start_key: lambda: self.root.after(0, self._start)}
            if stop_key != start_key:
                mapping[stop_key] = lambda: self.root.after(0, self._stop)
            self._hotkey_listener = _GlobalHotKeys(mapping)
            self._hotkey_listener.start()
            self._append_log(
                f"全局快捷键已注册 — 启动: {self._start_hotkey.upper()}  "
                f"停止: {self._stop_hotkey.upper()}"
            )
        except Exception as exc:  # noqa: BLE001
            self._append_log(f"⚠ 全局快捷键注册失败: {exc}")

    def _configure_hotkey(self, which: str) -> None:
        """Open a capture dialog to set the global hotkey for start or stop."""
        dlg = tk.Toplevel(self.root)
        action = "启动" if which == "start" else "停止"
        dlg.title(f"设置 [{action}] 全局快捷键")
        dlg.resizable(False, False)
        dlg.grab_set()
        dlg.focus_set()
        self._set_icon(dlg)

        # Centre dialog over the main window after it is rendered
        def _centre() -> None:
            dlg.update_idletasks()
            w, h = dlg.winfo_width(), dlg.winfo_height()
            rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
            rw, rh = self.root.winfo_width(), self.root.winfo_height()
            dlg.geometry(f"+{rx + (rw - w) // 2}+{ry + (rh - h) // 2}")
        dlg.after(0, _centre)

        current = self._start_hotkey if which == "start" else self._stop_hotkey
        ttk.Label(dlg, text=f"当前 [{action}] 快捷键: {current.upper()}", padding=(14, 10)).pack()
        ttk.Label(dlg, text="请按下新的快捷键 (支持 Ctrl / Alt / Shift 组合):", padding=(14, 0)).pack()

        captured_var = tk.StringVar(value="等待按键…")
        captured_key: list = []
        ttk.Label(
            dlg, textvariable=captured_var, foreground="#0078d4",
            font=("TkDefaultFont", 12, "bold"), padding=(14, 8),
        ).pack()

        _KEYSYM_REMAP = {
            "return": "enter", "escape": "esc",
            "prior": "page_up", "next": "page_down",
        }
        _MODIFIERS = {
            "Control_L", "Control_R", "Alt_L", "Alt_R",
            "Shift_L", "Shift_R", "Super_L", "Super_R",
        }

        def on_key(event: tk.Event) -> None:
            if event.keysym in _MODIFIERS:
                return
            state = int(event.state)
            mods = []
            if state & 0x4:
                mods.append("ctrl")
            if state & 0x8:
                mods.append("alt")
            if state & 0x1:
                mods.append("shift")
            key = _KEYSYM_REMAP.get(event.keysym.lower(), event.keysym.lower())
            result = "+".join(mods + [key])
            captured_key.clear()
            captured_key.append(result)
            captured_var.set(result.upper())

        dlg.bind("<Key>", on_key)

        def confirm() -> None:
            if not captured_key:
                dlg.destroy()
                return
            key = captured_key[0]
            if which == "start":
                self._start_hotkey = key
                if hasattr(self, "_var_start_hotkey"):
                    self._var_start_hotkey.set(key.upper())
            else:
                self._stop_hotkey = key
                if hasattr(self, "_var_stop_hotkey"):
                    self._var_stop_hotkey.set(key.upper())
            self._setup_hotkey_listener()
            self._save_rules()
            dlg.destroy()

        btn_row = ttk.Frame(dlg, padding=(14, 4, 14, 14))
        btn_row.pack()
        ttk.Button(btn_row, text="确认", command=confirm, width=8).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_row, text="取消", command=dlg.destroy, width=8).pack(side=tk.LEFT, padx=4)
        dlg.wait_window()


    def _poll_log(self) -> None:
        try:
            while True:
                self._append_log(self.log_q.get_nowait())
        except queue.Empty:
            pass
        self.root.after(100, self._poll_log)

    def _append_log(self, msg: str) -> None:
        self._log_txt.config(state=tk.NORMAL)
        self._log_txt.insert(tk.END, msg + "\n")
        self._log_txt.see(tk.END)
        self._log_txt.config(state=tk.DISABLED)

    def _clear_log(self) -> None:
        self._log_txt.config(state=tk.NORMAL)
        self._log_txt.delete("1.0", tk.END)
        self._log_txt.config(state=tk.DISABLED)

    # ── Persistence ───────────────────────────────────────────────────────────
    def _apply_loaded_data(self, data: dict) -> None:
        """Populate the app state from a parsed rule-file dict (or legacy list)."""
        if isinstance(data, list):
            self.rules = [Rule.from_dict(d) for d in data]
        else:
            self.rules = [Rule.from_dict(d) for d in data.get("rules", [])]
            self._start_hotkey = data.get("start_hotkey", self._start_hotkey)
            self._stop_hotkey = data.get("stop_hotkey", self._stop_hotkey)
            if hasattr(self, "_var_start_hotkey"):
                self._var_start_hotkey.set(self._start_hotkey.upper())
            if hasattr(self, "_var_stop_hotkey"):
                self._var_stop_hotkey.set(self._stop_hotkey.upper())
        self._sel_idx = None
        self._refresh_tree()
        self._clear_settings()
        self._update_title()

    def _save_settings(self) -> None:
        """Persist the active profile name and language to settings.json."""
        try:
            with open(_SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump({
                    "active_profile": self._current_profile or "",
                    "language": self._lang,
                }, f, indent=2, ensure_ascii=False)
        except OSError:
            pass  # non-critical

    def _write_empty_profile(self, path: str) -> None:
        """Write a blank rule-set to *path*."""
        data = {
            "rules": [],
            "start_hotkey": self._start_hotkey,
            "stop_hotkey": self._stop_hotkey,
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def _save_rules(self) -> None:
        try:
            data = {
                "rules": [r.to_dict() for r in self.rules],
                "start_hotkey": self._start_hotkey,
                "stop_hotkey": self._stop_hotkey,
            }
            if self._current_profile:
                os.makedirs(_PROFILES_DIR, exist_ok=True)
                profile_path = os.path.join(_PROFILES_DIR, self._current_profile)
                with open(profile_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)
            self._save_settings()
        except OSError as exc:
            messagebox.showerror("保存失败", str(exc))

    def _load_rules(self) -> None:
        """Bootstrap the profiles library and load the last-active profile."""
        os.makedirs(_PROFILES_DIR, exist_ok=True)

        # 1. Determine which profile was last active
        active_profile: Optional[str] = None
        if os.path.isfile(_SETTINGS_PATH):
            try:
                with open(_SETTINGS_PATH, "r", encoding="utf-8") as f:
                    settings = json.load(f)
                name = settings.get("active_profile", "")
                if name and os.path.isfile(os.path.join(_PROFILES_DIR, name)):
                    active_profile = name
            except (OSError, json.JSONDecodeError):
                pass

        # 2. Fall back to any existing profile, or create profiles/default.json
        if not active_profile:
            existing = sorted(
                f for f in os.listdir(_PROFILES_DIR) if f.lower().endswith(".json")
            )
            if existing:
                active_profile = existing[0]
            else:
                active_profile = "default.json"
                default_path = os.path.join(_PROFILES_DIR, active_profile)
                try:
                    self._write_empty_profile(default_path)
                except OSError as exc:
                    messagebox.showerror("初始化失败", str(exc))
                    return

        # 3. Load the chosen profile
        profile_path = os.path.join(_PROFILES_DIR, active_profile)
        try:
            with open(profile_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            messagebox.showerror("加载失败", str(exc))
            return

        self._current_profile = active_profile
        if isinstance(data, list):
            self.rules = [Rule.from_dict(d) for d in data]
        else:
            self.rules = [Rule.from_dict(d) for d in data.get("rules", [])]
            self._start_hotkey = data.get("start_hotkey", self._start_hotkey)
            self._stop_hotkey = data.get("stop_hotkey", self._stop_hotkey)
            if hasattr(self, "_var_start_hotkey"):
                self._var_start_hotkey.set(self._start_hotkey.upper())
            if hasattr(self, "_var_stop_hotkey"):
                self._var_stop_hotkey.set(self._stop_hotkey.upper())
        self._refresh_tree()
        self._update_title()
        self._save_settings()

    # ── Profile management ────────────────────────────────────────────────────
    def _set_icon(self, win: "tk.Wm") -> None:  # type: ignore[name-defined]
        """Apply icon.ico to a Tk root or Toplevel window."""
        if os.path.isfile(_ICON_PATH):
            try:
                win.iconbitmap(_ICON_PATH)  # type: ignore[attr-defined]
            except Exception:
                pass

    def _dlg_centre(self, dlg: tk.Toplevel) -> None:
        """Centre *dlg* over the main window after it is rendered."""
        def _do() -> None:
            dlg.update_idletasks()
            w, h = dlg.winfo_width(), dlg.winfo_height()
            rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
            rw, rh = self.root.winfo_width(), self.root.winfo_height()
            dlg.geometry(f"+{rx + (rw - w) // 2}+{ry + (rh - h) // 2}")
        dlg.after(0, _do)

    def _new_profile(self) -> None:
        """Prompt for a name and create a new empty rule profile in _PROFILES_DIR."""
        dlg = tk.Toplevel(self.root)
        dlg.title("新建规则文件")
        dlg.resizable(False, False)
        dlg.grab_set()
        dlg.focus_set()
        self._set_icon(dlg)
        self._dlg_centre(dlg)

        ttk.Label(dlg, text="规则文件名称:", padding=(12, 10, 12, 4)).pack(anchor=tk.W)
        name_var = tk.StringVar()
        entry = ttk.Entry(dlg, textvariable=name_var, width=32)
        entry.pack(padx=12, pady=(0, 8), fill=tk.X)
        entry.focus_set()

        def _confirm() -> None:
            name = name_var.get().strip()
            if not name:
                messagebox.showwarning("提示", "请输入文件名称。", parent=dlg)
                return
            for ch in r'\/:*?"<>|':
                name = name.replace(ch, "_")
            fname = name + ".json"
            os.makedirs(_PROFILES_DIR, exist_ok=True)
            path = os.path.join(_PROFILES_DIR, fname)
            if os.path.isfile(path):
                if not messagebox.askyesno(
                    "文件已存在", f'规则文件 "{name}" 已存在，是否覆盖？', parent=dlg
                ):
                    return
            self._current_profile = fname
            self.rules = []
            self._sel_idx = None
            self._refresh_tree()
            self._clear_settings()
            self._update_title()
            self._save_rules()
            self._append_log(f"已创建新规则文件: {name}")
            dlg.destroy()

        dlg.bind("<Return>", lambda _: _confirm())
        btn_row = ttk.Frame(dlg, padding=(12, 4, 12, 12))
        btn_row.pack()
        ttk.Button(btn_row, text="创建", command=_confirm, width=8).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_row, text="取消", command=dlg.destroy, width=8).pack(side=tk.LEFT, padx=4)
        dlg.wait_window()

    def _pick_profile(self) -> None:
        """Show a picker dialog listing all profiles in _PROFILES_DIR."""
        os.makedirs(_PROFILES_DIR, exist_ok=True)
        profiles = sorted(f for f in os.listdir(_PROFILES_DIR) if f.lower().endswith(".json"))
        if not profiles:
            messagebox.showinfo(
                "加载规则",
                '暂无可用的规则文件。\n请先通过"导入规则"导入或"新建规则文件"创建一个规则文件。',
            )
            return

        dlg = tk.Toplevel(self.root)
        dlg.title("选择规则文件")
        dlg.resizable(False, False)
        dlg.grab_set()
        dlg.focus_set()
        self._set_icon(dlg)
        self._dlg_centre(dlg)

        ttk.Label(dlg, text="选择要加载的规则文件:", padding=(12, 10, 12, 4)).pack(anchor=tk.W)

        list_frame = ttk.Frame(dlg, padding=(12, 0, 12, 0))
        list_frame.pack(fill=tk.BOTH, expand=True)
        lb = tk.Listbox(list_frame, height=10, width=42, selectmode=tk.SINGLE,
                        activestyle="dotbox")
        vsb = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=lb.yview)
        lb.configure(yscrollcommand=vsb.set)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        for p in profiles:
            lb.insert(tk.END, os.path.splitext(p)[0])

        # Pre-select the currently active profile
        if self._current_profile in profiles:
            idx = profiles.index(self._current_profile)
            lb.selection_set(idx)
            lb.see(idx)

        def _load() -> None:
            sel = lb.curselection()
            if not sel:
                return
            fname = profiles[sel[0]]
            path = os.path.join(_PROFILES_DIR, fname)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, json.JSONDecodeError) as exc:
                messagebox.showerror("加载失败", str(exc), parent=dlg)
                return
            self._current_profile = fname
            self._apply_loaded_data(data)
            self._save_rules()  # sync to _CONFIG_PATH
            self._setup_hotkey_listener()
            self._append_log(f"已加载规则文件: {os.path.splitext(fname)[0]}")
            dlg.destroy()

        def _delete() -> None:
            sel = lb.curselection()
            if not sel:
                return
            fname = profiles[sel[0]]
            display = os.path.splitext(fname)[0]
            if not messagebox.askyesno(
                "删除规则文件",
                f'确认删除规则文件 "{display}"？\n此操作不可恢复。',
                parent=dlg,
            ):
                return
            try:
                os.remove(os.path.join(_PROFILES_DIR, fname))
            except OSError as exc:
                messagebox.showerror("删除失败", str(exc), parent=dlg)
                return
            if self._current_profile == fname:
                self._current_profile = None
                self._update_title()
            dlg.destroy()
            self._pick_profile()  # reopen with refreshed list

        lb.bind("<Double-Button-1>", lambda _: _load())
        btn_row = ttk.Frame(dlg, padding=(12, 8, 12, 12))
        btn_row.pack()
        ttk.Button(btn_row, text="加载", command=_load, width=8).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_row, text="删除", command=_delete, width=8).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_row, text="取消", command=dlg.destroy, width=8).pack(side=tk.LEFT, padx=4)
        dlg.wait_window()

    def _export_rules(self) -> None:
        path = filedialog.asksaveasfilename(
            title="导出规则",
            defaultextension=".json",
            filetypes=[("JSON 文件", "*.json"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            data = {
                "rules": [r.to_dict() for r in self.rules],
                "start_hotkey": self._start_hotkey,
                "stop_hotkey": self._stop_hotkey,
            }
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            self._append_log(f"规则已导出至: {path}")
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc))

    def _import_rules(self) -> None:
        """Copy an external rule file into _PROFILES_DIR, then optionally load it."""
        src_path = filedialog.askopenfilename(
            title="选择要导入的规则文件",
            filetypes=[("JSON 文件", "*.json"), ("所有文件", "*.*")],
        )
        if not src_path:
            return
        # Validate the file is a parseable rules file before copying
        try:
            with open(src_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            messagebox.showerror("导入失败", f"无法读取文件：{exc}")
            return

        src_stem = os.path.splitext(os.path.basename(src_path))[0]

        # Ask for destination name and load preference
        dlg = tk.Toplevel(self.root)
        dlg.title("导入规则文件")
        dlg.resizable(False, False)
        dlg.grab_set()
        dlg.focus_set()
        self._set_icon(dlg)
        self._dlg_centre(dlg)

        ttk.Label(dlg, text="保存为规则文件名称:", padding=(12, 10, 12, 4)).pack(anchor=tk.W)
        name_var = tk.StringVar(value=src_stem)
        entry = ttk.Entry(dlg, textvariable=name_var, width=32)
        entry.pack(padx=12, pady=(0, 6), fill=tk.X)
        entry.focus_set()

        load_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(dlg, text="导入后立即加载", variable=load_var).pack(
            padx=12, anchor=tk.W, pady=(0, 8)
        )

        def _confirm() -> None:
            name = name_var.get().strip()
            if not name:
                messagebox.showwarning("提示", "请输入文件名称。", parent=dlg)
                return
            for ch in r'\/:*?"<>|':
                name = name.replace(ch, "_")
            fname = name + ".json"
            os.makedirs(_PROFILES_DIR, exist_ok=True)
            dest = os.path.join(_PROFILES_DIR, fname)
            if os.path.isfile(dest):
                if not messagebox.askyesno(
                    "文件已存在", f'规则文件 "{name}" 已存在，是否覆盖？', parent=dlg
                ):
                    return
            try:
                shutil.copy2(src_path, dest)
            except OSError as exc:
                messagebox.showerror("导入失败", str(exc), parent=dlg)
                return
            self._append_log(f"已导入规则文件: {name}")
            if load_var.get():
                self._current_profile = fname
                self._apply_loaded_data(data)
                self._save_rules()
                self._setup_hotkey_listener()
                self._append_log(f"已加载规则文件: {name}")
            dlg.destroy()

        dlg.bind("<Return>", lambda _: _confirm())
        btn_row = ttk.Frame(dlg, padding=(12, 4, 12, 12))
        btn_row.pack()
        ttk.Button(btn_row, text="导入", command=_confirm, width=8).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_row, text="取消", command=dlg.destroy, width=8).pack(side=tk.LEFT, padx=4)
        dlg.wait_window()

    # ── Close ─────────────────────────────────────────────────────────────────
    def _on_close(self) -> None:
        self._stop()
        self._stop_hotkey_listener()
        self._save_rules()
        self.root.destroy()


# ── DPI awareness ────────────────────────────────────────────────────────────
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


# ── Entry point ───────────────────────────────────────────────────────────────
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
