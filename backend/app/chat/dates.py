"""Parse dates and the 'today is ...' statement out of free text (day-first)."""
import datetime as dt
import re

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
PATTERNS = [
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), lambda m: (int(m[1]), int(m[2]), int(m[3]))),
    (re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b"), lambda m: (int(m[3]), int(m[2]), int(m[1]))),
    (re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?[\s\-/.]+{MON}(?:[\s,\-/.]*(\d{{4}}))?", re.I),
     lambda m: (int(m[3]) if m[3] else None, MONTHS[m[2].lower()[:3]], int(m[1]))),
    (re.compile(rf"\b{MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s*(\d{{4}}))?", re.I),
     lambda m: (int(m[3]) if m[3] else None, MONTHS[m[1].lower()[:3]], int(m[2]))),
]


def find_dates(text: str, today: dt.date | None = None) -> list[dt.date]:
    """All dates in order of appearance. A missing year is taken from a neighbouring date or from `today`."""
    hits = []
    for pat, fn in PATTERNS:
        for m in pat.finditer(text):
            if any(m.start() < e and s < m.end() for s, e, _ in hits):
                continue
            hits.append((m.start(), m.end(), fn(m)))
    hits.sort()
    today = today or dt.date.today()
    years = [y for _, _, (y, _, _) in hits if y]
    out = []
    for _, _, (y, mo, d) in hits:
        y = y or (years[0] if years else today.year)
        try:
            out.append(dt.date(y, mo, d))
        except ValueError:
            continue
    return out


def split_today(text: str):
    """Remove a 'Today is 07 Dec 2026' statement. Returns (remaining_text, today_or_None)."""
    m = re.search(r"\b(?:today(?:'s date)? is|as of|current date is)\s*:?\s*", text, re.I)
    if not m:
        return text, None
    rest = text[m.end():]
    ds = find_dates(rest[:40])
    if not ds:
        return text, None
    for pat, _ in PATTERNS:
        mm = pat.match(rest)
        if mm:
            return text[:m.start()] + " " + rest[mm.end():], ds[0]
    return text, None
