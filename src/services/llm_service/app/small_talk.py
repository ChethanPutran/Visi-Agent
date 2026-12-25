"""Replies to greetings and the like without searching the videos or calling a model.

Only a whole message that is nothing but small talk matches, so that no question about a video goes without excerpts.
"""
import re
from typing import Optional

ABOUT = ("I answer questions about your videos: what was said, when, and in which video. "
         "Select a video, or ask across all of them.")
REPLIES = (
    (r"(hi|hello|hey|hiya|good (morning|afternoon|evening))( there)?", f"Hello. {ABOUT}"),
    (r"(thanks|thank you)( (so|very) much)?", "You're welcome."),
    (r"(bye|goodbye|see you)", "Goodbye."),
    (r"(what (can|do) you do|what you can do|how can you help|who are you|what are you)( for me)?|help", ABOUT),
)


# Questions that can only be about something in particular. The routing model was seen answering one
# of these itself, with made-up opening hours, although told not to
FACT = re.compile(r"(and |so |but )?(when|where|who (?!are you)|whose|how (much|many|long|far|old)|"
                  r"what (time|date|day|price)|which)\b")


def asks_for_fact(message: str) -> bool:
    """Whether the message must be searched for, without asking a model whether it needs the videos."""
    return bool(FACT.match(" ".join(re.sub(r"[^\w\s]", " ", message.lower()).split())))


def reply_to(message: str) -> Optional[str]:
    """The reply if the message is only small talk, else None."""
    said = " ".join(re.sub(r"[^\w\s]", " ", message.lower()).split())
    return next((reply for pattern, reply in REPLIES if re.fullmatch(pattern, said)), None)
