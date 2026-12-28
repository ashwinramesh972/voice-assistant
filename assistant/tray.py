"""The icon near the clock and the keyboard shortcut that works in every program.

Both need a Windows message loop, so they live on their own thread with an invisible
window. This thread only reports what the user did; the bar decides what happens.
"""

import ctypes
import threading
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

# What the user did, reported through notify(kind, value)
ACTIVATE = "activate"        # shortcut or click on the icon
GREET = "greet"              # the assistant was started again while it is running
HELP = "help"
TOGGLE_WAKE = "toggle wake"  # value: whether to listen for the wake phrase
QUIT = "quit"

ALT, CTRL, SHIFT, NO_REPEAT = 0x0001, 0x0002, 0x0004, 0x4000  # NO_REPEAT: once, even if held down
SHORTCUT_TEXT = "Ctrl+Shift+A"
# The second one is for programs that need Ctrl+Shift+A themselves, and in case it is already taken.
SHORTCUTS = {SHORTCUT_TEXT: (CTRL | SHIFT | NO_REPEAT, ord("A")), "Ctrl+Alt+A": (CTRL | ALT | NO_REPEAT, ord("A"))}

ASSETS = Path(__file__).resolve().parent.parent / "assets"
CLASS_NAME = "VoiceAssistantTray"  # also how a second start finds the first one

# Windows constants
WM_DESTROY, WM_CLOSE, WM_HOTKEY, WM_NULL = 0x0002, 0x0010, 0x0312, 0x0000
WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
WM_ICON, WM_ACTIVATE_BAR = 0x8001, 0x8002  # our own messages
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MF_STRING, MF_CHECKED, MF_SEPARATOR = 0x0, 0x8, 0x800
TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x2, 0x100
IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x10, 0x40

MENU_TALK, MENU_WAKE, MENU_HELP, MENU_QUIT = 1, 2, 3, 4

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WindowClass(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


class IconData(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HANDLE),
                ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HANDLE)]


