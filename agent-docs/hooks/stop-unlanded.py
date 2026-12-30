#!/usr/bin/env python3
"""Claude Code Stop hook: send the agent back while its edits are not landed.

The hook reads the session transcript for the files that the session edited
with Edit, Write or NotebookEdit, in the main agent and in its subagents. It
blocks the stop when one of those files has uncommitted changes, or is in a
commit that no remote has. The agent passes the check by landing the work, or
by ending its final message with a line that starts with "Not landed:" and
gives the reason.

Files changed only through shell commands are not seen. Any error lets the
agent stop: a broken check must not trap a session.
"""

from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys

EDIT_TOOLS = {"Edit", "Write", "NotebookEdit"}
REASON_LINE = re.compile(r"(?im)^[\s>*_#-]*not landed[*_]*\s*:[*_]*\s*\S")
GIT_TIMEOUT_SECONDS = 10
MAX_LISTED = 5


def tool_uses(path: str):
    """Yield each tool call in a transcript file with the directory it ran in."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"tool_use"' not in line:
                    continue
                try:
                    record = json.loads(line)
                    content = record["message"]["content"]
                except (ValueError, KeyError, TypeError):
                    continue
                if not isinstance(content, list):
                    continue
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "tool_use":
                        yield item, record.get("cwd") or os.getcwd()
    except OSError:
        return


def edited_files(transcript_path: str) -> set[str]:
    """Return the real paths of the files that the session's edit tools wrote."""
    paths = [transcript_path]
    # Subagents write their own transcripts beside the main one.
    session_dir = os.path.splitext(transcript_path)[0]
    paths += glob.glob(os.path.join(session_dir, "subagents", "*.jsonl"))

    files: set[str] = set()
    for path in paths:
        for item, cwd in tool_uses(path):
            if item.get("name") not in EDIT_TOOLS:
                continue
            tool_input = item.get("input") or {}
            target = tool_input.get("file_path") or tool_input.get("notebook_path")
            if isinstance(target, str) and target:
                files.add(
                    os.path.realpath(os.path.join(cwd, os.path.expanduser(target)))
                )
    return files


def git(directory: str, *args: str) -> str | None:
    """Run git in a directory and return its output, or None when it fails."""
    try:
        result = subprocess.run(
            ["git", "-C", directory, *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def repo_root(path: str, cache: dict[str, str | None]) -> str | None:
    """Return the top of the work tree that holds a path, or None."""
    directory = os.path.dirname(path)
    # The file or its directory may be gone, so start at what still exists.
    while directory and not os.path.isdir(directory):
        parent = os.path.dirname(directory)
        if parent == directory:
            return None
        directory = parent
    if directory not in cache:
        top = git(directory, "rev-parse", "--show-toplevel")
        cache[directory] = top.strip() if top and top.strip() else None
    return cache[directory]


def shorten(items: list[str]) -> str:
    listed = ", ".join(items[:MAX_LISTED])
    if len(items) > MAX_LISTED:
        listed += f" and {len(items) - MAX_LISTED} more"
    return listed


def unlanded(files: set[str]) -> list[str]:
    """Describe, one line per repository, the edited files that are not landed."""
    by_repo: dict[str, list[str]] = {}
    cache: dict[str, str | None] = {}
    for path in sorted(files):
        root = repo_root(path, cache)
        if root:
            by_repo.setdefault(root, []).append(path)

    findings = []
    for root, paths in sorted(by_repo.items()):
        parts = []
        status = git(root, "status", "--porcelain", "--", *paths)
        if status and status.strip():
            dirty = [line[3:] for line in status.splitlines() if line.strip()]
            parts.append(f"uncommitted: {shorten(dirty)}")
        # Without a remote there is nowhere to push, so a commit is as landed as it gets.
        remotes = git(root, "remote")
        if remotes and remotes.strip():
            commits = git(
                root,
                "log",
                "--format=%h %s",
                "HEAD",
                "--not",
                "--remotes",
                "--",
                *paths,
            )
            if commits and commits.strip():
                parts.append(
                    f"unpushed commits: {shorten(commits.strip().splitlines())}"
                )
        if parts:
            findings.append(f"- {root}: {'; '.join(parts)}")
    return findings


def main() -> int:
    payload = json.load(sys.stdin)
    transcript_path = payload.get("transcript_path")
    if not transcript_path:
        return 0
    if REASON_LINE.search(payload.get("last_assistant_message") or ""):
        return 0
    findings = unlanded(edited_files(os.path.expanduser(transcript_path)))
    if not findings:
        return 0
    reason = "\n".join(
        [
            "Files that this session edited are not landed:",
            *findings,
            (
                "Commit and push them now, as your instructions on finishing say. "
                "If they must stay unlanded, end your final message with a line that "
                "starts with `Not landed:` and gives the reason."
            ),
        ]
    )
    json.dump({"decision": "block", "reason": reason}, sys.stdout)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # noqa: BLE001 - a broken check must not trap a session
        print(f"stop-unlanded: {error}", file=sys.stderr)
        sys.exit(0)
