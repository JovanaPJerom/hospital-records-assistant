"""Turn text into search chunks that keep enough context to be understood on their own."""
import re

MAX_CHARS = 700


def chunk_patient_doc(text: str, header: str) -> list[str]:
    """Clinical documents are short: usually one chunk. Every chunk starts with a header (type, date, patient)."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    chunks, cur = [], []
    for l in lines:
        if cur and sum(len(x) + 1 for x in cur) + len(l) > MAX_CHARS:
            chunks.append(cur)
            cur = cur[-2:]                      # small overlap
        cur.append(l)
    if cur:
        chunks.append(cur)
    return [header + "\n" + "\n".join(c) for c in chunks]


def chunk_policy(pages: list[str], title: str) -> list[dict]:
    """Policies are split by numbered section heading, then by clause, keeping the section name in each chunk."""
    out, section = [], ""
    for page_no, text in enumerate(pages, 1):
        buf = []

        def flush():
            if buf:
                body = "\n".join(buf)
                out.append({"title": title, "section": section, "page": page_no,
                            "text": f"{title} - {section}\n{body}" if section else f"{title}\n{body}"})
                buf.clear()

        for line in (l.strip() for l in text.splitlines() if l.strip()):
            if re.match(r"^\d+\.\s+[A-Z]", line) and not re.match(r"^\d+\.\d", line):
                flush()
                section = line
                continue
            if line.startswith("Meridian Care Hospital |"):
                continue
            if buf and sum(len(x) + 1 for x in buf) + len(line) > MAX_CHARS and re.match(r"^\d+\.\d+", line):
                flush()
            buf.append(line)
        flush()
    return out
