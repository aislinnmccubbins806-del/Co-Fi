"""Explicit Windows Unicode clipboard writes; never execute copied text."""
import ctypes
import os
from ctypes import wintypes


def copy_text(text: str) -> None:
    if os.name != 'nt':
        raise ValueError('Clipboard copying currently requires Windows')
    if not text or '\x00' in text:
        raise ValueError('Nothing to copy or text contains a null character')
    data = (text + '\x00').encode('utf-16-le')
    if len(data) > 2_000_000:
        raise ValueError('Text is too large for clipboard copying; try /copy reply')
    user = ctypes.WinDLL('user32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    user.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
        wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
    user.CreateWindowExW.restype = wintypes.HWND
    user.DestroyWindow.argtypes = [wintypes.HWND]
    user.DestroyWindow.restype = wintypes.BOOL
    user.OpenClipboard.argtypes = [wintypes.HWND]
    user.OpenClipboard.restype = wintypes.BOOL
    user.EmptyClipboard.argtypes = []
    user.EmptyClipboard.restype = wintypes.BOOL
    user.CloseClipboard.argtypes = []
    user.CloseClipboard.restype = wintypes.BOOL
    user.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user.SetClipboardData.restype = wintypes.HANDLE
    kernel.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel.GlobalLock.restype = ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel.GlobalUnlock.restype = wintypes.BOOL
    kernel.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel.GlobalFree.restype = wintypes.HGLOBAL
    # A hidden local window owns the clipboard during transfer, including when
    # a terminal host supplies no console HWND. No UI or message loop is needed.
    window = user.CreateWindowExW(0, 'STATIC', 'Cof-Ai clipboard', 0,
                                 0, 0, 0, 0, None, None, None, None)
    if not window:
        raise OSError('Could not create clipboard owner')
    memory = None
    opened = False
    try:
        memory = kernel.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        if not memory:
            raise OSError('Could not allocate clipboard data')
        address = kernel.GlobalLock(memory)
        if not address:
            raise OSError('Could not access clipboard data')
        try:
            ctypes.memmove(address, data, len(data))
        finally:
            kernel.GlobalUnlock(memory)
        if not user.OpenClipboard(window):
            raise OSError('Clipboard is busy or unavailable; retry /copy')
        opened = True
        if not user.EmptyClipboard():
            raise OSError('Could not clear clipboard')
        if not user.SetClipboardData(13, memory):  # CF_UNICODETEXT
            raise OSError('Could not write clipboard text')
        memory = None  # Windows now owns this allocation.
    finally:
        if opened:
            user.CloseClipboard()
        if memory:
            kernel.GlobalFree(memory)
        user.DestroyWindow(window)
