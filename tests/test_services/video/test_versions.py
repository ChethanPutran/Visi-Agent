"""Only what differs between two versions of a video is done again."""
from src.services.video_processing.app.processors.versions import Kept, carried, changed, unchanged
from src.shared.contracts.chunks import Chunk, Track


def chunks(*parts: tuple) -> list:
    """Speech chunks from (length, content) pairs; the same letter gives the same fingerprint."""
    prints = {"a": "0000", "b": "ffff", "c": "0f0f", "d": "f0f0", "x": "3333"}
    made, at = [], 0
    for position, (length, content) in enumerate(parts):
        made.append(Chunk(track=Track.SPEECH, position=position, start=at, end=at + length,
                          fingerprint=prints[content]))
        at += length
    return made


def test_inserted_footage_leaves_the_rest_matched() -> None:
    old = chunks((10, "a"), (10, "b"), (10, "c"))
    new = chunks((10, "a"), (5, "x"), (10, "b"), (10, "c"))

    kept = unchanged(old, new, Track.SPEECH)

    assert kept == [Kept(0, 10, 0), Kept(15, 35, 10)]
    assert changed(kept, 35) == [(10, 15)]


def test_a_replaced_part_is_the_only_change() -> None:
    old = chunks((10, "a"), (10, "b"), (10, "c"))
    kept = unchanged(old, chunks((10, "a"), (10, "d"), (10, "c")), Track.SPEECH)

    assert changed(kept, 30) == [(10, 20)]
    assert unchanged([], old, Track.SPEECH) == []
    assert changed([], 30) == [(0.0, 30)]


def test_what_was_found_moves_with_its_part() -> None:
    lines = [{"start": 1, "end": 4, "text": "first"}, {"start": 12, "end": 14, "text": "gone"},
             {"start": 21, "end": 24, "text": "last"}]

    moved = carried(lines, [Kept(0, 10, 0), Kept(25, 35, 20)])

    assert [(m["start"], m["end"], m["text"]) for m in moved] == [(1, 4, "first"), (26, 29, "last")]
