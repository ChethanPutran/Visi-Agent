"""How an answer or a transcript is judged. Used by the Evaluation tab and scripts/evaluate.py."""
import re
from typing import Any, Dict, List, Optional

UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
ADMITS_UNKNOWN = re.compile(
    r"(\bnot\b|n't\b)[^.]{0,40}?\b(mention|say|said|state|specif|provid|contain|includ|discuss|cover|indicat|inform|tell|know)"
    r"|\bno (information|mention|details?)\b|\b(cannot|can't|unable to) (determine|answer|find)\b", re.IGNORECASE)


def is_correct(answer: str, question: Dict[str, Any]) -> bool:
    if question["answer_at"] is None:
        return bool(ADMITS_UNKNOWN.search(answer))
    # Whole words, so that "no" is not found in "not"; common endings are allowed. A number may be followed by
    # its unit ("500g"), but not by more digits: "9" is not found in "90".
    return any(re.search(rf"(?<!\w){re.escape(phrase)}" + (r"(?!\d)" if phrase[-1].isdigit() else r"(s|d|ed|ing)?(?!\w)"),
                         answer, re.IGNORECASE) for phrase in question["expect"])


def words(text: str) -> List[str]:
    """Words for comparing, with numbers as digits: "five hundred" and "500" are the same thing heard."""
    found: List[str] = []
    total: Optional[int] = None
    text = re.sub(r"(?<=\d),(?=\d)", "", text.lower())
    text = re.sub(r"(?<=\d)g\b", " grams", text)  # "500g" is "500 grams"
    text = re.sub(r"\b(\d+00),? and (\d\d?)\b", lambda m: str(int(m[1]) + int(m[2])), text)  # "200 and 50"
    tokens = re.findall(r"[a-z0-9']+", text)
    for position, token in enumerate(tokens):
        value = UNITS.index(token) if token in UNITS else TENS.get(token)
        if value is not None:
            # "twenty six" and "hundred and fifty" are one number; "one two" is two
            if total is not None and not (total % 100 == 0 or (total % 10 == 0 and total % 100 >= 20 and value < 10)):
                found.append(str(total))
                total = None
            total = (total or 0) + value
        elif token in ("hundred", "thousand") and total is not None:
            total = total * 100 if token == "hundred" else total * 1000
        elif token == "and" and total is not None and total >= 100 and tokens[position + 1:] \
                and (tokens[position + 1] in UNITS or tokens[position + 1] in TENS):
            continue
        else:
            if total is not None:
                found.append(str(total))
                total = None
            found.append(token)
    return found + ([str(total)] if total is not None else [])


def word_errors(said: List[str], heard: List[str]) -> int:
    """The fewest words to change, add or remove to turn what was said into what was heard."""
    row = list(range(len(heard) + 1))
    for i, word in enumerate(said, 1):
        previous, row[0] = row[0], i
        for j, other in enumerate(heard, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (word != other))
    return row[-1]
