"""Name normalisation and similarity for patient matching."""
import re

from rapidfuzz import fuzz

_TITLE = re.compile(r"^(mr|mrs|ms|miss|master|smt|shri|dr)\.?\s+", re.I)


def clean_name(raw: str | None) -> str | None:
    """'Mr. Ramesh Kumar' / 'KUMAR, Ramesh' / 'R. Kumar' -> display form without title."""
    if not raw:
        return None
    s = re.sub(r"\s+", " ", raw)
    s = re.sub(r"^[^A-Za-z]+", "", s).strip(" .,:;|")
    s = _TITLE.sub("", s)
    if "," in s:
        last, first = [x.strip() for x in s.split(",", 1)]
        s = f"{first} {last}"
    if s.isupper():
        s = s.title()
    return s or None


def _tokens(name: str):
    return [t for t in re.split(r"[\s.]+", name.lower()) if t]


def name_score(a: str | None, b: str | None) -> float:
    """0-100. Handles case, titles, 'Last, First' and initials ('R. Kumar' vs 'Ramesh Kumar')."""
    a, b = clean_name(a), clean_name(b)
    if not a or not b:
        return 0.0
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    # initial form on either side: compare first initial + surname
    for x, y in ((ta, tb), (tb, ta)):
        if len(x[0]) == 1 and len(x) >= 2:
            if y[0][0] == x[0]:
                return 0.95 * fuzz.ratio(x[-1], y[-1])
            return 0.0
    return float(fuzz.token_sort_ratio(" ".join(ta), " ".join(tb)))
