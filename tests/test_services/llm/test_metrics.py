"""The retrieval measures and transcript checks give the values worked out by hand."""
import math

from src.services.query_services.app.domain.metrics import covers, retrieval_metrics, transcript_checks

NEEDS = [{"video": "a", "start": 0, "end": 4}, {"video": "b", "start": 10, "end": 14}]
RANKED = [("a", 20, 30), ("a", 0, 8), ("c", 10, 14), ("b", 8, 16)]


def test_measures_at_each_cutoff() -> None:
    made = retrieval_metrics(RANKED, NEEDS, cutoffs=(1, 3, 4))
    assert made["reciprocal_rank"] == 0.5
    assert made["at"][1] == {"hit": 0.0, "recall": 0.0, "precision": 0.0, "ndcg": 0.0}
    assert (made["at"][3]["hit"], made["at"][3]["recall"], made["at"][3]["precision"]) == (1.0, 0.5, 1 / 3)
    best = 1 + 1 / math.log2(3)
    assert made["at"][4]["ndcg"] == (1 / math.log2(3) + 1 / math.log2(5)) / best


def test_nothing_relevant() -> None:
    assert retrieval_metrics([("c", 0, 4)], NEEDS)["reciprocal_rank"] == 0.0


def test_a_sliver_of_overlap_does_not_count() -> None:
    assert not covers("a", 3.7, 9, NEEDS[0]) and covers("a", 2, 9, NEEDS[0])


def test_split_and_missing_lines() -> None:
    needs = [{"start": 0, "end": 4}, {"start": 10, "end": 14}, {"start": 20, "end": 24}]
    segments = [{"start": 0, "end": 4}, {"start": 10, "end": 12}, {"start": 12, "end": 14}]
    assert transcript_checks(segments, needs) == (1, 1)
