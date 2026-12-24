from typing import Any, Dict, List

from src.shared.storage.base import VectorStore

EXCERPTS = 3  # best matches taken for a question; each covers two transcript lines, so at most six are sent


class VideoSearchTool:
    """Handles video content indexing, search, and retrieval logic."""

    def __init__(self, vector_store: VectorStore):
        self.vector_store = vector_store

    def excerpts(self, query: str, k: int = EXCERPTS) -> List[Dict[str, Any]]:
        """The best-matching parts of the transcript, best first. Matches that share or touch lines are joined."""
        results = self.vector_store.similarity_search(query, k=k)
        lines: Dict[int, tuple] = {}
        best: Dict[int, int] = {}
        for rank, found in enumerate(results):
            for number, start, end, text in found.metadata["lines"]:
                lines[number] = (start, end, text)
                best.setdefault(number, rank)

        runs: List[List[int]] = []
        for number in sorted(lines):
            if runs and number == runs[-1][-1] + 1:
                runs[-1].append(number)
            else:
                runs.append([number])
        runs.sort(key=lambda run: min(best[number] for number in run))
        return [{"start": lines[run[0]][0], "end": lines[run[-1]][1], "lines": len(run),
                 "text": " ".join(lines[number][2] for number in run)} for run in runs]

    def search(self, query: str, k: int = EXCERPTS) -> str:
        """Centralized search formatting used by all tools."""
        found = self.excerpts(query, k)
        if not found: return "No relevant content found."
        return "\n---\n".join(f"[transcript {e['start']}s-{e['end']}s] {e['text']}" for e in found)
