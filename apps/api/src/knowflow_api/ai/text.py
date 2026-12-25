"""Small, deterministic text utilities: content words, sentences and overlap.

Used by the mock provider, the evidence gate, deduplication and the evaluation metrics.
"""

from __future__ import annotations

import re

# fmt: off
_STOPWORDS = frozenset(
    {
        "a", "about", "after", "all", "also", "am", "an", "and", "any", "are", "as", "at", "be", "because",
        "been", "before", "being", "between", "both", "but", "by", "can", "could", "did", "do", "does",
        "doing", "done", "down", "during", "each", "else", "for", "from", "get", "had", "has", "have",
        "having", "he", "her", "here", "hers", "him", "his", "how", "i", "if", "in", "into", "is", "it",
        "its", "itself", "just", "may", "me", "might", "more", "most", "much", "must", "my", "no", "nor",
        "not", "now", "of", "off", "on", "once", "one", "only", "or", "other", "our", "out", "over", "own",
        "per", "please", "same", "shall", "she", "should", "so", "some", "such", "than", "that", "the",
        "their", "them", "then", "there", "these", "they", "this", "those", "through", "to", "too", "under",
        "until", "up", "us", "use", "used", "using", "very", "was", "we", "were", "what", "when", "where",
        "which", "while", "who", "whom", "whose", "why", "will", "with", "within", "would", "yes", "you",
        "your", "tell", "explain", "describe", "give", "many", "long",
    }
)
# fmt: on
_WORD = re.compile(r"[a-z0-9]+(?:[.'][a-z0-9]+)*")
_SUFFIXES = (
    "ations",
    "ation",
    "ingly",
    "edly",
    "ments",
    "ment",
    "ings",
    "ing",
    "ies",
    "ied",
    "ers",
    "er",
    "ed",
    "es",
    "s",
    "ly",
)


def stem(word: str) -> str:
    """A crude suffix stripper: enough to match 'reimbursed' with 'reimbursement'."""
    if any(c.isdigit() for c in word):
        return word
    word = word.removesuffix("'s")
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[: -len(suffix)]
            if suffix in ("ies", "ied"):
                word += "y"
            break
    if len(word) > 4 and word.endswith("e"):
        word = word[:-1]
    return word


def content_words(text: str) -> list[str]:
    return [stem(w) for w in _WORD.findall(text.lower()) if w not in _STOPWORDS]


def coverage(needed: str, available: str) -> float:
    """Share of the content words of ``needed`` that also occur in ``available`` (0 to 1)."""
    wanted = set(content_words(needed))
    return len(wanted & set(content_words(available))) / len(wanted) if wanted else 0.0


def jaccard(a: str, b: str) -> float:
    left, right = set(content_words(a)), set(content_words(b))
    union = left | right
    return len(left & right) / len(union) if union else 0.0


_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])|\n+")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text) if s.strip()]


_SMALL_TALK = re.compile(
    r"(hi+|hey+|hello+|hii+|yo|namaste|greetings|good (morning|afternoon|evening|day)"
    r"|how are you( doing| today)?"
    r"|thanks?( you)?( so much| very much| a lot)?|thx|ok(ay)?|great|bye|goodbye|help( me)?"
    r"|who are you|what are you|what (can|do) you do|how (do|can) i use (this|you)|how does this work"
    r"|there|everyone|assistant|knowflow)",
    re.IGNORECASE,
)


def is_small_talk(text: str) -> bool:
    """A greeting, thanks or a question about the assistant itself, and nothing else."""
    rest = re.sub(r"[^\w\s]", " ", text).strip()
    while match := _SMALL_TALK.match(rest):
        if rest[match.end() : match.end() + 1].strip():
            return False  # only the beginning of a longer word
        rest = rest[match.end() :].strip()
        if not rest:
            return True
    return False


_OVERVIEW = re.compile(
    r"\babout\b|\bsummar(y|ies|i[sz]e|i[sz]ation)\b|\boverview\b|\bmain (points?|topics?|ideas?)\b"
    r"|\bwhat('s| is| does)\b.*\b(in|inside|contain|cover)\b",
    re.IGNORECASE,
)
# fmt: off
_OVERVIEW_WORDS = frozenset(
    stem(word)
    for word in (
        "document", "documents", "doc", "docs", "file", "files", "pdf", "upload", "uploaded", "uploads",
        "content", "contents", "contain", "contains", "cover", "covers", "inside", "summary", "summaries",
        "summarize", "summarise", "summarized", "summarised", "overview", "main", "point", "points", "topic",
        "topics", "idea", "ideas", "what's", "short", "brief", "quick", "say", "says",
    )
)
# fmt: on


def overview_subject(question: str) -> list[str] | None:
    """For questions about whole documents ("What is that document about?", "Summarize the travel
    policy"): the words that may name a document, possibly none. None for every other question."""
    if not _OVERVIEW.search(question):
        return None
    words = content_words(question)
    subject = [w for w in words if w not in _OVERVIEW_WORDS]
    asks_what_it_is_about = question.rstrip(" ?!.").lower().endswith(" about")
    # "Tell me about vacation" asks for facts, not for a document.
    return subject if asks_what_it_is_about or len(subject) < len(words) else None


_FOLLOW_UP = re.compile(
    r"\b(it|its|they|them|their|those|these|this)\b|^(and|what about|how about|why|also|then)\b",
    re.IGNORECASE,
)


def is_follow_up(question: str) -> bool:
    """Whether a question seems to refer back to the previous one ("And how long does it take?")."""
    return bool(_FOLLOW_UP.search(question.strip()))
