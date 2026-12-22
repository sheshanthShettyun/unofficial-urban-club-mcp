from __future__ import annotations

import re

STOPWORDS = frozenset({
    "my", "is", "the", "a", "an", "for", "to", "of", "and", "in", "on", "at",
    "with", "i", "it", "its", "are", "was",
})


def _singularize(word: str) -> str:
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    words = re.sub(r"[^a-z0-9]+", " ", text.lower()).split()
    return [_singularize(word) for word in words if word not in STOPWORDS]


def score(query_tokens: list[str], candidate: str) -> float:
    if not query_tokens:
        return 0.0
    candidate_tokens = tokenize(candidate)
    total = 0.0
    for token in query_tokens:
        if token in candidate_tokens:
            total += 1.0
        elif any(candidate_token.startswith(token) for candidate_token in candidate_tokens):
            total += 0.5
    return total / len(query_tokens)