def _load_windows_functions():
    """Handles are 64-bit, but ctypes assumes 32-bit numbers unless it is told the types."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    user32.DefWindowProcW.restype = LRESULT
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, wintypes.HWND, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPVOID]
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                  wintypes.UINT]
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                      wintypes.HWND, wintypes.LPVOID]
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(IconData)]
    return user32, shell32, kernel32


def activate_running_assistant() -> bool:
    """If the assistant is already running, open its bar and return True."""
    user32, _, _ = _load_windows_functions()
    window = user32.FindWindowW(CLASS_NAME, None)
    return bool(window) and bool(user32.PostMessageW(window, WM_ACTIVATE_BAR, 0, 0))


class Tray:
    def __init__(self, notify: Callable[..., None]):
        self._notify = notify
        self._user32, self._shell32, self._kernel32 = _load_windows_functions()
        self._window = None
        self._is_listening = False
        self._tip = "Voice Assistant"
        self._problem = ""
        self._icons: dict[bool, int] = {}
        self._is_ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="assistant-tray", daemon=True)
        # Windows calls this function later, so Python must not throw it away.
        self._window_function = WNDPROC(self._on_message)
        # Explorer sends this after it restarted; every program must then add its icon again.
        self._taskbar_created = self._user32.RegisterWindowMessageW("TaskbarCreated")

    def start(self) -> str:
        """Show the icon and claim the shortcut. Returns a problem to show, or ""."""
        self._thread.start()
        self._is_ready.wait(5)
        return self._problem

    def show_state(self, is_listening: bool, state: str) -> None:
        """Blue icon while waiting for the wake phrase, grey when not."""
        self._is_listening = is_listening
        self._tip = {"on": 'Voice Assistant: say "Hey Ash"', "off": f"Voice Assistant: press {SHORTCUT_TEXT}"}.get(state, state)
        self._update_icon(NIM_MODIFY)

    def stop(self) -> None:
        if self._window:
            self._user32.PostMessageW(self._window, WM_CLOSE, 0, 0)
            self._thread.join(3)

    # --- Runs on the tray thread. ---

    def _run(self) -> None:
        try:
            self._create()
        except OSError as exc:
            self._problem = f"No icon near the clock: {exc}"
            return
        finally:
            self._is_ready.set()
        message = wintypes.MSG()
        while self._user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            self._user32.DispatchMessageW(ctypes.byref(message))
        # The class points to this object's function, so it must not outlive the object.
        self._user32.UnregisterClassW(CLASS_NAME, self._kernel32.GetModuleHandleW(None))

    def _create(self) -> None:
        instance = self._kernel32.GetModuleHandleW(None)
        window_class = WindowClass(lpfnWndProc=self._window_function, hInstance=instance, lpszClassName=CLASS_NAME)
        if not self._user32.RegisterClassW(ctypes.byref(window_class)):
            raise ctypes.WinError(ctypes.get_last_error())
        self._window = self._user32.CreateWindowExW(0, CLASS_NAME, "Voice Assistant", 0, 0, 0, 0, 0,
                                                    None, None, instance, None)
        if not self._window:
            raise ctypes.WinError(ctypes.get_last_error())
        for is_listening, name in ((True, "ash.ico"), (False, "ash-off.ico")):
            self._icons[is_listening] = self._user32.LoadImageW(None, str(ASSETS / name), IMAGE_ICON, 0, 0,
                                                                LR_LOADFROMFILE | LR_DEFAULTSIZE)
        self._update_icon(NIM_ADD)
        free = [text for number, (text, keys) in enumerate(SHORTCUTS.items(), start=1)
                if self._user32.RegisterHotKey(self._window, number, *keys)]
        if not free:
            self._problem = f"{' and '.join(SHORTCUTS)} are already used by other programs. Click the icon near the clock instead."
        elif SHORTCUT_TEXT not in free:
            self._problem = f"{SHORTCUT_TEXT} is already used by another program. Press {free[0]} instead."

    def _update_icon(self, action: int) -> None:
        data = IconData(cbSize=ctypes.sizeof(IconData), hWnd=self._window, uID=1,
                        uFlags=NIF_MESSAGE | NIF_ICON | NIF_TIP, uCallbackMessage=WM_ICON,
                        hIcon=self._icons.get(self._is_listening), szTip=self._tip[:127])
        self._shell32.Shell_NotifyIconW(action, ctypes.byref(data))

    def _on_message(self, window, message, wparam, lparam):
        if message == WM_HOTKEY or (message == WM_ICON and lparam == WM_LBUTTONUP):
            self._notify(ACTIVATE)
        elif message == WM_ACTIVATE_BAR:
            self._notify(GREET)
        elif message == WM_ICON and lparam == WM_RBUTTONUP:
            self._show_menu()
        elif message == self._taskbar_created:
            self._update_icon(NIM_ADD)
        elif message == WM_CLOSE:
            self._user32.DestroyWindow(window)
        elif message == WM_DESTROY:
            self._update_icon(NIM_DELETE)
            for number in range(1, len(SHORTCUTS) + 1):
                self._user32.UnregisterHotKey(window, number)
            self._window = None
            self._user32.PostQuitMessage(0)
        else:
            return self._user32.DefWindowProcW(window, message, wparam, lparam)
        return 0

    def _show_menu(self) -> None:
        menu = self._user32.CreatePopupMenu()
        checked = MF_CHECKED if self._is_listening else MF_STRING
        self._user32.AppendMenuW(menu, MF_STRING, MENU_TALK, f"Talk to me\t{SHORTCUT_TEXT}")
        self._user32.AppendMenuW(menu, checked, MENU_WAKE, 'Listen for "Hey Ash"')
        self._user32.AppendMenuW(menu, MF_STRING, MENU_HELP, "What can I say?")
        self._user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        self._user32.AppendMenuW(menu, MF_STRING, MENU_QUIT, "Quit")
        position = wintypes.POINT()
        self._user32.GetCursorPos(ctypes.byref(position))
        # Windows only closes the menu on a click elsewhere if our window is in front,
        # and only takes that in once the window gets one more message.
        self._user32.SetForegroundWindow(self._window)
        choice = self._user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD, position.x, position.y, 0,
                                             self._window, None)
        self._user32.PostMessageW(self._window, WM_NULL, 0, 0)
        self._user32.DestroyMenu(menu)
        if choice == MENU_TALK:
            self._notify(ACTIVATE)
        elif choice == MENU_WAKE:
            self._notify(TOGGLE_WAKE, not self._is_listening)
        elif choice == MENU_HELP:
            self._notify(HELP)
        elif choice == MENU_QUIT:
            self._notify(QUIT)
