import unittest

from companion_cli.hub.commands import Command, parse


class CommandTests(unittest.TestCase):
    def test_commands_and_quoted_names(self):
        self.assertEqual(parse('/agent new kiro "Code Reviewer"'), Command("agent", ("new", "kiro", "Code Reviewer")))
        self.assertEqual(parse('/New Agent codex'), Command("agent", ("new", "codex")))
        self.assertIsNone(parse('plain prompt'))
        self.assertIsNone(parse('//literal slash'))

    def test_incomplete_quotes_are_errors(self):
        with self.assertRaises(ValueError):
            parse('/agent new "unfinished')

    def test_windows_paths_preserve_backslashes_with_or_without_quotes(self):
        self.assertEqual(parse(r'/workspace C:\Projects\Demo').arguments, (r'C:\Projects\Demo',))
        self.assertEqual(parse('/workspace "C:\\My Projects\\Demo\\"').arguments, ('C:\\My Projects\\Demo\\',))
        self.assertEqual(parse(r'/provider add review C:\Tools\agent.exe acp --stdio').arguments,
                         ('add', 'review', r'C:\Tools\agent.exe', 'acp', '--stdio'))

    def test_opposite_quotes_can_be_included_in_an_argument(self):
        self.assertEqual(parse('/answer 1 q \'Say "hello"\'').arguments, ('1', 'q', 'Say "hello"'))
