"""Inspect Windows profile lookup without revealing the profile path."""
from __future__ import annotations

import os
import uuid


def windows_profile_lookup() -> tuple[str, int | None]:
    """Return available/unavailable/unknown and an HRESULT, never the path."""
    if os.name != "nt":
        return "unsupported", None
    try:
        import ctypes
        shell = ctypes.WinDLL("shell32", use_last_error=True)
        ole = ctypes.WinDLL("ole32", use_last_error=True)
        lookup = shell.SHGetKnownFolderPath
        lookup.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p,
                           ctypes.POINTER(ctypes.c_void_p)]
        lookup.restype = ctypes.c_long
        free = ole.CoTaskMemFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = None
        # FOLDERID_Profile, passed in Windows GUID byte order.
        guid = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID("5e6c858f-0e22-4760-9afe-ea3317b67173").bytes_le)
        result = ctypes.c_void_p()
        try:
            status = int(lookup(ctypes.byref(guid), 0, None, ctypes.byref(result)))
            if status < 0:
                return "unavailable", status & 0xffffffff
            return ("available", None) if result.value else ("unknown", None)
        finally:
            if result.value:
                free(result)
    except (AttributeError, OSError, ValueError):
        return "unknown", None
