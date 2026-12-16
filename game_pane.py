"""Windows host for the game launched by this desktop worker."""
import ctypes
from ctypes import wintypes as wt
import math
import os
from threading import Event, Lock, Thread
import time

user = ctypes.WinDLL("user32", use_last_error=True)
callback_type = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


class GuiThreadInfo(ctypes.Structure):
    _fields_ = [
        ("size", wt.DWORD), ("flags", wt.DWORD), ("active", wt.HWND),
        ("focus", wt.HWND), ("capture", wt.HWND), ("menu_owner", wt.HWND),
        ("move_size", wt.HWND), ("caret", wt.HWND), ("caret_rect", wt.RECT),
    ]


def api(name, result, *arguments):
    fn = getattr(user, name)
    fn.restype, fn.argtypes = result, arguments
    return fn


enum_windows = api("EnumWindows", wt.BOOL, callback_type, wt.LPARAM)
window_pid = api("GetWindowThreadProcessId", wt.DWORD, wt.HWND, ctypes.POINTER(wt.DWORD))
visible = api("IsWindowVisible", wt.BOOL, wt.HWND)
get_rect = api("GetClientRect", wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
get_title = api("GetWindowTextW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
get_owner = api("GetWindow", wt.HWND, wt.HWND, wt.UINT)
get_style = api("GetWindowLongW", wt.LONG, wt.HWND, ctypes.c_int)
set_style = api("SetWindowLongW", wt.LONG, wt.HWND, ctypes.c_int, wt.LONG)
set_parent = api("SetParent", wt.HWND, wt.HWND, wt.HWND)
get_foreground = api("GetForegroundWindow", wt.HWND)
get_gui_info = api("GetGUIThreadInfo", wt.BOOL, wt.DWORD, ctypes.POINTER(GuiThreadInfo))
get_key_state = api("GetAsyncKeyState", wt.SHORT, ctypes.c_int)
show_async = api("ShowWindowAsync", wt.BOOL, wt.HWND, ctypes.c_int)
clip_cursor = api("ClipCursor", wt.BOOL, ctypes.POINTER(wt.RECT))
get_clip = api("GetClipCursor", wt.BOOL, ctypes.POINTER(wt.RECT))
get_window_rect = api("GetWindowRect", wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
is_enabled = api("IsWindowEnabled", wt.BOOL, wt.HWND)
enable_window = api("EnableWindow", wt.BOOL, wt.HWND, wt.BOOL)
set_pos = api("SetWindowPos", wt.BOOL, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
              ctypes.c_int, ctypes.c_int, wt.UINT)


def belongs(hwnd, pid):
    value = wt.DWORD()
    window_pid(hwnd, ctypes.byref(value))
    return value.value == pid


def find_window(pid, title=None):
    candidates = []

    @callback_type
    def visit(hwnd, _):
        if belongs(hwnd, pid) and visible(hwnd) and not get_owner(hwnd, 4):
            name = ctypes.create_unicode_buffer(256)
            get_title(hwnd, name, len(name))
            rect = wt.RECT()
            if (title is None or name.value == title) and get_rect(hwnd, ctypes.byref(rect)):
                candidates.append((rect.right * rect.bottom, hwnd))
        return True

    enum_windows(visit, 0)
    return max(candidates)[1] if candidates else None


class GamePane:
    def __init__(self, pid, bounds):
        self.pid = pid
        self.host = find_window(os.getppid(), "Altiveil · GodotProbe")
        if not self.host:
            raise ValueError("GodotProbe の表示領域が見つかりません")
        deadline = time.monotonic() + 4
        self.game = find_window(pid)
        while not self.game and time.monotonic() < deadline:
            time.sleep(0.05)
            self.game = find_window(pid)
        if not self.game:
            raise ValueError("ゲームのウィンドウが見つかりません")
        # WS_CHILD | WS_CLIPSIBLINGS; remove popup, caption and sizing borders.
        style = (get_style(self.game, -16) & ~0x80CF0000) | 0x44000000
        ctypes.set_last_error(0)
        if not set_style(self.game, -16, style) and ctypes.get_last_error():
            raise ctypes.WinError(ctypes.get_last_error())
        ctypes.set_last_error(0)
        if not set_parent(self.game, self.host) and ctypes.get_last_error():
            raise ctypes.WinError(ctypes.get_last_error())
        self._input_lock = Lock()
        self._stop = Event()
        self._input_changed = Event()
        self._mode = "game"
        self._visible = True
        self._restore_clip = False
        self._focus_game = False
        self._place(bounds, True)
        Thread(target=self._watch_release_key, name="embedded-game-input", daemon=True).start()
        Thread(target=self._apply_window_input, name="embedded-game-focus", daemon=True).start()

    def _is_foreground(self):
        return get_foreground() in (self.host, self.game) and belongs(self.host, os.getppid())

    def _watch_release_key(self):
        held = False
        while not self._stop.wait(0.025):
            pressed = self._is_foreground() and bool(get_key_state(0x78) & 0x8000)
            with self._input_lock:
                if self._stop.is_set():
                    return
                if pressed and not held and belongs(self.game, self.pid):
                    control, alt, shift = (bool(get_key_state(key) & 0x8000) for key in (0x11, 0x12, 0x10))
                    if control and alt and not shift:
                        self._set_mode("hidden")
                    elif not (control or alt or shift):
                        self._toggle_mode()
                if self._mode == "inspector" and self._is_foreground() and self._game_clip_active():
                    # Godot can reapply its client-area clip after a resize.
                    self._restore_clip = True
                    clip_cursor(None)
            held = pressed

    def _game_clip_active(self):
        clip, rect = wt.RECT(), wt.RECT()
        return (belongs(self.game, self.pid) and get_clip(ctypes.byref(clip))
                and get_window_rect(self.game, ctypes.byref(rect))
                and rect.left <= clip.left < clip.right <= rect.right
                and rect.top <= clip.top < clip.bottom <= rect.bottom)

    def _apply_window_input(self):
        disabled_by_probe = False
        while True:
            self._input_changed.wait()
            with self._input_lock:
                self._input_changed.clear()
                restore = self._mode == "game" or self._stop.is_set()
            if not belongs(self.game, self.pid):
                return
            # EnableWindow can wait for the game window thread. It must not run
            # on the shortcut or the request thread, or hold the pane state lock.
            if restore and disabled_by_probe:
                enable_window(self.game, True)
                disabled_by_probe = False
            elif not restore and is_enabled(self.game):
                enable_window(self.game, False)
                disabled_by_probe = not is_enabled(self.game)
            if self._stop.is_set() and not disabled_by_probe:
                return

    def _set_mode(self, mode):
        previous = self._mode
        self._mode = mode
        if mode != previous:
            self._focus_game = mode == "game"
        release = mode != "game" and self._is_foreground()
        if release and self._game_clip_active():
            self._restore_clip = True
        if mode == "hidden":
            show_async(self.game, 0)
        elif previous == "hidden" and self._visible:
            show_async(self.game, 4)  # SW_SHOWNOACTIVATE
        if release:
            clip_cursor(None)
        self._input_changed.set()

    def _toggle_mode(self):
        self._set_mode("inspector" if self._mode == "game" else "game")

    def update(self, bounds, show, move, input_action=None):
        with self._input_lock:
            self._visible = show
            if input_action == "toggle":
                self._toggle_mode()
            elif input_action == "resume":
                self._set_mode("game")
            if move:
                self._place(bounds, show and self._mode != "hidden")
            return self._mode

    def close(self):
        with self._input_lock:
            self._stop.set()
            self._input_changed.set()

    def consume_mouse_refocus(self):
        with self._input_lock:
            if not self._restore_clip or self._mode != "game" or not self._visible or not self._is_foreground():
                return False
            info = GuiThreadInfo(size=ctypes.sizeof(GuiThreadInfo))
            if not get_gui_info(0, ctypes.byref(info)) or info.focus != self.game:
                return False
            self._restore_clip = False
            return True

    def consume_game_focus(self):
        with self._input_lock:
            if (not self._focus_game or not self._visible or not self._is_foreground()
                    or not belongs(self.game, self.pid) or not is_enabled(self.game)):
                return None
            self._focus_game = False
            return self.game

    def is_visible(self):
        return bool(visible(self.game))

    def _place(self, bounds, show):
        if not belongs(self.game, self.pid) or not belongs(self.host, os.getppid()):
            raise ValueError("ゲーム画面との接続が終了しました")
        if len(bounds) != 4 or not all(math.isfinite(v) for v in bounds):
            raise ValueError("ゲーム表示領域が不正です")
        rect = wt.RECT()
        if not get_rect(self.host, ctypes.byref(rect)):
            raise ctypes.WinError(ctypes.get_last_error())
        left, top, right, bottom = [round(max(0, min(1, v)) * size)
                                    for v, size in zip(bounds, [rect.right, rect.bottom] * 2)]
        # HWND_TOP, no activation, refresh nonclient frame, show or hide child.
        flags = 0x0010 | 0x0020 | (0x0040 if show else 0x0080) | 0x4000
        if not set_pos(self.game, None, left, top, max(1, right-left), max(1, bottom-top), flags):
            raise ctypes.WinError(ctypes.get_last_error())
