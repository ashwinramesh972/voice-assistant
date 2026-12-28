"""Presses a button in the window of another program, such as "Dictate" in Claude.

Windows tells screen readers the name of every button (UI Automation). Using the name
keeps working when the window is moved or resized, which clicking a position would not.
"""

import ctypes
import os
import time

import comtypes
import comtypes.client

WAIT_SECONDS = 12    # a program that was just started needs a while to show its buttons
RETRY_SECONDS = 0.3
QUERY_LIMITED_INFORMATION = 0x1000  # Windows: the right to ask for a program's file name


class ButtonError(Exception):
    """Raised when a button cannot be found or pressed."""


def _program_of(process_id: int) -> str:
    """The file name of a running program, e.g. "claude.exe"; empty if Windows does not tell."""
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    process = ctypes.c_void_p(kernel32.OpenProcess(QUERY_LIMITED_INFORMATION, False, process_id))
    if not process:
        return ""
    try:
        path = ctypes.create_unicode_buffer(1024)
        length = ctypes.c_ulong(len(path))
        kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(length))
        return os.path.basename(path.value).lower()
    finally:
        kernel32.CloseHandle(process)


def _find(automation, uia, program: str, button: str):
    """The button in any window of the program, or None."""
    is_button = automation.CreateAndCondition(
        automation.CreatePropertyCondition(uia.UIA_NamePropertyId, button),
        automation.CreatePropertyCondition(uia.UIA_ControlTypePropertyId, uia.UIA_ButtonControlTypeId))
    windows = automation.GetRootElement().FindAll(uia.TreeScope_Children, automation.CreateTrueCondition())
    for number in range(windows.Length):
        window = windows.GetElement(number)
        if _program_of(window.CurrentProcessId) == program.lower():
            found = window.FindFirst(uia.TreeScope_Descendants, is_button)
            if found:
                return found
    return None


def _press(uia, element) -> None:
    """Press a button. On/off switches offer "toggle" instead of "invoke"."""
    for pattern_id, interface, action in (
            (uia.UIA_InvokePatternId, uia.IUIAutomationInvokePattern, "Invoke"),
            (uia.UIA_TogglePatternId, uia.IUIAutomationTogglePattern, "Toggle")):
        pattern = element.GetCurrentPattern(pattern_id)
        if pattern:
            getattr(pattern.QueryInterface(interface), action)()
            return
    raise ButtonError("it can't be pressed from outside")


def press_button(program: str, button: str, timeout: float = WAIT_SECONDS) -> None:
    """Wait until a window of the program shows the button, then press it once."""
    comtypes.CoInitialize()  # every thread that uses Windows components has to do this
    try:
        uia = comtypes.client.GetModule("UIAutomationCore.dll")
        automation = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
        end = time.monotonic() + timeout
        while True:
            try:
                element = _find(automation, uia, program, button)
                if element is not None and element.CurrentIsEnabled:
                    _press(uia, element)
                    return
            except comtypes.COMError as exc:
                # A window can close or redraw while it is searched; the next try sees the new one.
                if time.monotonic() > end:
                    raise ButtonError(f"Windows reported a problem: {exc.text or exc.hresult}") from exc
            if time.monotonic() > end:
                raise ButtonError("it isn't available right now")
            time.sleep(RETRY_SECONDS)
    finally:
        # Released before CoUninitialize, as Windows requires.
        element = automation = None
        comtypes.CoUninitialize()
