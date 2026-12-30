#!/usr/bin/env python3
"""Tests for stop-unlanded.py. Run with: python3 agent-docs/hooks/test_stop_unlanded.py"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stop-unlanded.py")


def run(*args: str, cwd: str) -> None:
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


class RepositoryCase(unittest.TestCase):
    """A cloned repository with one pushed commit, and a way to run the hook."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = os.path.realpath(temporary.name)
        self.remote = os.path.join(self.root, "remote.git")
        self.repo = os.path.join(self.root, "repo")
        run("git", "init", "--bare", "-b", "main", self.remote, cwd=self.root)
        run("git", "clone", self.remote, self.repo, cwd=self.root)
        run("git", "config", "user.email", "test@example.com", cwd=self.repo)
        run("git", "config", "user.name", "Test", cwd=self.repo)
        self.write("README.md", "one\n")
        self.commit("initial")
        run("git", "push", "-u", "origin", "HEAD:main", cwd=self.repo)
        self.transcript = os.path.join(self.root, "session.jsonl")
        open(self.transcript, "w").close()

    def write(self, name: str, text: str) -> str:
        path = os.path.join(self.repo, name)
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def commit(self, message: str) -> None:
        run("git", "add", "-A", cwd=self.repo)
        run("git", "commit", "-m", message, cwd=self.repo)

    def run_hook(self, payload: dict, *args: str) -> dict | None:
        result = subprocess.run(
            [sys.executable, HOOK, *args],
            check=False,
            input=json.dumps(payload),
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout else None


class StopUnlandedTest(RepositoryCase):
    def record_edit(
        self, path: str, transcript: str | None = None, tool: str = "Edit"
    ) -> None:
        record = {
            "type": "assistant",
            "cwd": self.repo,
            "message": {
                "content": [
                    {"type": "tool_use", "name": tool, "input": {"file_path": path}}
                ]
            },
        }
        with open(transcript or self.transcript, "a") as handle:
            handle.write(json.dumps(record) + "\n")

    def hook(self, last_message: str = "Done.") -> dict | None:
        return self.run_hook(
            {
                "transcript_path": self.transcript,
                "last_assistant_message": last_message,
            }
        )

    def test_blocks_an_uncommitted_edit(self) -> None:
        self.record_edit(self.write("README.md", "two\n"))
        decision = self.hook()
        self.assertEqual(decision["decision"], "block")
        self.assertIn("uncommitted: README.md", decision["reason"])

    def test_blocks_a_new_untracked_file(self) -> None:
        self.record_edit(self.write("new.txt", "new\n"), tool="Write")
        self.assertIn("uncommitted: new.txt", self.hook()["reason"])

    def test_blocks_a_commit_that_is_not_pushed(self) -> None:
        self.record_edit(self.write("README.md", "two\n"))
        self.commit("change the readme")
        self.assertIn("unpushed commits:", self.hook()["reason"])

    def test_allows_a_pushed_commit(self) -> None:
        self.record_edit(self.write("README.md", "two\n"))
        self.commit("change the readme")
        run("git", "push", "origin", "HEAD:main", cwd=self.repo)
        self.assertIsNone(self.hook())

    def test_allows_a_stated_reason(self) -> None:
        self.record_edit(self.write("README.md", "two\n"))
        self.assertIsNone(
            self.hook("I stopped early.\n\nNot landed: waiting for your choice.")
        )
        self.assertIsNone(self.hook("- **Not landed:** waiting for your choice."))
        self.assertIsNotNone(self.hook("The change is not landed: I forgot."))

    def test_allows_a_session_that_edited_nothing(self) -> None:
        # Changes that the session did not make are not its to land.
        self.write("README.md", "two\n")
        self.assertIsNone(self.hook())

    def test_allows_an_edit_outside_a_repository(self) -> None:
        path = os.path.join(self.root, "notes.txt")
        with open(path, "w") as handle:
            handle.write("notes\n")
        self.record_edit(path)
        self.assertIsNone(self.hook())

    def test_allows_an_ignored_file(self) -> None:
        self.write(".gitignore", "scratch/\n")
        self.commit("ignore scratch")
        run("git", "push", "origin", "HEAD:main", cwd=self.repo)
        os.mkdir(os.path.join(self.repo, "scratch"))
        self.record_edit(self.write("scratch/notes.txt", "notes\n"), tool="Write")
        self.assertIsNone(self.hook())

    def test_allows_a_commit_in_a_repository_without_a_remote(self) -> None:
        run("git", "remote", "remove", "origin", cwd=self.repo)
        self.record_edit(self.write("README.md", "two\n"))
        self.commit("change the readme")
        self.assertIsNone(self.hook())

    def test_sees_an_edit_made_by_a_subagent(self) -> None:
        subagents = os.path.join(self.root, "session", "subagents")
        os.makedirs(subagents)
        self.record_edit(
            self.write("README.md", "two\n"),
            transcript=os.path.join(subagents, "agent-1.jsonl"),
        )
        self.assertEqual(self.hook()["decision"], "block")

    def test_allows_the_stop_when_the_input_is_broken(self) -> None:
        result = subprocess.run(
            [sys.executable, HOOK],
            check=False,
            input="not json",
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


class CodexStopUnlandedTest(RepositoryCase):
    TURN = "turn-2"

    def setUp(self) -> None:
        super().setUp()
        self.sessions = os.path.join(self.root, "codex", "sessions")
        self.transcript = self.transcript_of("thread-main")

    def transcript_of(self, thread: str, day: str = "30") -> str:
        folder = os.path.join(self.sessions, "2026", "12", day)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"rollout-2026-12-{day}T10-00-00-{thread}.jsonl")
        open(path, "a").close()
        return path

    def record(
        self, item: dict, transcript: str | None = None, turn: str = TURN
    ) -> None:
        record = {
            "type": "event_msg",
            "payload": {"type": "item_completed", "turn_id": turn, "item": item},
        }
        with open(transcript or self.transcript, "a") as handle:
            handle.write(json.dumps(record) + "\n")

    def record_change(
        self, path: str, transcript: str | None = None, move_path: str | None = None
    ) -> None:
        change = {"type": "update", "move_path": move_path}
        self.record({"type": "FileChange", "changes": {path: change}}, transcript)

    def record_blocks(self, count: int, turn: str = TURN) -> None:
        text = "Files that this session edited are not landed:\n- repo"
        for _ in range(count):
            self.record(
                {"type": "HookPrompt", "fragments": [{"text": text}]}, turn=turn
            )

    def hook(self, last_message: str = "Done.", continued: bool = False) -> dict | None:
        return self.run_hook(
            {
                "transcript_path": self.transcript,
                "cwd": self.repo,
                "turn_id": self.TURN,
                "stop_hook_active": continued,
                "last_assistant_message": last_message,
            },
            "--codex",
        )

    def test_blocks_an_uncommitted_file_change(self) -> None:
        self.record_change(self.write("README.md", "two\n"))
        decision = self.hook()
        self.assertEqual(decision["decision"], "block")
        self.assertIn("uncommitted: README.md", decision["reason"])

    def test_blocks_a_commit_that_is_not_pushed(self) -> None:
        self.record_change(self.write("README.md", "two\n"))
        self.commit("change the readme")
        self.assertIn("unpushed commits:", self.hook()["reason"])

    def test_resolves_a_relative_path_from_the_working_directory(self) -> None:
        self.write("README.md", "two\n")
        self.record_change("README.md")
        self.assertIn("uncommitted: README.md", self.hook()["reason"])

    def test_sees_the_new_path_of_a_moved_file(self) -> None:
        run("git", "mv", "README.md", "MOVED.md", cwd=self.repo)
        self.commit("move the readme")
        run("git", "push", "origin", "HEAD:main", cwd=self.repo)
        self.record_change(
            os.path.join(self.repo, "README.md"),
            move_path=self.write("MOVED.md", "two\n"),
        )
        self.assertIn("uncommitted: MOVED.md", self.hook()["reason"])

    def test_allows_a_pushed_commit(self) -> None:
        self.record_change(self.write("README.md", "two\n"))
        self.commit("change the readme")
        run("git", "push", "origin", "HEAD:main", cwd=self.repo)
        self.assertIsNone(self.hook())

    def test_allows_a_stated_reason(self) -> None:
        self.record_change(self.write("README.md", "two\n"))
        self.assertIsNone(self.hook("done\n\nNot landed: waiting for your choice."))

    def test_allows_a_session_that_changed_no_file(self) -> None:
        self.write("README.md", "two\n")
        self.record({"type": "CommandExecution", "command": "git status"})
        self.assertIsNone(self.hook())

    def test_blocks_again_below_the_limit(self) -> None:
        self.record_change(self.write("README.md", "two\n"))
        self.record_blocks(2)
        self.assertEqual(self.hook(continued=True)["decision"], "block")

    def test_stops_blocking_at_the_limit(self) -> None:
        self.record_change(self.write("README.md", "two\n"))
        self.record_blocks(3)
        self.assertIsNone(self.hook(continued=True))

    def test_counts_only_the_blocks_of_this_turn(self) -> None:
        self.record_change(self.write("README.md", "two\n"))
        self.record_blocks(3, turn="turn-1")
        self.record_blocks(1)
        self.assertEqual(self.hook(continued=True)["decision"], "block")

    def test_allows_a_continued_turn_when_no_block_is_counted(self) -> None:
        # Without a count, nothing would end the blocks.
        self.record_change(self.write("README.md", "two\n"))
        self.assertIsNone(self.hook(continued=True))

    def test_sees_a_file_change_made_by_a_subagent(self) -> None:
        # The subagent of a subagent, started on the next day.
        child = self.transcript_of("thread-child")
        grandchild = self.transcript_of("thread-grandchild", day="31")
        self.record({"type": "SubAgentActivity", "agent_thread_id": "thread-child"})
        self.record(
            {"type": "SubAgentActivity", "agent_thread_id": "thread-grandchild"},
            transcript=child,
        )
        self.record_change(self.write("README.md", "two\n"), transcript=grandchild)
        self.assertEqual(self.hook()["decision"], "block")

    def test_ignores_the_transcript_of_another_session(self) -> None:
        other = self.transcript_of("thread-other")
        self.record_change(self.write("README.md", "two\n"), transcript=other)
        self.assertIsNone(self.hook())


if __name__ == "__main__":
    unittest.main()
