"""Rate-limited macOS native alert notifications for office disconnect / contact loss."""

from __future__ import annotations

import logging
import subprocess
import time
from typing import Callable, Optional

log = logging.getLogger(__name__)


def _default_osascript(title: str, message: str) -> None:
    safe_title = title.replace('"', "'")
    safe_msg = message.replace('"', "'")
    script = f'display notification "{safe_msg}" with title "{safe_title}"'
    try:
        subprocess.run(
            ["osascript", "-e", script],
            check=False,
            timeout=3,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception as exc:
        log.debug("macOS notification failed: %s", exc)


class SystemNotifier:
    """Fires desktop notifications only on failure (BLE drop / prolonged contact loss)."""

    def __init__(
        self,
        *,
        min_interval_sec: float = 120.0,
        sender: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.min_interval_sec = min_interval_sec
        self._sender = sender or _default_osascript
        self._last_sent_by_key: dict[str, float] = {}

    def notify_once(
        self, key: str, title: str, message: str, *, now_mono: Optional[float] = None
    ) -> bool:
        t = now_mono if now_mono is not None else time.monotonic()
        prev = self._last_sent_by_key.get(key)
        if prev is not None and (t - prev) < self.min_interval_sec:
            return False
        self._last_sent_by_key[key] = t
        self._sender(title, message)
        return True

    def reset_key(self, key: str) -> None:
        self._last_sent_by_key.pop(key, None)
