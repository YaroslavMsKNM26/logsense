"""Повнотекстовий пошук у журналі: інвертований індекс + ранжування Okapi BM25.

score(D, Q) = Σ_q IDF(q) · f(q,D)·(k1+1) / (f(q,D) + k1·(1 − b + b·|D|/avgdl)),
IDF(q) = ln((N − n(q) + 0.5)/(n(q) + 0.5) + 1).
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

_TOKEN = re.compile(r"[\w.:/-]+", re.UNICODE)


def analyze(text: str) -> list[str]:
    toks = [t.lower().strip(".:/-") for t in _TOKEN.findall(text)]
    return [t for t in toks if t]


class BM25Index:
    def __init__(self, k1: float = 1.2, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.postings: dict[str, dict[int, int]] = defaultdict(dict)
        self.doc_len: dict[int, int] = {}
        self.total_len = 0

    def add(self, doc_id: int, text: str) -> None:
        toks = analyze(text)
        for t, f in Counter(toks).items():
            self.postings[t][doc_id] = f
        self.doc_len[doc_id] = len(toks)
        self.total_len += len(toks)

    def build(self, docs: list[tuple[int, str]]) -> "BM25Index":
        for d, txt in docs:
            self.add(d, txt)
        return self

    def idf(self, term: str) -> float:
        n = len(self.postings.get(term, {}))
        N = len(self.doc_len)
        return math.log((N - n + 0.5) / (n + 0.5) + 1.0)

    def search(self, query: str, k: int = 20) -> list[tuple[int, float]]:
        if not self.doc_len:
            return []
        avgdl = self.total_len / len(self.doc_len)
        scores: dict[int, float] = defaultdict(float)
        for term in set(analyze(query)):
            post = self.postings.get(term)
            if not post:
                continue
            idf = self.idf(term)
            for d, f in post.items():
                dl = self.doc_len[d]
                scores[d] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / avgdl))
        return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:k]
