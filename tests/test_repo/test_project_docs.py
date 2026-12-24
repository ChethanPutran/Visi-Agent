"""The issue list, requirements, document links and commit rules stay consistent."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DESIGN = ROOT / "docs" / "design"
DOCS = [*DESIGN.glob("*.md"), *(ROOT / n for n in ("AGENTS.md", "CONTRIBUTING.md", "SECURITY.md", "TODO.md"))]


def issue_rows() -> dict[str, list[str]]:
    lines = [x for x in (DESIGN / "ISSUES.md").read_text(encoding="utf-8").splitlines() if x.startswith("| ISS-")]
    rows = {x[2:10]: x.strip("| ").split(" | ") for x in lines}
    assert len(rows) == len(lines), "an issue id is used twice"
    return rows


def test_every_issue_row_has_eight_cells() -> None:
    assert [i for i, cells in issue_rows().items() if len(cells) != 8] == []


def test_every_mentioned_issue_exists() -> None:
    known = issue_rows()
    mentioned = {i for doc in DOCS for i in re.findall(r"ISS-\d{4}", doc.read_text(encoding="utf-8"))}
    assert mentioned - set(known) == set()


def test_no_requirement_was_removed() -> None:
    text = (DESIGN / "d01-requirements.md").read_text(encoding="utf-8")
    ids = [int(n) for n in re.findall(r"^\| R(\d+) \|", text, re.MULTILINE)]
    assert ids[:20] == list(range(1, 21))


def test_document_links_point_to_files() -> None:
    broken = [
        f"{doc.name}: {link}"
        for doc in DOCS
        for link in re.findall(r"\]\(([^)#]+)[^)]*\)", doc.read_text(encoding="utf-8"))
        if not link.startswith("http") and not (doc.parent / link).exists()
    ]
    assert broken == []


@pytest.mark.parametrize(
    ("message", "accepted"),
    [
        ("fix(storage): delete only the video with the exact id", True),
        ("docs: add the design record", True),
        ("Updated files.", False),
        ("fix(unknown): something", False),
        ("feat(api): " + "x" * 100, False),
        ("fix(api): a change\n\nCo-Authored-By: Claude <noreply@anthropic.com>", False),
    ],
)
def test_commit_message_rules(message: str, accepted: bool) -> None:
    script = ROOT / "scripts" / "check_commit_msg.py"
    result = subprocess.run([sys.executable, str(script), "--title", message], capture_output=True, text=True)
    assert (result.returncode == 0) is accepted, result.stderr
