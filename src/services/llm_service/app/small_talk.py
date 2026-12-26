"""Replies to greetings and the like without searching the videos or calling a model.

Only a whole message that is nothing but small talk matches, so that no question about a video goes without excerpts.
"""
import re
from typing import Dict, List, Optional

ABOUT = ("I answer questions about your videos: what was said, when, and in which video. "
         "Select a video, or ask across all of them.")
REPLIES = (
    (r"(hi|hello|hey|hiya|good (morning|afternoon|evening))( there)?", f"Hello. {ABOUT}"),
    (r"(thanks|thank you)( (so|very) much)?", "You're welcome."),
    (r"(bye|goodbye|see you)", "Goodbye."),
    (r"(what (can|do) you do|what you can do|how can you help|who are you|what are you)( for me)?|help", ABOUT),
)


# Answered from the chat itself: the model was seen quoting the question it was just sent (ISS-0069). "My" keeps
# out questions about what is asked in a video
ASKED_BEFORE = re.compile(r"(what did i (just )?ask( you)?( just now| just| before| earlier)?|"
                          r"what was my ((last|previous) )?question)")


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


def asked_before(message: str, chat_history: List[Dict[str, str]]) -> Optional[str]:
    """The reply if the message asks what was asked last, else None. The history ends with the message."""
    said = " ".join(re.sub(r"[^\w\s]", " ", message.lower()).split())
    if not ASKED_BEFORE.fullmatch(said):
        return None
    earlier = [m["content"] for m in chat_history[:-1] if m["role"] == "user"]
    return f"You asked: “{earlier[-1]}”" if earlier else "You have not asked anything else in this chat yet."
