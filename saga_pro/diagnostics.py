"""
Diagnostics log: a short diary of what the app did and what went wrong, kept on this PC in
%APPDATA%\\PulsefireSagaProControl\\diagnostics.log. Nothing is sent anywhere.

Some problems happen only now and then and cannot be reproduced on demand (a window that came
up as a bare title bar, battery readings that stopped). The log records starts and exits,
connection changes, errors talking to the mouse, crashes of background threads and what the
app did to recover, so the next time there is something to look at. Right-click the tray icon
and choose "Open log".

The file is capped at 512 KB; the previous one is kept as diagnostics.old.log. Writing never
raises. Nothing is written until start() is called: the app calls it in main(), so the tests
and tools that import the package leave the real log alone.
"""

from __future__ import annotations

import os
import platform
import sys
import threading
import time
import traceback
from typing import Optional

LOG_NAME = "diagnostics.log"
MAX_BYTES = 512 * 1024

_lock = threading.Lock()
_path: Optional[str] = None


def default_path() -> str:
    from .lighting import config_dir
    return os.path.join(config_dir(), LOG_NAME)


def start(path: Optional[str] = None) -> str:
    """Write the log to `path` (default: %APPDATA%\\PulsefireSagaProControl\\diagnostics.log)."""
    global _path
    _path = path or default_path()
    return _path


def stop() -> None:
    global _path
    _path = None


def log_path() -> Optional[str]:
    return _path


def old_path(path: str) -> str:
    root, ext = os.path.splitext(path)
    return f"{root}.old{ext}"


def log(message: str) -> None:
    """One entry: time, thread, message. Extra lines (tracebacks) are indented under it."""
    path = _path
    if path is None:
        return
    now = time.time()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)) + f".{int(now % 1 * 1000):03d}"
    body = message.rstrip("\n").replace("\n", "\n    ")
    line = f"{stamp} [{threading.current_thread().name}] {body}\n"
    with _lock:
        try:
            folder = os.path.dirname(path)
            if folder:
                os.makedirs(folder, exist_ok=True)
            try:
                if os.path.getsize(path) > MAX_BYTES:
                    os.replace(path, old_path(path))
            except OSError:
                pass                        # no file yet, or the old one is open somewhere
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass                            # a log must never take the app down


def log_exception(context: str, exc: Optional[BaseException] = None) -> None:
    """`context` plus the traceback of `exc` (default: the exception being handled)."""
    if exc is None:
        exc = sys.exc_info()[1]
    if exc is None:
        log(context)
        return
    log(f"{context}\n" + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))


def thread_stacks() -> str:
    """Where every thread is right now: shows what a stuck job is waiting for."""
    names = {t.ident: t.name for t in threading.enumerate()}
    parts = []
    for ident, frame in sys._current_frames().items():
        parts.append(f"Thread {names.get(ident, ident)}:\n" + "".join(traceback.format_stack(frame)).rstrip())
    return "\n".join(parts)


def system_summary(app_version: str) -> str:
    bits = "64" if sys.maxsize > 2 ** 32 else "32"
    return (f"Pulsefire Saga Pro Control {app_version} | Python {platform.python_version()} {bits}-bit "
            f"({os.path.basename(sys.executable)}) | Windows {platform.version()}")


class Changes:
    """Logs a value only when it changes, so a state repeated every 30 s fills one line, not
    thousands. When it changes, says how many times the previous value was seen."""

    def __init__(self, label: str) -> None:
        self.label = label
        self._last: Optional[str] = None
        self._seen = 0
        self._lock = threading.Lock()

    def note(self, value: str) -> None:
        with self._lock:
            if value == self._last:
                self._seen += 1
                return
            seen, self._last, self._seen = self._seen, value, 1
        log(f"{self.label}: {value}" + (f"  (previous state seen {seen} times)" if seen > 1 else ""))


def install_hooks() -> None:
    """Log crashes nobody would see under pythonw (no console): uncaught exceptions of the
    main thread and of every background thread."""
    prev_main, prev_thread = sys.excepthook, threading.excepthook

    def on_main(exc_type, exc, tb):
        log("Crash:\n" + "".join(traceback.format_exception(exc_type, exc, tb)))
        prev_main(exc_type, exc, tb)

    def on_thread(args):
        if args.exc_type is not SystemExit:
            name = args.thread.name if args.thread is not None else "?"
            log(f"Background thread {name} crashed:\n"
                + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
        prev_thread(args)

    sys.excepthook = on_main
    threading.excepthook = on_thread
