"""Standard retrieval measures for one question, and checks of how its answer lines were transcribed.

A `need` is a line that holds part of the answer: {"video", "start", "end"}. A match is (video, start, end) of one
indexed chunk. A chunk is relevant if it covers any need; grading is binary.
"""
import math
from typing import Any, Dict, List, Sequence, Tuple

CUTOFFS = (1, 3, 5, 10)
Match = Tuple[str, float, float]


def covers(video: str, start: float, end: float, need: Dict[str, Any]) -> bool:
    """Whether a stretch of video holds a needed line. A small overlap from an inexact time does not count."""
    overlap = min(end, need["end"]) - max(start, need["start"])
    return video == need["video"] and overlap > min(1.0, (need["end"] - need["start"]) / 2)


def retrieval_metrics(ranked: Sequence[Match], needs: List[Dict[str, Any]],
                      cutoffs: Sequence[int] = CUTOFFS) -> Dict[str, Any]:
    """Measures at each cutoff K, and the reciprocal rank. `ranked` must hold every chunk, best first.

    hit: any relevant chunk in the top K. recall: share of needed lines covered by the top K. precision: share of
    the top K chunks that are relevant. ndcg: how near the top the relevant chunks are, 1 being the best possible.
    """
    relevant = [any(covers(*match, need) for need in needs) for match in ranked]
    total = sum(relevant)
    first = next((rank for rank, is_relevant in enumerate(relevant, 1) if is_relevant), None)
    at = {}
    for k in cutoffs:
        top = relevant[:k]
        gain = sum(1 / math.log2(rank + 1) for rank, is_relevant in enumerate(top, 1) if is_relevant)
        ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(k, total) + 1))
        at[k] = {
            "hit": float(any(top)),
            "recall": sum(any(covers(*match, need) for match in ranked[:k]) for need in needs) / len(needs),
            "precision": sum(top) / k,
            "ndcg": gain / ideal if ideal else 0.0,
        }
    return {"reciprocal_rank": 1 / first if first else 0.0, "at": at}


def transcript_checks(segments: List[Dict[str, Any]], needs: List[Dict[str, Any]]) -> Tuple[int, int]:
    """Of the needed lines of one video: how many are split between transcript segments, and how many are missing."""
    split = missing = 0
    for need in needs:
        length = need["end"] - need["start"]
        shares = [(min(s["end"], need["end"]) - max(s["start"], need["start"])) / length for s in segments]
        if sum(share for share in shares if share > 0) < 0.5:
            missing += 1
        elif max(shares) < 0.8:
            split += 1
    return split, missing
