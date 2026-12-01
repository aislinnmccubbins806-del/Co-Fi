import tempfile
import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
from jsonschema import Draft202012Validator

from companion_cli.hub.command_request import CommandRequest


class CommandRequestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.workspace = self.base / "workspace"
        self.workspace.mkdir()
        (self.workspace / "tests").mkdir()
        (self.base / "outside").mkdir()
        self.document = {"version": 1, "argv": ["python", "-c", "print('hello')", ""],
                         "cwd": "tests", "timeout_ms": 10000, "output_limit_bytes": 4096}

    def test_validation_preserves_arguments_and_does_not_execute(self):
        with patch("subprocess.Popen") as popen:
            request = CommandRequest.from_document(self.document, self.workspace)
        popen.assert_not_called()
        self.assertEqual(request.argv, ("python", "-c", "print('hello')", ""))
        self.assertEqual(request.cwd, (self.workspace / "tests").resolve())
        self.assertEqual(request.version, 1)
        self.document["argv"][0] = "changed"
        self.assertEqual(request.argv[0], "python")

    def test_working_directory_cannot_escape_workspace(self):
        for cwd in ("../outside", str(self.base / "outside"), "missing"):
            with self.subTest(cwd=cwd), self.assertRaises(ValueError):
                CommandRequest.from_document({**self.document, "cwd": cwd}, self.workspace)

    def test_symlink_cannot_redirect_outside_workspace(self):
        link = self.workspace / "link"
        try:
            link.symlink_to(self.base / "outside", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Directory symlinks unavailable")
        with self.assertRaises(ValueError):
            CommandRequest.from_document({**self.document, "cwd": "link"}, self.workspace)

    @unittest.skipUnless(os.name == "nt", "Windows junction test")
    def test_junction_cannot_redirect_outside_workspace(self):
        link = self.workspace / "junction"
        outside = self.base / "outside"
        # cmd's mklink is a builtin. Only use controlled temporary paths with
        # no cmd metacharacters, and remove the junction itself, not its target.
        if any(char in str(path) for path in (link, outside) for char in '&|<>^()%!"'):
            self.skipTest("Temporary path contains cmd metacharacters")
        result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)],
                                capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            self.skipTest("Directory junctions unavailable")
        try:
            with self.assertRaises(ValueError):
                CommandRequest.from_document({**self.document, "cwd": "junction"}, self.workspace)
            self.assertTrue(outside.is_dir())
        finally:
            os.rmdir(link)

    def test_invalid_limits_and_arguments_are_rejected(self):
        invalid = ({"version": True}, {"timeout_ms": True}, {"timeout_ms": 999},
                   {"output_limit_bytes": 1048577}, {"argv": []}, {"argv": [""]},
                   {"argv": ["python", "bad\x00argument"]}, {"extra": "unknown"})
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(ValueError):
                CommandRequest.from_document({**self.document, **change}, self.workspace)

    def test_version_two_environment_is_immutable_and_redacted(self):
        env = [{'name': 'PRIVATE_NAME', 'value': 'private-value'}, {'name': 'EMPTY', 'value': ''}]
        document = {**self.document, 'version': 2, 'env': env}
        with patch('subprocess.Popen') as popen:
            proposal = CommandRequest.from_document(document, self.workspace)
        popen.assert_not_called()
        env[0]['value'] = 'changed'
        self.assertEqual([(item.name, item.value) for item in proposal.env],
                         [('PRIVATE_NAME', 'private-value'), ('EMPTY', '')])
        self.assertNotIn('private-value', repr(proposal))
        self.assertNotIn('PRIVATE_NAME', repr(proposal))
        empty = CommandRequest.from_document({**document, 'env': []}, self.workspace)
        self.assertEqual((empty.version, empty.env), (2, ()))

    def test_version_two_rejects_invalid_or_duplicate_environment(self):
        base = {**self.document, 'version': 2}
        invalid = [None, {}, [{'name': '', 'value': ''}], [{'name': 'BAD=NAME', 'value': ''}],
                   [{'name': 'NAME', 'value': '\x00'}], [{'name': 'a', 'value': '', 'extra': ''}],
                   [{'name': 'a', 'value': ''}, {'name': 'A', 'value': ''}],
                   [{'name': 'a', 'value': 'x' * 8192}, {'name': 'b', 'value': 'y' * 8192}],
                   [{'name': 'bad\ud800', 'value': ''}], [{'name': 'a', 'value': ''}] * 129]
        for env in invalid:
            with self.subTest(env_type=type(env).__name__, size=len(env) if isinstance(env, list) else None), \
                 self.assertRaises(ValueError):
                CommandRequest.from_document({**base, 'env': env}, self.workspace)
        for document in (base, {**self.document, 'env': []}, {**base, 'env': [], 'extra': True},
                         {**self.document, 'argv': ['bad\ud800']}):
            with self.assertRaises(ValueError):
                CommandRequest.from_document(document, self.workspace)

    def test_shared_schema_describes_version_two_structure(self):
        schema_path = Path(__file__).resolve().parents[2] / 'shared' / 'schemas' / 'command-request.schema.json'
        validator = Draft202012Validator(json.loads(schema_path.read_text(encoding='utf-8')))
        valid = {**self.document, 'version': 2, 'env': [{'name': 'TOKEN', 'value': 'example'}]}
        validator.validate(valid)
        self.assertEqual(CommandRequest.from_document(valid, self.workspace).version, 2)
        for invalid in ({**self.document, 'version': 2}, {**self.document, 'env': []},
                        {**valid, 'env': [{'name': 'BAD=NAME', 'value': ''}]},
                        {**valid, 'env': [{'name': 'N', 'value': '', 'extra': True}]}):
            self.assertFalse(validator.is_valid(invalid))
            with self.assertRaises(ValueError):
                CommandRequest.from_document(invalid, self.workspace)

    def test_versioned_terminal_input_schema_matches_private_operation_shape(self):
        schema_path = Path(__file__).resolve().parents[2] / 'shared' / 'schemas' / 'terminal-input-request.schema.json'
        validator = Draft202012Validator(json.loads(schema_path.read_text(encoding='utf-8')))
        valid = {'version': 1, 'session': 'reviewer', 'proposal_id': 3, 'input': 'line\n'}
        validator.validate(valid)
        for change in ({'version': 2}, {'session': 'bad name'}, {'proposal_id': 0},
                       {'input': ''}, {'run_id': 3}):
            with self.subTest(change=change):
                self.assertFalse(validator.is_valid({**valid, **change}))

    def test_versioned_terminal_input_proposal_result_schema(self):
        schema_path = Path(__file__).resolve().parents[2] / 'shared' / 'schemas' / 'terminal-input-proposal-result.schema.json'
        validator = Draft202012Validator(json.loads(schema_path.read_text(encoding='utf-8')))
        valid = {'version': 1, 'input_id': 3, 'state': 'pending'}
        validator.validate(valid)
        for change in ({'version': 2}, {'input_id': 0}, {'state': 'pipe_written'}, {'extra': True}):
            with self.subTest(change=change):
                self.assertFalse(validator.is_valid({**valid, **change}))


if __name__ == "__main__":
    unittest.main()
