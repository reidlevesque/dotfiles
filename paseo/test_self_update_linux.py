#!/usr/bin/env python3
"""Tests for self-update-linux.sh. Run with: python3 paseo/test_self_update_linux.py

Every test runs the updater with --dry-run in a throwaway home directory. The
`paseo` and `mise` commands there are stubs, so no test can reach or replace
the real daemon.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "self-update-linux.sh"
NODE = shutil.which("node")

PASEO_STUB = """#!/usr/bin/env bash
case "$1 $2" in
  "daemon status") cat "$HOME/status.json" ;;
  "ls --global") cat "$HOME/agents.json" ;;
  *) echo "unexpected paseo call: $*" >&2; exit 64 ;;
esac
"""

MISE_STUB = """#!/usr/bin/env bash
echo "unexpected mise call: $*" >&2
exit 64
"""


def git(*args, cwd):
    subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


@unittest.skipUnless(sys.platform == "linux", "the updater reads /proc")
@unittest.skipUnless(NODE, "node is not installed")
class DeletedBinaryCase(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="paseo-self-update-test."))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)

        stubs = self.home / "bin"
        stubs.mkdir()
        for name, body in (("paseo", PASEO_STUB), ("mise", MISE_STUB)):
            (stubs / name).write_text(body)
            (stubs / name).chmod(0o755)

        # The updater fetches the branch `strainy` into its own checkout.
        upstream = self.home / "upstream"
        upstream.mkdir()
        git("init", "--quiet", "--initial-branch=strainy", cwd=upstream)
        git("commit", "--quiet", "--allow-empty", "-m", "first", cwd=upstream)
        self.upstream = upstream

        self.state = self.home / ".local/share/paseo-update"
        self.state.mkdir(parents=True)
        git("clone", "--quiet", "--branch", "strainy", str(upstream), "src", cwd=self.state)
        self.record_installed()

        self.set_agents([])

    def record_installed(self):
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=self.upstream,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        (self.state / "installed-sha").write_text(sha)

    def node_process(self, name):
        """Start a process from a copy of the node binary and return it with the copy's path."""
        binary = self.home / name
        shutil.copy2(os.path.realpath(NODE), binary)
        process = subprocess.Popen([str(binary), "-e", "setInterval(() => {}, 1000)"])
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process, binary

    def delete_binary(self, process, binary):
        binary.unlink()
        exe = Path(f"/proc/{process.pid}/exe")
        deadline = time.monotonic() + 5
        while not os.readlink(exe).endswith(" (deleted)"):
            self.assertLess(time.monotonic(), deadline, "the kernel did not mark the binary")
            time.sleep(0.05)

    def set_daemon(self, supervisor, daemon):
        status = {
            "pid": supervisor.pid if supervisor else None,
            "workerPid": daemon.pid if daemon else None,
        }
        (self.home / "status.json").write_text(json.dumps(status))

    def set_agents(self, statuses):
        agents = [{"id": str(index), "status": status} for index, status in enumerate(statuses)]
        (self.home / "agents.json").write_text(json.dumps(agents))

    def dry_run(self):
        env = {"HOME": str(self.home), "PATH": os.environ["PATH"]}
        result = subprocess.run(
            [str(SCRIPT), "--dry-run"],
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_binary_present_is_up_to_date(self):
        supervisor, _ = self.node_process("supervisor-node")
        daemon, _ = self.node_process("daemon-node")
        self.set_daemon(supervisor, daemon)

        output = self.dry_run()

        self.assertIn(
            f"daemon binary present: supervisor {supervisor.pid}, daemon {daemon.pid}", output
        )
        self.assertIn("up to date", output)
        self.assertNotIn("would restart", output)
        self.assertNotIn("binary gone", output)

    def test_deleted_supervisor_binary_would_restart(self):
        supervisor, binary = self.node_process("supervisor-node")
        daemon, _ = self.node_process("daemon-node")
        self.delete_binary(supervisor, binary)
        self.set_daemon(supervisor, daemon)

        output = self.dry_run()

        self.assertIn(
            f"daemon binary gone: supervisor {supervisor.pid} runs from {binary} (deleted)", output
        )
        self.assertNotIn(f"daemon {daemon.pid} runs from", output)
        self.assertIn("would restart the daemon", output)
        self.assertIn("would run: mise run install:local-daemon", output)
        self.assertNotIn("up to date", output)

    def test_deleted_daemon_binary_would_restart(self):
        supervisor, _ = self.node_process("supervisor-node")
        daemon, binary = self.node_process("daemon-node")
        self.delete_binary(daemon, binary)
        self.set_daemon(supervisor, daemon)

        output = self.dry_run()

        self.assertIn(
            f"daemon binary gone: daemon {daemon.pid} runs from {binary} (deleted)", output
        )
        self.assertIn("would restart the daemon", output)
        self.assertNotIn("up to date", output)

    def test_deleted_binary_is_deferred_while_an_agent_runs(self):
        supervisor, binary = self.node_process("supervisor-node")
        self.delete_binary(supervisor, binary)
        self.set_daemon(supervisor, None)
        self.set_agents(["idle", "running"])

        output = self.dry_run()

        self.assertIn("daemon binary gone: restart deferred, 1 agents running", output)
        self.assertNotIn("would restart", output)
        self.assertNotIn("would run", output)

    def test_no_daemon_is_up_to_date(self):
        self.set_daemon(None, None)

        output = self.dry_run()

        self.assertIn("daemon binary not checked: no daemon is running", output)
        self.assertIn("up to date", output)
        self.assertNotIn("would restart", output)

    def test_failing_status_is_up_to_date(self):
        # setUp writes no status file, so the stub's `paseo daemon status` fails.
        self.assertFalse((self.home / "status.json").exists())

        output = self.dry_run()

        self.assertIn("daemon binary not checked: paseo daemon status failed", output)
        self.assertIn("up to date", output)

    def test_new_commit_updates_without_the_binary_check(self):
        supervisor, binary = self.node_process("supervisor-node")
        self.delete_binary(supervisor, binary)
        self.set_daemon(supervisor, None)
        git("commit", "--quiet", "--allow-empty", "-m", "second", cwd=self.upstream)

        output = self.dry_run()

        self.assertIn("would reset", output)
        self.assertIn("would run: mise run install:local-daemon", output)
        self.assertNotIn("daemon binary", output)
        self.assertNotIn("would restart", output)


if __name__ == "__main__":
    unittest.main()
