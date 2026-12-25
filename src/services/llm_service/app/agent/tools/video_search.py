from typing import Any, Callable, Dict, List, Optional, Tuple

from src.shared.storage.base import VectorStore

EXCERPTS = 3  # best matches taken for a question; each brings up to four transcript lines, so at most twelve are sent
EXCERPTS_ACROSS = 30  # the same, shared between all the videos of a multi-video question


EVERY = 10_000  # more than any video has entries


def _once(ranked: List[Any], match: Callable[[Any], Any]) -> List[Any]:
    """Each entry's first and best match: a scene is indexed both by its description and by the text in it."""
    seen: Dict[int, Any] = {}
    for entry in ranked:
        seen.setdefault(match(entry).metadata["lines"][0][0], entry)
    return list(seen.values())


def _with_each_kind(ranked: List[Any], k: int, match: Callable[[Any], Any]) -> List[Any]:
    """The k best, and the best sound and frame description if none is among them, so that speech does not crowd
    them out.
    """
    best = ranked[:k]
    for kind in ("sound", "visual"):
        if not any(match(entry).metadata.get("type") == kind for entry in best):
            best += [entry for entry in ranked[k:] if match(entry).metadata.get("type") == kind][:1]
    return best


class VideoSearchTool:
    """Handles video content indexing, search, and retrieval logic."""

    def __init__(self, vector_store: VectorStore):
        self.vector_store = vector_store

    def excerpts(self, query: str, k: int = EXCERPTS, each_line: bool = False,
                 also: Optional[str] = None) -> List[Dict[str, Any]]:
        """The best-matching parts of the transcript, best first. Matches that share or touch lines are joined, unless
        each line is wanted with its own time. The best matches of `also` are added, for a follow-up question.
        """
        best = []
        for wanted in filter(None, (query, also)):
            ranked = _once(self.vector_store.similarity_search(wanted, k=EVERY), lambda match: match)
            best += _with_each_kind(ranked, k, lambda match: match)
        return self._join(best, each_line)

    @staticmethod
    def _join(results: List[Any], each_line: bool = False) -> List[Dict[str, Any]]:
        """Turn matches of one video, best first, into excerpts without repeated lines."""
        lines: Dict[int, tuple] = {}
        best: Dict[int, int] = {}
        for rank, found in enumerate(results):
            # Frame descriptions have no neighbours
            for number, start, end, text in found.metadata.get("context", found.metadata["lines"]):
                lines[number] = (start, end, text)
                best.setdefault(number, rank)

        runs: List[List[int]] = []
        for number in sorted(lines):
            if runs and number == runs[-1][-1] + 1 and not each_line:
                runs[-1].append(number)
            else:
                runs.append([number])
        runs.sort(key=lambda run: min(best[number] for number in run))
        return [{"start": lines[run[0]][0], "end": lines[run[-1]][1], "lines": len(run),
                 "text": " ".join(lines[number][2] for number in run)}
                for run in runs]

    def search(self, query: str, k: int = EXCERPTS) -> str:
        """Centralized search formatting used by all tools."""
        return self.format(self.excerpts(query, k))

    @staticmethod
    def format(found: List[Dict[str, Any]]) -> str:
        """Excerpts as the text a model or a person reads."""
        if not found: return "No relevant content found."
        return "\n---\n".join(f"[transcript {round(e['start'], 2)}s-{round(e['end'], 2)}s] {e['text']}" for e in found)


def rank_across(stores: Dict[str, VectorStore], query: str, k: int) -> List[Tuple[str, Any]]:
    """The k best matches over several videos as (video ID, match), best first.

    Every index uses the same embedding model, so their distances can be compared. A smaller distance is better.
    """
    found: List[Tuple[float, str, Any]] = [
        (float(distance), video_id, match)
        for video_id, store in stores.items()
        for match, distance in store.similarity_search_with_score(query, k=k)]
    return [(video_id, match) for _, video_id, match in sorted(found, key=lambda entry: entry[0])[:k]]


def _once_across(ranked: List[Tuple[str, Any]]) -> List[Tuple[str, Any]]:
    """_once for (video ID, match) pairs, where line numbers repeat between videos."""
    seen: Dict[tuple, Tuple[str, Any]] = {}
    for video_id, match in ranked:
        seen.setdefault((video_id, match.metadata["lines"][0][0]), (video_id, match))
    return list(seen.values())


def search_across(stores: Dict[str, VectorStore], query: str, k: int = EXCERPTS_ACROSS,
                  each_line: bool = False) -> List[Dict[str, Any]]:
    """The best matches over several videos, each with its `video_id`. The video with the best match comes first."""
    matches: Dict[str, List[Any]] = {}
    for video_id, match in _with_each_kind(
            _once_across(rank_across(stores, query, EVERY)), k, lambda found: found[1]):
        matches.setdefault(video_id, []).append(match)
    return [{"video_id": video_id, **excerpt}
            for video_id, of_video in matches.items() for excerpt in VideoSearchTool._join(of_video, each_line)]
