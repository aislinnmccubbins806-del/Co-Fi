import ctypes
import os
import unittest
from types import SimpleNamespace

from companion_cli.hub.windows_input import InputDecoder, WindowsConsoleInput, _Record, _Key, _Mouse


class ConsoleInputTests(unittest.TestCase):
    def test_wheel_accumulates_and_changes_direction(self):
        decoder = InputDecoder()
        self.assertEqual(decoder.mouse(4, 60 << 16), [])
        self.assertEqual(decoder.mouse(4, 60 << 16), [('scroll', 3)])
        self.assertEqual(decoder.mouse(4, ((-240) & 0xffff) << 16), [('scroll', -6)])
        self.assertEqual(decoder.mouse(8, 120 << 16), [])
        self.assertEqual(decoder.mouse(0, 1), [])

    def test_keys_control_unicode_navigation_and_repeat_bound(self):
        decoder = InputDecoder()
        self.assertEqual(decoder.key(True, 1, 0, 0, '\x15'), [('key', '\x15')])
        self.assertEqual(decoder.key(True, 1, 0, 0, 'é'), [('key', 'é')])
        self.assertEqual(decoder.key(True, 1, 0, 0, 'à'), [('key', 'à')])
        self.assertEqual(decoder.key(False, 1, 0x21, 0, '\0'), [])
        self.assertEqual(decoder.key(True, 1, 0x21, 0, '\0'), [('special', 'I')])
        self.assertEqual(len(decoder.key(True, 65535, 0, 0, 'x')), 32)
        self.assertEqual(decoder.key(True, 1, 0, 0, '\ud83d'), [])
        self.assertEqual(decoder.key(True, 1, 0, 0, '\ude00'), [('key', '😀')])

    def test_close_restores_mode_once(self):
        calls = []
        kernel = SimpleNamespace(SetConsoleMode=lambda handle, mode: calls.append((handle, mode)) or True)
        reader = WindowsConsoleInput(kernel, 123, 456)
        reader.close()
        reader.close()
        self.assertEqual(calls, [(123, 456)])
        self.assertEqual(reader.poll(), [])

    def test_poll_is_bounded_and_keeps_special_keys_distinct(self):
        calls = []
        def count(handle, result):
            result._obj.value = 10000
            return True
        def read(handle, records, requested, result):
            calls.append(requested)
            records[0].kind = 1
            records[0].event.key.down = True
            records[0].event.key.repeat = 1
            records[0].event.key.virtual = 0x28
            records[1].kind = 2
            records[1].event.mouse.flags = 4
            records[1].event.mouse.buttons = 120 << 16
            result._obj.value = 2
            return True
        reader = WindowsConsoleInput(SimpleNamespace(GetNumberOfConsoleInputEvents=count,
                                                      ReadConsoleInputW=read), 1, 0)
        self.assertEqual(reader.poll(), [('special', 'P'), ('scroll', 3)])
        self.assertEqual(calls, [32])

    def test_empty_poll_does_not_read(self):
        def count(handle, result):
            result._obj.value = 0
            return True
        reader = WindowsConsoleInput(SimpleNamespace(GetNumberOfConsoleInputEvents=count), 1, 0)
        self.assertEqual(reader.poll(), [])

    @unittest.skipUnless(os.name == 'nt', 'Windows ABI')
    def test_native_structure_layout(self):
        self.assertEqual(ctypes.sizeof(_Key), 16)
        self.assertEqual(ctypes.sizeof(_Mouse), 16)
        self.assertEqual(ctypes.sizeof(_Record), 20)
        self.assertEqual(_Record.event.offset, 4)


if __name__ == '__main__':
    unittest.main()
