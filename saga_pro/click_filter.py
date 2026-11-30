"""
Double-click filter: hides the extra clicks of a worn mouse switch.

A switch that "bounces" closes its contact twice when pressed once, and Windows gets two
clicks a fraction of a millisecond apart. No finger is that fast, so this filter drops:
  - a press that comes less than REPRESS_MS after the same button was released;
  - a release that comes less than MIN_HOLD_MS after the press. It is held back: if the
    button is pressed again at once it was a bounce and nothing reaches Windows; if not,
    the release is sent REPRESS_MS later, so a button never stays down by mistake.

The filter is a Windows low-level mouse hook (every mouse event of the PC passes through it,
whatever mouse it comes from). It runs in a small process of its own, started by the app:
in the app's own process the hook would have to wait for Python threads busy drawing the
window, and the whole PC's mouse would lag. The process ends when the app ends, crash
included, and Windows removes the hook with it.

    python -m saga_pro.click_filter --parent <pid>

It writes "ready" once the hook is in place, then "blocked <total>" when it dropped clicks.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from typing import Callable, Dict, List, Optional

REPRESS_MS = 20.0        # a press this soon after the release of the same button: a bounce
MIN_HOLD_MS = 5.0        # a release this soon after the press: held back, probably a bounce

LEFT, RIGHT, MIDDLE, BACK, FORWARD = range(5)


class Debouncer:
    """The filter's decisions, without Windows: `event` says whether a button event goes
    through, `due` lists the held-back releases to send now. Times in milliseconds."""

    def __init__(self, repress_ms: float = REPRESS_MS, min_hold_ms: float = MIN_HOLD_MS) -> None:
        self.repress_ms = repress_ms
        self.min_hold_ms = min_hold_ms
        self.blocked = 0                          # extra clicks kept from Windows
        self._down: Dict[int, bool] = {}          # what Windows was told
        self._last_down: Dict[int, float] = {}    # what the switch did
        self._last_up: Dict[int, float] = {}
        self._held_up: Dict[int, float] = {}      # releases held back, by button

    def event(self, button: int, down: bool, t: float) -> bool:
        if down:
            last_up = self._last_up.get(button)
            self._last_down[button] = t
            was_held = self._held_up.pop(button, None) is not None
            if self._down.get(button):
                if was_held:              # pressed again right after a held-back release
                    self.blocked += 1
                    return False
                return True               # a release this filter never saw: start again
            if last_up is not None and t - last_up < self.repress_ms:
                self.blocked += 1
                return False
            self._down[button] = True
            return True
        last_down = self._last_down.get(button)
        self._last_up[button] = t
        if not self._down.get(button):
            return False                  # the release of a press that was dropped
        if last_down is not None and t - last_down < self.min_hold_ms:
            self._held_up[button] = t
            return False
        self._down[button] = False
        return True

    def due(self, t: float) -> List[int]:
        """Held-back releases not followed by a press: the button really went up."""
        out = [b for b, held_at in self._held_up.items() if t - held_at >= self.repress_ms]
        for b in out:
            del self._held_up[b]
            self._down[b] = False
        return out

    def next_due(self) -> Optional[float]:
        return min(self._held_up.values()) + self.repress_ms if self._held_up else None


# --------------------------------------------------------------------------- the hook (Windows)

WH_MOUSE_LL = 14
HC_ACTION = 0
LLMHF_INJECTED = 0x01
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208
WM_XBUTTONDOWN, WM_XBUTTONUP = 0x020B, 0x020C
BUTTON_MESSAGES = {
    WM_LBUTTONDOWN: (LEFT, True), WM_LBUTTONUP: (LEFT, False),
    WM_RBUTTONDOWN: (RIGHT, True), WM_RBUTTONUP: (RIGHT, False),
    WM_MBUTTONDOWN: (MIDDLE, True), WM_MBUTTONUP: (MIDDLE, False),
}
INPUT_MOUSE = 0
MOUSEEVENTF_LEFTUP, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_MIDDLEUP, MOUSEEVENTF_XUP = 0x0004, 0x0010, 0x0040, 0x0100
RELEASE_FLAGS = {LEFT: (MOUSEEVENTF_LEFTUP, 0), RIGHT: (MOUSEEVENTF_RIGHTUP, 0),
                 MIDDLE: (MOUSEEVENTF_MIDDLEUP, 0), BACK: (MOUSEEVENTF_XUP, 1), FORWARD: (MOUSEEVENTF_XUP, 2)}
SYNCHRONIZE = 0x00100000
QS_ALLINPUT = 0x04FF
WAIT_OBJECT_0 = 0
PM_REMOVE = 0x0001
INFINITE = 0xFFFFFFFF
LRESULT = ctypes.c_ssize_t


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


def _user32():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.MsgWaitForMultipleObjects.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE),
                                                 wintypes.BOOL, wintypes.DWORD, wintypes.DWORD]
    user32.MsgWaitForMultipleObjects.restype = wintypes.DWORD
    user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT,
                                    wintypes.UINT, wintypes.UINT]
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    return user32


def make_hook_proc(deb: Debouncer, call_next, hook, clock=time.perf_counter):
    """The hook function: returns 1 to drop a button event, otherwise passes it on."""
    messages = BUTTON_MESSAGES

    def on_mouse(code, wparam, lparam):
        # Called for every mouse event of the PC, movements included: keep the common path short.
        if code == HC_ACTION:
            hit = messages.get(wparam)
            if hit is None and (wparam == WM_XBUTTONDOWN or wparam == WM_XBUTTONUP):
                data = MSLLHOOKSTRUCT.from_address(lparam)
                hit = (BACK if (data.mouseData >> 16) == 1 else FORWARD, wparam == WM_XBUTTONDOWN)
            if hit is not None:
                data = MSLLHOOKSTRUCT.from_address(lparam)
                if not data.flags & LLMHF_INJECTED and not deb.event(hit[0], hit[1], clock() * 1000.0):
                    return 1
        return call_next(hook, code, wparam, lparam)

    return on_mouse


def run_hook(parent_pid: int, out=None) -> int:
    """The filter process: install the hook and pump messages until the app ends."""
    out = out if out is not None else sys.stdout
    user32 = _user32()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    parent = kernel32.OpenProcess(SYNCHRONIZE, False, parent_pid)
    if not parent:
        print(f"app process {parent_pid} not found", file=sys.stderr)
        return 2

    deb = Debouncer()
    clock = time.perf_counter
    hook = wintypes.HHOOK()
    proc = HOOKPROC(make_hook_proc(deb, user32.CallNextHookEx, hook, clock))
    hook.value = user32.SetWindowsHookExW(WH_MOUSE_LL, proc, kernel32.GetModuleHandleW(None), 0)
    if not hook.value:
        print(f"SetWindowsHookEx failed: {ctypes.get_last_error()}", file=sys.stderr)
        return 3

    def say(line: str) -> None:
        if out is not None:
            try:
                out.write(line + "\n")
                out.flush()
            except (OSError, ValueError):
                pass

    say("ready")
    reported = 0
    msg = wintypes.MSG()
    handles = (wintypes.HANDLE * 1)(parent)
    try:
        while True:
            due_at = deb.next_due()
            timeout = INFINITE if due_at is None else max(0, int(due_at - clock() * 1000.0) + 1)
            res = user32.MsgWaitForMultipleObjects(1, handles, False, timeout, QS_ALLINPUT)
            if res == WAIT_OBJECT_0:
                return 0                                  # the app ended
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                pass                                      # runs the hook (sent messages)
            for button in deb.due(clock() * 1000.0):
                flags, xbutton = RELEASE_FLAGS[button]
                inp = INPUT(type=INPUT_MOUSE)
                inp.mi = MOUSEINPUT(0, 0, xbutton, flags, 0, 0)
                user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
            if deb.blocked != reported:
                reported = deb.blocked
                say(f"blocked {reported}")
    finally:
        user32.UnhookWindowsHookEx(hook)
        kernel32.CloseHandle(parent)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Double-click filter (started by the app)")
    parser.add_argument("--parent", type=int, required=True, help="process id of the app")
    args = parser.parse_args(argv)
    return run_hook(args.parent)


# --------------------------------------------------------------------------- in the app

CREATE_NO_WINDOW = 0x08000000
HIGH_PRIORITY_CLASS = 0x00000080      # every mouse event of the PC waits for the hook
PACKAGE_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ClickFilterProcess:
    """Starts and stops the filter process. `on_ready()`, `on_blocked(total)` and
    `on_exit(code, error_text)` are called from a background thread."""

    def __init__(self, on_ready: Callable[[], None], on_blocked: Callable[[int], None],
                 on_exit: Callable[[Optional[int], str], None], python: Optional[str] = None) -> None:
        self._on_ready = on_ready
        self._on_blocked = on_blocked
        self._on_exit = on_exit
        self._python = python or sys.executable
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            proc = subprocess.Popen(
                [self._python, "-m", "saga_pro.click_filter", "--parent", str(os.getpid())],
                cwd=PACKAGE_PARENT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, creationflags=CREATE_NO_WINDOW | HIGH_PRIORITY_CLASS)
            self._proc = proc
        threading.Thread(target=self._watch, args=(proc,), name="click-filter", daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()

    def _watch(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:
            line = line.strip()
            if line == "ready":
                self._on_ready()
            elif line.startswith("blocked "):
                try:
                    self._on_blocked(int(line.split()[1]))
                except ValueError:
                    pass
        code = proc.wait()
        err = proc.stderr.read().strip() if proc.stderr else ""
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                pipe.close()
        with self._lock:
            stopped = self._proc is not proc          # stopped on purpose
            if not stopped:
                self._proc = None
        if not stopped:
            self._on_exit(code, err)


if __name__ == "__main__":
    sys.exit(main())
