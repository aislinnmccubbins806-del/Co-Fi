import unittest
from companion_cli.hub.terminal import _frame_update

class FrameUpdateTests(unittest.TestCase):
    def test_initial_frame_and_no_change(self):
        frame = '\x1b[2J\x1b[Hheader\nmessage\n> '
        self.assertEqual(_frame_update(frame, None), frame)
        self.assertEqual(_frame_update(frame, frame), '')

    def test_changed_row_erases_old_content_without_clearing_screen(self):
        old = '\x1b[2J\x1b[Hheader\nlong message\n> '
        new = '\x1b[2J\x1b[Hheader\nshort\n> '
        update = _frame_update(new, old)
        self.assertIn('\x1b[2;1H\x1b[2Kshort', update)
        self.assertNotIn('header', update)
        self.assertNotIn('\x1b[2J', update)
        self.assertTrue(update.endswith('\x1b[3;3H\x1b[?25h'))

    def test_removed_rows_are_erased(self):
        update = _frame_update('\x1b[2J\x1b[H> ', '\x1b[2J\x1b[Ha\nb\nc')
        self.assertIn('\x1b[2;1H\x1b[2K', update)
        self.assertIn('\x1b[3;1H\x1b[2K', update)
