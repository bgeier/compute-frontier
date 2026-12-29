"""Small wording helpers for the change log, the post draft and the Monday email. Standard library only."""
from __future__ import annotations

import datetime as dt
import re

# Words that end in a full stop without ending a sentence.
_ABBREV = {"inc", "corp", "co", "ltd", "no", "st", "mt", "ft", "dr", "mr", "ms", "mrs", "jr", "sr", "vs", "approx", "est",
           "e.g", "i.e", "cf", "fig", "dept", "gov", "sen", "rep", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep",
           "sept", "oct", "nov", "dec"}
_END = re.compile(r"[.!?][\"'”’)\]]*(?=\s+[\"'“‘(\[]*[A-Z0-9])")
MIN_SENTENCE = 40       # a shorter first sentence says too little on its own
CUT = ("…", "[…]")      # how a shortened text ends: inside a sentence, or after a whole one


def uncut(text: str) -> str:
    """A shortened text without the mark that says so."""
    return re.sub(r"\s*(\[…\]|…)$", "", text)


def clip(text: str, n: int = 420) -> str:
    """`text`, or as many whole sentences as fit in n characters and then "[…]", so a quote never
    looks complete when it isn't. Only a text whose first sentence is longer than that is cut inside
    it, at a word, with "…". Text that an earlier cut left inside a sentence is taken back to its
    last whole one too."""
    s = " ".join(str(text).split())
    if len(s) <= n and (s.endswith("[…]") or not s.endswith("…")):
        return s
    s, end = uncut(s), 0
    for m in _END.finditer(s):
        if m.end() > n - 4:
            break
        word = re.split(r"[\s(\"“]", s[:m.start()])[-1].lower()
        if s[m.start()] == "." and (word in _ABBREV or re.fullmatch(r"[a-z](\.[a-z])*", word)):
            continue            # "Inc." or an initial, as in "U.S."
        end = m.end()
    if end >= MIN_SENTENCE:
        return s[:end] + " […]"
    if len(s) < n:
        return s + "…"
    return s[:n - 1].rsplit(" ", 1)[0].rstrip(" ,;:—–-") + "…"


def day(iso) -> str:
    """'2026-12-09' -> '9 December 2026'. Anything else comes back as it is."""
    try:
        d = dt.date.fromisoformat(str(iso))
    except ValueError:
        return str(iso)
    return f"{d.day} {d:%B %Y}"


_SMALL = {"of", "the", "and", "for", "at", "in", "to", "by", "on"}
_SHORT = {"inc", "co", "new", "sun", "ave", "bay", "big", "red", "old", "san", "los", "las", "gas", "air", "oak", "ltd", "les", "one", "two", "mid", "son", "no"}
_ACRONYMS = {"GCDC", "COPT", "OPPD", "NOVEC", "VMEA", "NASA", "USPS"}


def plain_name(name) -> str:
    """An all-capitals name from an EPA list in ordinary capitals. Short words, codes and anything in
    brackets may be initials, so they keep theirs."""
    s = " ".join(str(name).split())
    if s != s.upper() or (" " not in s and len(s) < 6):
        return s

    def word(m: re.Match) -> str:
        w, low = m[0], m[0].lower()
        if low in _SMALL:
            return low if m.start() else w.capitalize()
        if low in _SHORT:
            return w.capitalize()
        if len(w) <= 3 or w in _ACRONYMS or not re.search("[AEIOUY]", w):
            return w
        return w.capitalize()
    # Whole words of letters only: "IAD-130" and "SAT2" are codes.
    return re.sub(r"\([^)]*\)|(?<![\w'])[A-Z]+(?:'S)?(?![\w'])", lambda m: m[0] if m[0][0] == "(" else word(m), s)
