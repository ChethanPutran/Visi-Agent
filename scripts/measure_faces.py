"""Error rates of face matching on your own pictures of people who have consented.

Usage: .venv/bin/python scripts/measure_faces.py FOLDER, with one folder of pictures for each person inside it.
Everything stays on this computer. Only counts are printed.
"""
import itertools
import sys
from pathlib import Path
from typing import Dict, List

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.services.face_matching.app import matcher  # noqa: E402


def error_rates(people: Dict[str, List[np.ndarray]], threshold: float) -> Dict[str, float]:
    """Over every pair of pictures: how often one person is missed, and two people are taken for one."""
    pictures = [(name, embedding) for name, embeddings in people.items() for embedding in embeddings]
    same, different = [], []
    for (first_name, first), (second_name, second) in itertools.combinations(pictures, 2):
        (same if first_name == second_name else different).append(float(np.dot(first, second)) >= threshold)
    return {"same_pairs": len(same), "missed": 1 - sum(same) / len(same) if same else float("nan"),
            "different_pairs": len(different),
            "false_match": sum(different) / len(different) if different else float("nan")}


def main(folder: Path) -> None:
    people: Dict[str, List[np.ndarray]] = {}
    skipped = 0
    for person in sorted(p for p in folder.iterdir() if p.is_dir()):
        for file in sorted(person.iterdir()):
            picture = cv2.imread(str(file))
            found = matcher.faces_in(picture) if picture is not None else []
            if len(found) != 1:
                skipped += 1
                continue
            people.setdefault(person.name, []).append(found[0]["embedding"])
    print(f"{len(people)} people, {sum(map(len, people.values()))} pictures used, {skipped} skipped")
    print("threshold  missed (same person)  false match (different people)")
    for threshold in sorted({0.3, matcher.THRESHOLD, matcher.MATCH, 0.55}):
        rates = error_rates(people, threshold)
        print(f"{threshold:9.3f}  {rates['missed']:20.1%}  {rates['false_match']:30.1%}")
    print(f"pairs compared: {rates['same_pairs']} of the same person, {rates['different_pairs']} of different people")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
