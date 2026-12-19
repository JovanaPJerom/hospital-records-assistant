"""HR policy questions: retrieve policy clauses, answer only from them, cite the section."""
import re

from sqlalchemy.orm import Session

from app.llm.client import LLMClient, LLMUnavailable
from app.llm.prompts import HR_SYSTEM
from app.rag.search import BM25, retrieve, tokens

NOT_FOUND = "I could not find this in the HR policies, so I can't answer it. Please check with HR."
MIN_OVERLAP = 0.6
SYN = {"notice": {"advance"}, "cap": {"maximum", "exceed", "limit"}, "limit": {"maximum", "exceed", "cap"},
       "maximum": {"exceed", "cannot", "limit"}, "minimum": {"least"}, "weekly": {"week"}, "daily": {"day"},
       "approve": {"approval", "approved"}, "paid": {"rate", "allowance", "pay"}, "pay": {"rate", "allowance"},
       "absent": {"absence", "unauthorised"}, "timing": {"shift"}, "allowance": {"paid"}}
GENERIC = {"policy", "policies", "hospital", "employee", "employees", "staff", "meridian", "care", "get", "gets",
           "give", "given", "allowed", "entitled", "period"}


def query_groups(message: str):
    """Informative query terms; each group is a term plus its synonyms (a group counts as matched if any is present)."""
    toks = list(dict.fromkeys(tokens(message)))
    forms = {t: {t} for t in toks}
    for t in toks:                       # fold word forms (holidays/holiday, looking/look) into one term
        for base in (t[:-1], t[:-3]):
            if base in forms and base != t and len(base) > 2:
                forms[base].add(t)
                forms[t] = forms[base]
    seen, groups = set(), []
    for t in toks:
        g = frozenset(forms[t])
        if g in seen or t in GENERIC or any(x in GENERIC for x in g):
            continue
        seen.add(g)
        groups.append(set(g) | set().union(*[SYN.get(x, set()) for x in g]))
    return groups


def _clauses(chunk_text: str):
    """Split a chunk into numbered clauses ('2.3 Up to 3 ...'). Continuation lines stay with their clause."""
    out, cur = [], None
    for line in chunk_text.splitlines()[1:]:
        m = re.match(r"^(\d+\.\d+)\s+(.*)", line.strip())
        if m:
            cur = [m.group(1), m.group(2)]
            out.append(cur)
        elif cur is not None:
            cur[1] += " " + line.strip()
        else:
            out.append(["", line.strip()])
    return [(n, t) for n, t in out if t]


def _cite(h):
    c = h.chunk
    return {"doc_id": c.doc_id, "label": f"{c.title} - {c.section or 'general'}", "page": c.page}


def hr_answer(session: Session, message: str, llm: LLMClient | None = None) -> dict:
    hits = retrieve(session, "hr", message, k=4)
    q = tokens(message)
    if not hits:
        return {"answer": NOT_FOUND, "status": "not_found", "citations": []}
    llm = llm or LLMClient()

    # clause-level evidence (also used to decide "not covered")
    cl = []
    for h in hits:
        for num, text in _clauses(h.chunk.text):
            cl.append((h, num, text))
    if not cl:
        return {"answer": NOT_FOUND, "status": "not_found", "citations": []}
    groups = query_groups(message)
    qtoks = [t for g in groups for t in g]
    bm = BM25([tokens(f"{h.chunk.section or ''} {t}") for h, _, t in cl]).scores(qtoks)
    wants_number = re.search(r"how (many|much|long|early|soon|often)|notice|limit|cap\b|maximum|minimum|rate|paid|allowance", message, re.I)
    wants_time = re.search(r"timing|what time|when does|schedule|hours of", message, re.I)
    for i, (_, _, text) in enumerate(cl):
        if wants_number and re.search(r"\d", text):
            bm[i] *= 1.4
        if wants_time and re.search(r"\d\d:\d\d", text):
            bm[i] *= 2.0
    cov = []
    for h, _, text in cl:                                   # how many of the question's key terms does this clause cover?
        tk = set(tokens(f"{h.chunk.section or ''} {text}"))
        cov.append(sum(1 for g in groups if g & tk) / len(groups) if groups else 0)
    bm = [b * (0.4 + c) for b, c in zip(bm, cov)]
    order = sorted(range(len(cl)), key=lambda i: -bm[i])
    best = order[0]
    best_tokens = set(tokens(f"{cl[best][0].chunk.section or ''} {cl[best][2]}"))
    overlap = (sum(1 for g in groups if g & best_tokens) / len(groups)) if groups else 0
    use_llm = llm.available()
    # with the LLM the model itself replies NOT_FOUND when the excerpts don't answer, so only reject hopeless matches
    if bm[best] <= 0 or overlap == 0 or (overlap < MIN_OVERLAP and not use_llm):
        return {"answer": NOT_FOUND, "status": "not_found", "citations": []}

    if use_llm:
        ctx = "\n\n".join(f"[{h.chunk.title} - {h.chunk.section}]\n{h.chunk.text}" for h in hits)
        try:
            out = llm.chat(HR_SYSTEM, f"POLICY EXCERPTS:\n{ctx}\n\nQUESTION: {message}").strip()
            if "NOT_FOUND" in out:
                return {"answer": NOT_FOUND, "status": "not_found", "citations": []}
            return {"answer": out, "status": "ok", "citations": [_cite(cl[i][0]) for i in order[:2]], "used_llm": True}
        except LLMUnavailable:
            pass
    is_row = not cl[best][1]                       # un-numbered lines are table rows (e.g. the holiday list)
    picked = [order[0]] + [i for i in order[1:(5 if is_row else 2)]
                           if bm[i] >= (0.9 if is_row else 0.75) * bm[best] and (is_row or cl[i][1])]
    lines = [f"{('(' + cl[i][0].chunk.title + ' ' + cl[i][1] + ') ') if cl[i][1] else ''}{cl[i][2]}" for i in picked]
    seen, cites = set(), []
    for i in picked:
        c = _cite(cl[i][0])
        if c["label"] not in seen:
            seen.add(c["label"])
            cites.append(c)
    return {"answer": "\n".join(lines), "status": "ok", "citations": cites, "used_llm": False}
