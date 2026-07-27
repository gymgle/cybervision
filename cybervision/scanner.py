"""Background scanner thread: capture screen → template match → press keys."""

import os
import queue
import threading
import time
from collections.abc import Callable

from cybervision.constants import parse_key, parse_mouse
from cybervision.deps import _KbdCtrl, _MouseCtrl, cv2, mss, np
from cybervision.models import Rule


class Scanner(threading.Thread):
    """Background thread: capture screen → template match → press keys."""

    def __init__(
        self,
        rules: list[Rule],
        interval_ms: int,
        monitor_idx: int,
        log_q: "queue.Queue[str]",
        t: Callable[[str], str] = lambda k: k,
    ) -> None:
        super().__init__(daemon=True)
        self.rules = rules
        self.interval_ms = interval_ms
        self.monitor_idx = monitor_idx
        self.log_q = log_q
        self._t = t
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
            self._log(self._t("log_unknown_action").format(key_str))
            return
        self._kbd.press(key)
        self._kbd.release(key)

    def run(self) -> None:
        self._log(self._t("log_scan_started"))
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
                        if not rule.image_path:
                            continue
                        if not os.path.isfile(rule.image_path):
                            self._log(self._t("log_image_not_found").format(rule.name))
                            continue
                        if now - rule.last_triggered < rule.cooldown:
                            continue

                        with open(rule.image_path, "rb") as _f:
                            _buf = np.frombuffer(_f.read(), dtype=np.uint8)
                        tmpl = cv2.imdecode(_buf, cv2.IMREAD_GRAYSCALE)
                        if tmpl is None:
                            self._log(self._t("log_cant_read_image").format(rule.name))
                            continue

                        th, tw = tmpl.shape[:2]
                        gh, gw = gray.shape[:2]
                        if th > gh or tw > gw:
                            self._log(self._t("log_template_too_large").format(rule.name))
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
                                self._t("log_matched").format(rule.name, f"{max_val:.3f}", rule.key)
                            )

                except Exception as exc:  # noqa: BLE001
                    self._log(self._t("log_error").format(exc))

                elapsed = time.perf_counter() - t0
                wait = max(0.0, self.interval_ms / 1000.0 - elapsed)
                self._stop_evt.wait(wait)

        self._log(self._t("log_scan_stopped"))
