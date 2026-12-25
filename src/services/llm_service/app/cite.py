"""Answers that name the source of each claim.

The excerpts are numbered and the model cites the numbers. What each number stands for is written by the program,
from what it sent, so that a source cannot be made up and a claim without one is marked.
"""
import re
from typing import Any, Dict, List, Optional

EXCERPTS = 8  # who, what, where, when, why and how need more of one video than a single fact does
INSTRUCTION = """Answer in short points, one claim to a line, each starting with "- ". End every claim with the number
of the excerpt that states it, such as [2]. If it is not stated but follows from what is seen or heard, write
"likely" and end with [inferred 2]. For what the excerpts do not say, such as where, when or why, write that it is
"not stated in the video". Name a person only if the video names them. Give a purpose or cause only if the video
states one, and do not assign blame. Never write a time or a source yourself. This replaces any limit on length."""
UNSOURCED = "(no source given)"
# A line saying that something is missing has no source to give
SAYS_NOTHING = re.compile(r"\b(not (stated|named|mentioned|shown|said|specified)|(do|does) not (say|show|state))\b", re.I)
CITED = re.compile(r"\[(inferred )?(\d+(?:\s*,\s*\d+)*)\]", re.IGNORECASE)


def _clock(seconds: float) -> str:
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def _kind(text: str) -> str:
    """What an excerpt is. Frame descriptions and sounds are indexed with a mark, speech without one."""
    if text.startswith("(seen) "):
        return "seen on screen"
    return "heard" if text.startswith("(heard) ") else "said"


def number(found: List[Dict[str, Any]], names: Optional[Dict[str, str]] = None) -> str:
    """The lines as the model reads them, each on its own so that it has its own time. `names` are the videos,
    when there are several.
    """
    return "\n---\n".join(
        f"[{n}] ({_kind(e['text'])}{', ' + names[e['video_id']] if names else ''}) {e['text']}"
        for n, e in enumerate(found, 1))


def label(answer: str, found: List[Dict[str, Any]], names: Optional[Dict[str, str]] = None) -> str:
    """The answer with each cited number replaced by its source, and claims without one marked."""
    def source(cited: re.Match) -> str:
        sources = []
        for n in (int(part) for part in cited[2].split(",")):
            if not 1 <= n <= len(found):
                continue  # a number that stands for nothing is no source
            e = found[n - 1]
            name = f"{names[e['video_id']]}, " if names else ""
            sources.append(f"{name}{_kind(e['text'])}, {_clock(e['start'])}")
        if not sources:
            return ""
        return f"({'inferred from: ' if cited[1] else ''}{'; '.join(sources)})"

    lines = []
    for line in answer.splitlines():
        labelled, cited = CITED.subn(source, line.rstrip())
        claim = labelled.strip()
        if claim and not claim.endswith(":") and not SAYS_NOTHING.search(claim):
            if not cited or not re.search(r"\((?:inferred from: )?[^()]*\d:\d\d", labelled):
                labelled = f"{labelled.rstrip()} {UNSOURCED}"
        lines.append(labelled)
    return "\n".join(lines)
