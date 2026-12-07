"""Tiny BM25 index over symbols, modules and contexts (pure Python, built on demand)."""

from __future__ import annotations

import math
from collections import Counter, defaultdict

from modumap.analysis.text import tokens
from modumap.graph.model import Graph

K1 = 1.2
B = 0.75


class SearchIndex:
    def __init__(self, graph: Graph, contexts: dict):
        self.docs: dict[str, Counter] = {}
        self.meta: dict[str, dict] = {}
        labels = {c["id"]: c["label"] for c in contexts.get("contexts", [])}
        for n in graph.nodes.values():
            if n.kind == "external":
                continue
            bag: Counter = Counter()
            for t in tokens(n.name, keep_stopwords=True):
                bag[t] += 3
            for t in tokens(n.qualname, keep_stopwords=True):
                bag[t] += 1
            for t in tokens(n.module.replace(".", " ")):
                bag[t] += 1
            for t in tokens(n.doc):
                bag[t] += 1
            for t in tokens(labels.get(n.context, "")):
                bag[t] += 1
            if n.entrypoint and n.entrypoint.get("arg"):
                for t in tokens(n.entrypoint["arg"]):
                    bag[t] += 2
            if bag:
                self.docs[n.id] = bag
                self.meta[n.id] = {"type": "node", "kind": n.kind, "test": n.is_test}
        for c in contexts.get("contexts", []):
            bag = Counter()
            for t in tokens(c["label"], keep_stopwords=True):
                bag[t] += 4
            for t in c.get("tokens", []):
                bag[t] += 2
            self.docs["context:" + c["id"]] = bag
            self.meta["context:" + c["id"]] = {"type": "context", "kind": "context", "test": False}
        self.n = len(self.docs) or 1
        self.avg = sum(sum(b.values()) for b in self.docs.values()) / self.n
        self.df: Counter = Counter()
        self.postings: dict[str, list[str]] = defaultdict(list)
        for doc_id, bag in self.docs.items():
            for t in bag:
                self.df[t] += 1
                self.postings[t].append(doc_id)

    def search(self, query: str, limit: int = 15, include_tests: bool = False) -> list[tuple[str, float]]:
        q = tokens(query, keep_stopwords=True)
        if not q:
            return []
        scores: Counter = Counter()
        for t in set(q):
            candidates = self.postings.get(t, [])
            if not candidates:
                # prefix match for partial words
                candidates = [d for tok, ds in self.postings.items() if tok.startswith(t) for d in ds]
            df = len(set(candidates)) or 1
            idf = math.log(1 + (self.n - df + 0.5) / (df + 0.5))
            for doc_id in set(candidates):
                bag = self.docs[doc_id]
                tf = bag.get(t) or max((v for k, v in bag.items() if k.startswith(t)), default=0)
                dl = sum(bag.values())
                scores[doc_id] += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * dl / self.avg))
        out = []
        for doc_id, score in scores.most_common():
            meta = self.meta[doc_id]
            if meta["test"] and not include_tests:
                continue
            if meta["kind"] == "method":
                score *= 0.9
            out.append((doc_id, round(score, 3)))
            if len(out) >= limit:
                break
        return out
