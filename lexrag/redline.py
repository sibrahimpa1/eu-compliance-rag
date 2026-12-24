"""Redlines: the change to a company clause that would close a gap on the obligation map.

- A clause that breaks a limit gets the period replaced (5 working days -> 72 hours). If it also starts
  its clock later than the law does ("of the breach being confirmed"), that is changed too.
- After a provision changes, the words that changed in the law are carried over to the clause where the
  clause repeats them. Where it doesn't, the new words are listed and the owner writes the change.
- A missing obligation gets a clause to insert, in the document and section where it belongs.

Every redline is tried on a copy of the documents first: the whole map runs again, so its effect on
every obligation is known before anyone accepts it. No model writes or judges any of this; the same
rules run in the browser demo (web/rules.js) and a parity test keeps the two together."""
from __future__ import annotations

import copy
import re

from .obligations import BY_ID, LATE_START, evaluate, limits
from .workspace import CLAUSE, HEAD, parse

RANK = {"met": 0, "recheck": 1, "missing": 2, "conflict": 3}
SMALL = set("a an and as at by for in including of on or that the their them they this to well with".split())


def words(text: str) -> list:
    return text.split()


def diff(a: str, b: str) -> list:
    """Word diff as [op, text] with op in same, del, ins."""
    return _lcs(words(a), words(b), " ")


def marks(a: str, b: str) -> list:
    """The diff as an editor marks it: punctuation is its own token, one deletion then one insertion per
    change, and changes with only a space between them are one. The pieces join back to the texts exactly."""
    split = lambda t: re.findall(r"[ \n\t]+|[.,;:()]|[^ \n\t.,;:()]+", t)  # noqa: E731
    out, gone, new = [], "", ""

    def flush(a, b):
        """A space both sides share at either end hasn't changed."""
        lead = tail = ""
        if a[:1].isspace() and a[:1] == b[:1]:
            lead, a, b = a[0], a[1:], b[1:]
        if a[-1:].isspace() and a[-1:] == b[-1:]:
            tail, a, b = a[-1], a[:-1], b[:-1]
        for op, t in (("same", lead), ("del", a), ("ins", b), ("same", tail)):
            if t and out and out[-1][0] == op:
                out[-1][1] += t
            elif t:
                out.append([op, t])
    parts = _lcs(split(a), split(b), "") if a else ([["ins", b]] if b else [])
    for i, (op, t) in enumerate(parts):
        if op == "del":
            gone += t
        elif op == "ins":
            new += t
        elif (gone or new) and not t.strip() and i + 1 < len(parts):
            gone, new = gone + t, new + t
        else:
            flush(gone, new)
            gone = new = ""
            if out and out[-1][0] == "same":
                out[-1][1] += t
            else:
                out.append(["same", t])
    flush(gone, new)
    return out


def _lcs(x: list, y: list, glue: str) -> list:
    """Longest common subsequence as runs; on a tie, delete first."""
    n, m = len(x), len(y)
    best = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best[i][j] = best[i + 1][j + 1] + 1 if x[i] == y[j] else max(best[i + 1][j], best[i][j + 1])
    out, i, j = [], 0, 0

    def add(op, w):
        if out and out[-1][0] == op:
            out[-1][1] += glue + w
        else:
            out.append([op, w])
    while i < n or j < m:
        if i < n and j < m and x[i] == y[j]:
            add("same", x[i])
            i, j = i + 1, j + 1
        elif i < n and (j == m or best[i + 1][j] >= best[i][j + 1]):
            add("del", x[i])
            i += 1
        else:
            add("ins", y[j])
            j += 1
    return out


def hunks(old: str, new: str) -> list:
    """(old words, new words) for each place the text changed. Changes two words or fewer apart are one."""
    out, a, b, gap = [], [], [], []
    for op, text in diff(old, new):
        ws = words(text)
        if op == "same":
            if (a or b) and len(ws) > 2:
                out.append((" ".join(a), " ".join(b)))
                a, b, gap = [], [], []
            elif a or b:
                gap = ws
        else:
            a, b, gap = a + gap, b + gap, []
            if op == "del":
                a = a + ws
            else:
                b = b + ws
    if a or b:
        out.append((" ".join(a), " ".join(b)))
    return out


def carry(old_law: str, new_law: str, clause: str) -> tuple:
    """(the clause with the law's own change made to it, new words of the law the clause still lacks)."""
    text = clause
    for a, b in hunks(old_law, new_law):
        a, b = a.rstrip(".,;:"), b.rstrip(".,;:")
        if len(words(a)) >= 2:
            i = text.lower().find(a.lower())
            if i >= 0:
                text = text[:i] + b + text[i + len(a):]
    have = set(re.findall(r"[a-z]+", text.lower()))
    fresh = [w for w in dict.fromkeys(re.findall(r"[a-z]+", new_law.lower()))
             if w not in set(re.findall(r"[a-z]+", old_law.lower())) and w not in SMALL and w not in have]
    return text, fresh


