#!/usr/bin/env python3
"""Stop hook: send the agent back while its edits are not landed.

The hook reads the session transcript for the files that the session edited,
in the main agent and in its subagents. It blocks the stop when one of those
files has uncommitted changes, or is in a commit that no remote has. The agent
passes the check by landing the work, or by ending its final message with a
line that starts with "Not landed:" and gives the reason.

Claude Code runs the hook with no argument, and the edits are its Edit, Write
and NotebookEdit calls. Codex runs it with `--codex`, and the edits are its
file changes, which apply_patch makes. Codex puts no limit on how often a hook
blocks one turn, so with `--codex` the hook stops blocking after
CODEX_MAX_BLOCKS blocks in a turn.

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
REASON_HEAD = "Files that this session edited are not landed:"
CODEX_MAX_BLOCKS = 3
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


def codex_items(path: str):
    """Yield each completed item in a Codex transcript file with its turn."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"item_completed"' not in line:
                    continue
                try:
                    payload = json.loads(line)["payload"]
                    item = payload["item"]
                except (ValueError, KeyError, TypeError):
                    continue
                if isinstance(item, dict) and payload.get("type") == "item_completed":
                    yield item, payload.get("turn_id")
    except OSError:
        return


def codex_transcripts(transcript_path: str) -> list[str]:
    """Return a Codex transcript and the transcripts of the subagents under it."""
    # Transcripts are sessions/<year>/<month>/<day>/rollout-<time>-<thread>.jsonl.
    sessions = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(transcript_path)))
    )
    paths = [transcript_path]
    for path in paths:
        for item, _ in codex_items(path):
            thread = item.get("agent_thread_id")
            if item.get("type") != "SubAgentActivity" or not isinstance(thread, str):
                continue
            pattern = os.path.join(
                sessions, "*", "*", "*", f"rollout-*-{glob.escape(thread)}.jsonl"
            )
            paths += [found for found in glob.glob(pattern) if found not in paths]
    return paths


def codex_edited_files(transcript_path: str, cwd: str) -> set[str]:
    """Return the real paths of the files that a Codex session's file changes wrote."""
    files: set[str] = set()
    for path in codex_transcripts(transcript_path):
        for item, _ in codex_items(path):
            changes = item.get("changes")
            if item.get("type") != "FileChange" or not isinstance(changes, dict):
                continue
            for target, change in changes.items():
                moved_to = change.get("move_path") if isinstance(change, dict) else None
                for name in (target, moved_to):
                    if isinstance(name, str) and name:
                        files.add(os.path.realpath(os.path.join(cwd, name)))
    return files


def codex_blocks(transcript_path: str, turn_id: object) -> int:
    """Count how often this hook has already blocked a Codex turn."""
    blocks = 0
    for item, turn in codex_items(transcript_path):
        if item.get("type") != "HookPrompt" or turn != turn_id:
            continue
        fragments = item.get("fragments")
        if isinstance(fragments, list) and any(
            isinstance(fragment, dict)
            and str(fragment.get("text", "")).startswith(REASON_HEAD)
            for fragment in fragments
        ):
            blocks += 1
    return blocks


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
    transcript_path = os.path.expanduser(transcript_path)
    if "--codex" in sys.argv[1:]:
        if payload.get("stop_hook_active"):
            # The turn goes on because a Stop hook blocked it. When the count
            # finds no block of this hook, it cannot be relied on to end them.
            blocks = codex_blocks(transcript_path, payload.get("turn_id"))
            if not 0 < blocks < CODEX_MAX_BLOCKS:
                return 0
        files = codex_edited_files(transcript_path, payload.get("cwd") or os.getcwd())
    else:
        files = edited_files(transcript_path)
    findings = unlanded(files)
    if not findings:
        return 0
    reason = "\n".join(
        [
            REASON_HEAD,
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
