#!/usr/bin/env python3
"""Validate commit messages against the project's Conventional Commits pattern.

    scripts/check_commit_msg.py --file .git/COMMIT_EDITMSG   # commit-msg hook
    scripts/check_commit_msg.py --title "feat(api): ..." # PR title
    scripts/check_commit_msg.py --range origin/main..HEAD    # every commit in a range (CI)

Standard library only, so it runs anywhere (hook, CI) without installing the project.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

TYPES = ("feat", "fix", "docs", "refactor", "perf", "test", "build", "ci", "chore", "revert", "style")
SCOPES = (
    # services
    "api",
    "ingestion",
    "processing",
    "llm",
    "query",
    # shared
    "storage",
    "catalogue",
    "gate",
    "config",
    "security",
    # frontend
    "frontend",
    # repo
    "design",
    "deps",
    "docker",
    "scripts",
    "tests",
    "ci",
)
MAX_SUBJECT = 100

SUBJECT_RE = re.compile(rf"^(?P<type>{'|'.join(TYPES)})(\((?P<scope>[a-z0-9_-]+)\))?(?P<bang>!)?: (?P<desc>\S.*)$")
# Git-generated messages that are not authored by hand.
EXEMPT_RE = re.compile(r"^(Merge |Revert \"|fixup! |squash! )")
# Project rule: no AI-tool attribution in commit messages or PR descriptions.
AI_ATTRIBUTION_RE = re.compile(
    r"^\s*(co-authored-by:.*\b(claude|anthropic|copilot|chatgpt|openai|codex|cursor|gemini)\b"
    r"|.*generated (with|by) .*\b(claude|copilot|chatgpt|codex|cursor|gemini|ai)\b)",
    re.IGNORECASE,
)


def check(message: str, *, allow_exempt: bool = True) -> list[str]:
    lines = [ln for ln in message.splitlines() if not ln.startswith("#")]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return ["empty commit message"]
    subject = lines[0].rstrip()
    if allow_exempt and EXEMPT_RE.match(subject):
        return []
    errors: list[str] = []
    m = SUBJECT_RE.match(subject)
    if not m:
        errors.append(f"subject must look like '<type>(<scope>): <description>' with type in {', '.join(TYPES)}")
    else:
        scope = m.group("scope")
        if scope and scope not in SCOPES:
            errors.append(f"unknown scope '{scope}' (allowed: {', '.join(SCOPES)})")
        desc = m.group("desc")
        if desc.endswith("."):
            errors.append("subject must not end with a period")
        if desc[0].isupper():
            errors.append("description must start in lower case")
    if len(subject) > MAX_SUBJECT:
        errors.append(f"subject is {len(subject)} chars, max {MAX_SUBJECT}")
    if len(lines) > 1 and lines[1].strip():
        errors.append("leave a blank line between the subject and the body")
    if any(AI_ATTRIBUTION_RE.match(line) for line in lines):
        errors.append("remove AI attribution lines (Co-Authored-By / 'Generated with ...')")
    return errors


def _report(label: str, subject: str, errors: list[str]) -> None:
    print(f"✗ {label}: {subject!r}", file=sys.stderr)
    for e in errors:
        print(f"    - {e}", file=sys.stderr)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--file", help="path to a commit message file (commit-msg hook)")
    g.add_argument("--title", help="a single message / PR title")
    g.add_argument("--range", help="git revision range; every non-merge commit is checked")
    args = ap.parse_args()

    failed = False
    if args.file:
        with open(args.file, encoding="utf-8") as fh:
            msg = fh.read()
        errs = check(msg)
        if errs:
            _report("commit message", msg.splitlines()[0] if msg.strip() else "", errs)
            failed = True
    elif args.title is not None:
        # A PR title becomes the squash commit, so merge/revert exemptions do not apply.
        errs = check(args.title, allow_exempt=False)
        if errs:
            _report("title", args.title, errs)
            failed = True
    else:
        out = subprocess.run(
            ["git", "log", "--no-merges", "--format=%H%x00%B%x01", args.range],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        for entry in filter(str.strip, out.split("\x01")):
            sha, _, body = entry.strip().partition("\x00")
            errs = check(body)
            if errs:
                _report(sha[:10], body.splitlines()[0] if body.strip() else "", errs)
                failed = True
    if failed:
        print("\nSee 'Commit messages' in AGENTS.md.", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
