"""Smoke tests for the fixture project and local quest lifecycle."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from companion_cli.commands.parser import build_parser
from companion_cli.main import run
from companion_cli.adapters.git import git_counts
from companion_cli.storage.store import CompanionError


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "shared" / "fixtures" / "simple-project"


class CliFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name) / "project"
        shutil.copytree(FIXTURE, self.workspace)
        self.app_data = Path(self.temp.name) / "appdata"
        self.old_local = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = str(self.app_data)
        self.addCleanup(self._restore_app_data)

    def _restore_app_data(self) -> None:
        if self.old_local is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = self.old_local

    def _run(self, command: str, *extra: str) -> dict:
        args = build_parser().parse_args([command, *extra, "--workspace", str(self.workspace)])
        return run(args)

    def test_sweep_recommends_evidence_linked_quest_without_writing_project(self) -> None:
        before = sorted(path.relative_to(self.workspace).as_posix() for path in self.workspace.rglob("*"))
        self._run("init")
        state = self._run("sweep")
        quest = self._run("next-quest")
        after = sorted(path.relative_to(self.workspace).as_posix() for path in self.workspace.rglob("*"))

        self.assertEqual(before, after)
        self.assertEqual(state["signals"]["unfinishedTasks"], 3)
        self.assertIn("Add a clear startup message", quest["title"])
        self.assertEqual(quest["status"], "proposed")
        self.assertTrue(quest["sourceEvidence"])
        self.assertEqual(self._run("status")["projectState"]["recommendedQuestId"], quest["id"])

    def test_status_explains_missing_sweep(self) -> None:
        self._run("init")
        with self.assertRaisesRegex(CompanionError, "Run `companion sweep` first"):
            self._run("status")

    def test_quest_lifecycle_and_json_export(self) -> None:
        self._run("init")
        self._run("sweep")
        quest = self._run("next-quest")
        accepted = self._run("accept", quest["id"])
        self.assertEqual(accepted["status"], "accepted")
        completed = self._run("complete", quest["id"])
        self.assertEqual(completed["status"], "completed")
        self.assertIsNotNone(completed["completedAt"])
        following = self._run("next-quest")
        self.assertEqual(following["title"], "Document the local configuration")
        export = self._run("export")
        json.dumps(export)
        self.assertEqual(export["quest"]["id"], following["id"])
        self.assertEqual(len(self._run("history")["events"]), 1)
        project_schema = json.loads((ROOT / "shared" / "schemas" / "project-state.schema.json").read_text(encoding="utf-8"))
        quest_schema = json.loads((ROOT / "shared" / "schemas" / "quest.schema.json").read_text(encoding="utf-8"))
        Draft202012Validator(project_schema, format_checker=FormatChecker()).validate(export["projectState"])
        Draft202012Validator(quest_schema, format_checker=FormatChecker()).validate(export["quest"])

    def test_block_skip_and_manual_handoff_do_not_launch_providers(self) -> None:
        from unittest.mock import patch

        self._run("init")
        self._run("sweep")
        quest = self._run("next-quest")
        edited = self._run(
            "edit", quest["id"], "--title", "Write one startup note",
            "--completion-criterion", "The note is present and reviewed.",
        )
        self.assertEqual(edited["title"], "Write one startup note")
        self.assertEqual(edited["completionCriteria"], ["The note is present and reviewed."])
        blocked = self._run("block", quest["id"], "--reason", "Waiting for a design answer")
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["blockReason"], "Waiting for a design answer")
        skipped = self._run("skip", quest["id"])
        self.assertEqual(skipped["status"], "skipped")
        following = self._run("next-quest")
        self.assertEqual(following["title"], "Document the local configuration")
        self.assertEqual(self._run("history")["events"][0]["status"], "skipped")
        handoff_args = build_parser().parse_args(["handoff", "--workspace", str(self.workspace), "--provider", "codex"])
        with patch("companion_cli.adapters.providers.shutil.which", return_value="C:/fake/codex.exe") as which:
            result = run(handoff_args)
            self.assertEqual(which.call_count, 0)
        self.assertNotIn(str(self.workspace), json.dumps(result))
        self.assertFalse(result["providerLaunched"])
        self.assertFalse(result["workspacePathIncluded"])
        self.assertEqual(result["mode"], "manual-copy-only")
        provider_args = build_parser().parse_args(["providers"])
        with patch("companion_cli.adapters.providers.shutil.which", return_value=None), patch(
            "companion_cli.adapters.git.subprocess.run", side_effect=AssertionError("provider must not be started")
        ):
            inventory = run(provider_args)
        self.assertFalse(inventory["executed"])

    def test_git_summary_uses_fixed_read_only_queries(self) -> None:
        git = shutil.which("git")
        if git is None:
            self.skipTest("Git is not installed")
        repository = Path(self.temp.name) / "git-project"
        repository.mkdir()
        subprocess.run([git, "-C", str(repository), "init", "--quiet"], check=True, timeout=5)
        tracked = repository / "notes.txt"
        tracked.write_text("before\n", encoding="utf-8")
        subprocess.run([git, "-C", str(repository), "add", "notes.txt"], check=True, timeout=5)
        tracked.write_text("after\n", encoding="utf-8")
        changed, recent, evidence = git_counts(repository)
        self.assertEqual(changed, 2)  # one staged change and one unstaged change
        self.assertEqual(recent, 0)
        self.assertTrue(all("notes.txt" not in line for line in evidence))


if __name__ == "__main__":
    unittest.main()