def propose(workspace, row: dict, law_change: tuple = ()) -> dict | None:
    """The redline for one row of the map, or None when the row is met or has no home document."""
    o = BY_ID[row["id"]]
    base = {"obligation": o.id, "provision": o.provision, "why": []}
    if row["status"] == "missing":
        doc = workspace.docs.get(o.home[0]) if o.home else None
        if not doc or not o.wording:
            return None
        number, para = place(doc, o.home[1])
        return dict(base, kind="insert", document=doc.id, clause=f"ws-{doc.id}-{number}-{para}", heading=o.home[1],
                    before="", after=f"{number}.{para} {o.wording}", why=["no clause covers this"])
    if row["status"] == "conflict":
        c = next(c for c in row["clauses"] if not c["ok"])
        text, wrong = c["text"], [x for x in limits(o, c["text"]) if not x["ok"]]
        for x in wrong:
            base["why"].append(f"{x['phrase']} is {'longer' if o.max_hours is not None else 'shorter'} than {x['fix']}")
        for x in reversed(wrong):       # from the end, so the places found stay right
            text = text[:x["start"]] + x["fix"] + text[x["end"]:]
        if LATE_START.search(text):
            text = LATE_START.sub("of becoming aware of the breach", text)
            base["why"].append("the period in the law starts when you become aware, not when the breach is confirmed")
    elif row["status"] == "recheck" and law_change:
        c = row["clauses"][0]
        text, fresh = carry(law_change[0], law_change[1], c["text"])
        base["why"].append("carries over the change in the law" if text != c["text"] else
                           "the law gained words this clause doesn't have: " + ", ".join(fresh) if fresh else "the law changed; the clause still says the same")
    else:
        return None
    return dict(base, kind="replace", document=workspace.doc_of[c["id"]].id, clause=c["id"], heading="", before=c["text"], after=text)


def place(doc, heading: str) -> tuple:
    """Section and paragraph number for a new clause: after the last one under that heading, or a new section."""
    here = [c for c in doc.chunks if c.title.lower() == heading.lower()]
    if here:
        return here[0].number, max(int(c.paragraph or 0) for c in here) + 1
    return str(max(int(c.number) for c in doc.chunks) + 1), 1


def clean(text: str, clause: str, before: str = "") -> str:
    """An owner's edit as one clause line. The number is the clause's own, whatever was typed; a paragraph
    that had none gets none."""
    body = re.sub(r"^\d+\.\d+\s+", "", re.sub(r"\s+", " ", text).strip())
    if not 10 <= len(body) <= 2000:
        raise ValueError("A clause has 10 to 2000 characters.")
    if before and not CLAUSE.match(before):
        return body
    n, p = clause.rsplit("-", 2)[1:]
    return f"{n}.{p} {body}"


def _lines_of(lines: list, text: str):
    """Where a clause stands: one line, or the run of lines a paragraph was joined from."""
    for i, first in enumerate(lines):
        got = first.strip()
        j = i + 1
        while got and j < len(lines) and len(got) < len(text) and text.startswith(got):
            got, j = (got + " " + lines[j].strip()).strip(), j + 1
        if got and got == text:
            return i, j
    return None


def apply(doc, edit: dict) -> str:
    """The document's Markdown with the edit made and its version raised by one."""
    head, body = re.match(r"^(---\n.*?\n---\n)(.*)$", doc.text, re.S).groups()
    head = re.sub(r"(?m)^version:.*$", f"version: {doc.version + 1}", head)
    lines = body.splitlines()
    number = edit["clause"].rsplit("-", 2)[1]
    if edit["kind"] == "replace":
        at = _lines_of(lines, edit["before"])
        if not at:
            raise ValueError("The clause changed since this redline was written.")
        lines[at[0]:at[1]] = [edit["after"]]
    else:
        section, last = None, None
        for i, x in enumerate(lines):
            m = HEAD.match(x.strip())
            section = m.group(1) if m else section
            if section == number and CLAUSE.match(x.strip()):
                last = i
        if last is None:
            lines += ["", f"## {number}. {edit['heading']}", edit["after"]]
        else:
            lines.insert(last + 1, edit["after"])
    return head + "\n".join(lines).rstrip("\n") + "\n"


def preview(workspace, edit: dict, changed_since: dict, now: float) -> dict:
    """What accepting the edit would do to every obligation, tried on a copy."""
    before = {r["id"]: r["status"] for r in evaluate(workspace, changed_since)}
    trial = copy.copy(workspace)
    doc = parse(apply(workspace.docs[edit["document"]], edit))
    doc.updated_at = now
    trial.upsert(doc)
    after = {r["id"]: r["status"] for r in evaluate(trial, changed_since)}
    moves = [{"id": k, "from": before[k], "to": after[k]} for k in after if after[k] != before[k]]
    return {"moves": moves, "worse": [m["id"] for m in moves if RANK[m["to"]] > RANK[m["from"]]],
            "closes": after[edit["obligation"]] == "met"}
