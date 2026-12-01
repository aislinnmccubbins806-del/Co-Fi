"""Bounded native Windows console input, including vertical mouse wheel events."""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes


class _Coord(ctypes.Structure):
    _fields_ = [('X', ctypes.c_short), ('Y', ctypes.c_short)]


class _Char(ctypes.Union):
    _fields_ = [('UnicodeChar', ctypes.c_wchar), ('AsciiChar', ctypes.c_char)]


class _Key(ctypes.Structure):
    _fields_ = [('down', wintypes.BOOL), ('repeat', wintypes.WORD),
                ('virtual', wintypes.WORD), ('scan', wintypes.WORD),
                ('char', _Char), ('control', wintypes.DWORD)]


class _Mouse(ctypes.Structure):
    _fields_ = [('position', _Coord), ('buttons', wintypes.DWORD),
                ('control', wintypes.DWORD), ('flags', wintypes.DWORD)]


class _Payload(ctypes.Union):
    _fields_ = [('key', _Key), ('mouse', _Mouse), ('padding', ctypes.c_byte * 16)]


class _Record(ctypes.Structure):
    _fields_ = [('kind', wintypes.WORD), ('event', _Payload)]


class InputDecoder:
    """Translate records without terminal I/O; retain sub-notch wheel deltas."""
    def __init__(self):
        self.wheel_remainder = 0
        self.high_surrogate = None

    def key(self, down: bool, repeat: int, virtual: int, scan: int, char: str):
        if not down or repeat <= 0:
            return []
        count = min(repeat, 32)
        if char and char != '\x00':
            value = ord(char)
            if 0xD800 <= value <= 0xDBFF:
                self.high_surrogate = value
                return []
            if 0xDC00 <= value <= 0xDFFF:
                high, self.high_surrogate = self.high_surrogate, None
                if high is None:
                    return []
                char = chr(0x10000 + ((high - 0xD800) << 10) + value - 0xDC00)
            else:
                self.high_surrogate = None
            return [('key', char)] * count
        self.high_surrogate = None
        # Navigation and editing keys use the conventional msvcrt scan bytes.
        scans = {0x21: 'I', 0x22: 'Q', 0x23: 'O', 0x24: 'G',
                 0x25: 'K', 0x26: 'H', 0x27: 'M', 0x28: 'P',
                 0x2D: 'R', 0x2E: 'S'}
        if virtual in scans:
            return [('special', scans[virtual])] * count
        return []

    def mouse(self, flags: int, buttons: int):
        if flags != 0x0004:  # MOUSE_WHEELED, not horizontal wheel/click/move.
            return []
        delta = ctypes.c_short((buttons >> 16) & 0xffff).value
        self.wheel_remainder += delta
        notches = abs(self.wheel_remainder) // 120
        if notches == 0:
            return []
        direction = 1 if self.wheel_remainder > 0 else -1
        self.wheel_remainder -= direction * notches * 120
        return [('scroll', direction * min(notches * 3, 96))]


class WindowsConsoleInput:
    """Sole reader for a console handle; call close() in a finally block."""
    @classmethod
    def try_open(cls):
        if os.name != 'nt':
            return None
        import msvcrt
        try:
            handle = msvcrt.get_osfhandle(sys.stdin.fileno())
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            kernel.GetConsoleMode.restype = wintypes.BOOL
            kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            kernel.SetConsoleMode.restype = wintypes.BOOL
            kernel.GetNumberOfConsoleInputEvents.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            kernel.GetNumberOfConsoleInputEvents.restype = wintypes.BOOL
            kernel.ReadConsoleInputW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Record), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
            kernel.ReadConsoleInputW.restype = wintypes.BOOL
            mode = wintypes.DWORD()
            if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
                return None
            # Extended flags enable disabling Quick Edit, which otherwise steals
            # mouse input. Disable line/echo/processed/VT input for raw records.
            desired = (mode.value | 0x0010 | 0x0080) & ~(0x0040 | 0x0001 | 0x0002 | 0x0004 | 0x0200)
            reader = cls(kernel, handle, mode.value)
            if not kernel.SetConsoleMode(handle, desired):
                return None
            return reader
        except (AttributeError, OSError, ValueError):
            return None

    def __init__(self, kernel, handle, original_mode):
        self.kernel, self.handle, self.original_mode = kernel, handle, original_mode
        self.decoder = InputDecoder()
        self.closed = False

    def poll(self):
        if self.closed:
            return []
        count = wintypes.DWORD()
        if not self.kernel.GetNumberOfConsoleInputEvents(self.handle, ctypes.byref(count)):
            raise OSError('Console input event query failed')
        if count.value == 0:
            return []
        records = (_Record * min(count.value, 32))()
        read = wintypes.DWORD()
        if not self.kernel.ReadConsoleInputW(self.handle, records, len(records), ctypes.byref(read)):
            raise OSError('Console input event read failed')
        events = []
        for record in records[:read.value]:
            if record.kind == 1:
                key = record.event.key
                events.extend(self.decoder.key(bool(key.down), key.repeat, key.virtual, key.scan, key.char.UnicodeChar))
            elif record.kind == 2:
                mouse = record.event.mouse
                events.extend(self.decoder.mouse(mouse.flags, mouse.buttons))
        return events

    def close(self):
        if not self.closed:
            self.closed = True
            if not self.kernel.SetConsoleMode(self.handle, self.original_mode):
                raise OSError('Could not restore console input mode')
