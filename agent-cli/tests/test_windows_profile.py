"""Windows profile diagnostics do not expose the profile path."""
import ctypes
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from companion_cli.hub.windows_profile import windows_profile_lookup


@unittest.skipUnless(os.name == "nt", "Windows API diagnostic")
class WindowsProfileTests(unittest.TestCase):
    def test_unavailable_profile_returns_hresult_without_path(self):
        lookup = Mock(return_value=-2147024894)  # 0x80070002
        free = Mock()
        shell = SimpleNamespace(SHGetKnownFolderPath=lookup)
        ole = SimpleNamespace(CoTaskMemFree=free)
        with patch.object(ctypes, "WinDLL", side_effect=[shell, ole]):
            self.assertEqual(windows_profile_lookup(), ("unavailable", 0x80070002))
        free.assert_not_called()

    def test_available_profile_frees_memory_without_reading_or_returning_it(self):
        def resolve(_guid, _flags, _token, result):
            ctypes.cast(result, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.c_void_p(1234)
            return 0
        lookup, free = Mock(side_effect=resolve), Mock()
        shell = SimpleNamespace(SHGetKnownFolderPath=lookup)
        ole = SimpleNamespace(CoTaskMemFree=free)
        with patch.object(ctypes, "WinDLL", side_effect=[shell, ole]):
            self.assertEqual(windows_profile_lookup(), ("available", None))
        free.assert_called_once()

    def test_missing_api_is_unknown(self):
        with patch.object(ctypes, "WinDLL", side_effect=OSError("missing")):
            self.assertEqual(windows_profile_lookup(), ("unknown", None))
