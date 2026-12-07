"""Identifier tokenisation shared by clustering, naming and search."""

from __future__ import annotations

import re

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_SPLIT = re.compile(r"[^A-Za-z0-9]+")

STOPWORDS = frozenset(
    """
    a an and are as at be by for from has have in into is it its of on or the to with without this that
    get set run list create update delete handle process data value values item items info result results
    self cls init new old main util utils helper helpers common base core impl internal misc tool tools
    service services model models schema schemas test tests mock fixture conftest src lib app module
    def class func function method async sync return returns none true false args kwargs param params
    str int dict bool float type types obj object name names id ids key keys default config error errors
    exception exceptions response request format build make check validate parse load save read write
    call client manager handler wrapper factory instance shared private public all any one two
    valid invalid constant const text message msg
    """.split()
)


def _stem(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith("ses"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "is", "us")):
        return token[:-1]
    return token


def tokens(text: str, keep_stopwords: bool = False) -> list[str]:
    out: list[str] = []
    for chunk in _SPLIT.split(text or ""):
        if not chunk:
            continue
        for part in _CAMEL.split(chunk):
            t = part.lower()
            if len(t) < 3 or t.isdigit():
                continue
            t = _stem(t)
            if not keep_stopwords and t in STOPWORDS:
                continue
            out.append(t)
    return out
