"""The obligation map: does the company's own text meet what the law requires?

Each obligation is written down in code: the provision it comes from, the words a clause meeting
it must contain, and, where the law sets a deadline, the longest period allowed. For each one,
code finds the best matching clause in the workspace, reads the period the clause states and
compares it with the law:

- met:       a clause covers it, and any period it states is within the limit
- conflict:  a clause covers it but states a longer period (5 working days against 72 hours), or a
             shorter one where the law sets a minimum (AI system logs: at least six months)
- missing:   no clause in any collection covers it
- recheck:   the provision changed on EUR-Lex after the clause was last checked

No model is involved. A period that can't be read as a number ("without undue delay") counts as
within the limit only where the law itself uses those words.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

ONES = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                    "seventeen eighteen nineteen".split(), 1)}
TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
UNIT_HOURS = {"h": 1, "hr": 1, "hour": 1, "day": 24, "week": 168, "month": 24 * 31, "year": 24 * 366}
# "72 hours", "seventy-two (72) hours", "five business days", "a 14-day period", "within a week"
PERIOD = re.compile(r"(?:\b([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+(?:\.[0-9]+)?|(?:" + "|".join(TENS) + r")(?:[ -](?:" + "|".join(list(ONES)[:9]) + r"))?|"
                    + "|".join(ONES) + r")(?:\s*\([a-z0-9 .-]+\))?|(?<=\bwithin )(an?))[\s-]*(?:(working|business)[\s-]+|(?:calendar|consecutive|full|clear|"
                    r"further|additional|more)\s+)?(hours?|hrs?|h|days?|weeks?|months?|years?)\b", re.I)
KEPT = re.compile(r"\b(?:keep|kept|retain|stor|archiv|preserv)\w*\b.*\bfor\b[^.;]*$|\bevery\s*$", re.I | re.S)
OFTEN = re.compile(r"\b(?:every|within)\s*$", re.I)
EXTENDS = re.compile(r"\b(?:extend\w*|extension|prolong\w*|further)\b[^.;]*$", re.I)


def _number(n: str) -> float:
    n = n.lower()
    if n[0].isdigit():
        n = float(n.replace(",", ""))
        return int(n) if n == int(n) else n
    parts = re.split(r"[ -]", n)
    return sum(TENS.get(w) or ONES.get(w) or 1 for w in parts)


def spans(text: str) -> list:
    """Every period stated in a clause: (start, end, phrase, worst-case hours). Working days count as
    calendar time stretched over weekends, so 5 working days can be 7 days."""
    out = []
    for m in PERIOD.finditer(text):
        unit = m.group(4).lower()
        hours = _number(m.group(1) or m.group(2)) * UNIT_HOURS[unit if unit in UNIT_HOURS else unit.rstrip("s")]
        out.append((m.start(), m.end(), m.group(0), hours * 7 / 5 if m.group(3) and unit.startswith("day") else hours))
    return out


def periods(text: str) -> list:
    return [(phrase, hours) for _, _, phrase, hours in spans(text)]


def limits(o, text: str) -> list:
    """The periods in a clause that the obligation's limit applies to, each with whether it is within it and
    the period that would be. How long a record is kept isn't the deadline to notify, how often logs are
    reviewed isn't how long they are kept, and an extension has its own limit where the law gives one."""
    out, last = [], 0
    for start, end, phrase, hours in spans(text):
        lead, last = text[max(last, start - 300):start], end
        if (o.max_hours is not None and KEPT.search(lead)) or (o.min_hours is not None and OFTEN.search(lead)):
            continue
        extra = o.extra_hours is not None and EXTENDS.search(lead) is not None
        top = o.extra_hours if extra else o.max_hours
        out.append({"start": start, "end": end, "phrase": phrase, "hours": hours, "extra": extra, "fix": o.extra_fix if extra else o.fix,
                    "ok": (top is None or hours <= top) and (o.min_hours is None or hours >= o.min_hours)})
    return out


@dataclass(frozen=True)
class Obligation:
    id: str
    title: str
    provision: str            # chunk id in the law index
    all_of: tuple             # every one of these words must be in the clause
    any_of: tuple = ()        # and at least one of these
    max_hours: float | None = None
    limit_text: str = ""
    collections: tuple = ("policies", "contracts", "hr")
    min_hours: float | None = None    # the law sets a shortest period instead
    fix: str = ""                     # the period a redline puts in place of one outside the limit
    home: tuple = ()                  # (document id, section heading): where a missing clause belongs
    wording: str = ""                 # the clause a redline proposes when there is none
    extra_hours: float | None = None  # how far the law lets the period be extended
    extra_fix: str = ""


OBLIGATIONS = (
    Obligation("breach-authority", "Notify the supervisory authority of a breach", "GDPR-article-33-1",
               ("breach", "supervisory authority"), ("notif",), 72, "72 hours", fix="72 hours",
               home=("retention", "Personal data breaches"),
               wording="The Data Protection Officer notifies the supervisory authority of a personal data breach within 72 hours of becoming "
                       "aware of the breach, as required by Article 33(1) of the GDPR."),
    Obligation("breach-processor", "Processors tell the controller about a breach", "GDPR-article-33-2",
               ("processor", "breach", "controller"), ("notify",), 72, "without undue delay (72 hours at most for the controller to meet Article 33(1))",
               fix="48 hours", home=("dpa-brightline", "Personal data breaches"),
               wording="The Processor shall notify the Controller of a personal data breach within 48 hours of becoming aware of it, as required by "
                       "Article 33(2) of the GDPR."),
    Obligation("erasure-deadline", "Answer erasure requests within one month", "GDPR-article-12-3",
               ("request",), ("erase", "erasure"), 24 * 31, "one month", fix="one month", extra_hours=24 * 62, extra_fix="two months",
               home=("retention", "Requests from individuals"),
               wording="Requests to erase personal data under Article 17 of the GDPR are answered within one month of receipt."),
    Obligation("sub-processors", "Sub-processors need the controller's written authorisation", "GDPR-article-28-2",
               ("processor", "authorisation"), (), home=("dpa-brightline", "Sub-processors"),
               wording="The Processor shall not engage another processor without prior specific or general written authorisation of the Controller, "
                       "as required by Article 28(2) of the GDPR."),
    Obligation("candidate-retention", "Delete applicant data after a stated period", "GDPR-article-5-1",
               ("candidates",), ("deleted", "erased"), home=("retention", "Retention periods"),
               wording="CVs and application data of candidates who are not hired are deleted 6 months after the role is filled."),
    Obligation("ai-literacy", "Train staff who use AI systems (AI literacy)", "AIAct-article-4",
               ("ai",), ("literacy",), home=("ai-use", "Training"),
               wording="Everyone who uses an AI tool at work completes AI literacy training before access is granted, as required by Article 4 "
                       "of the AI Act."),
    Obligation("human-oversight", "Assign human oversight to competent staff", "AIAct-article-26-2",
               ("human oversight",), ("competence", "training"), home=("ai-use", "Human oversight"),
               wording="Each high-risk AI system has a named owner who assigns human oversight to staff with the necessary competence, training "
                       "and authority, as required by Article 26(2) of the AI Act."),
    Obligation("emotion-recognition", "No emotion recognition at work", "AIAct-article-5-1-f",
               ("emotions",), ("workplace",), home=("ai-use", "Prohibited uses"),
               wording="No team may use an AI system to infer the emotions of employees in the workplace, as prohibited by Article 5(1)(f) of "
                       "the AI Act."),
    Obligation("inform-candidates", "Tell people an AI system helps decide about them", "AIAct-article-26-11",
               ("ai",), ("advert", "informed", "told"), home=("screening", "Telling candidates"),
               wording="Candidates are informed that an AI tool assists in decisions about them, as required by Article 26(11) of the AI Act."),
    Obligation("ai-logs", "Keep AI system logs for at least six months", "AIAct-article-26-6",
               ("ai", "logs"), ("kept", "keep", "retained"), None, "at least six months", min_hours=24 * 30 * 6, fix="six months",
               home=("retention", "Retention periods"),
               wording="Logs generated by a high-risk AI system are kept for six months, as required by Article 26(6) of the AI Act."),
    Obligation("worker-notice", "Tell workers before a high-risk AI system is used at work", "AIAct-article-26-7",
               ("ai", "workers"), ("representatives",), home=("ai-use", "Human oversight"),
               wording="Before a high-risk AI system is used at work, HR informs workers' representatives and the affected workers, as required "
                       "by Article 26(7) of the AI Act."),
    Obligation("dpia", "Assess the impact before high-risk processing (DPIA)", "GDPR-article-35-1",
               ("impact assessment",), ("data protection", "dpia"), home=("ai-use", "Approved tools"),
               wording="A data protection impact assessment is carried out before a tool that is likely to result in a high risk to individuals "
                       "is approved, as required by Article 35(1) of the GDPR."),
)
BY_ID = {o.id: o for o in OBLIGATIONS}
# A period that starts later than the law's: the 72 hours run from awareness, not from confirmation.
LATE_START = re.compile(r"\b(?:of|after|from) (?:the|a) (?:personal data )?breach (?:being|is|has been) confirmed\b", re.I)


def _has(word: str, text: str) -> bool:
    """Whole words for short ones ("ai" is not in "retain"), word beginnings for the rest ("notif")."""
    return re.search(r"\b" + re.escape(word) + (r"\b" if len(word) <= 4 else ""), text) is not None


def _matches(o: Obligation, text: str) -> bool:
    t = text.lower()
    return all(_has(w, t) for w in o.all_of) and (not o.any_of or any(_has(w, t) for w in o.any_of))


def evaluate(workspace, changed_since=None) -> list:
    """One row per obligation. changed_since: {provision id: when it changed on EUR-Lex}. A row is
    rechecked when the wording of a clause it rests on is older than the change."""
    changed_since = changed_since or {}
    rows = []
    for o in OBLIGATIONS:
        found = [c for c in workspace.chunks if workspace.doc_of[c.id].collection in o.collections and _matches(o, c.text)]
        row = {"id": o.id, "title": o.title, "provision": o.provision, "limit": o.limit_text, "clauses": []}
        status = "missing"
        for c in found:
            stated = limits(o, c.text)
            hours = [x["hours"] for x in stated if not x["extra"] or not x["ok"]]
            worst = None if not hours else min(hours) if o.min_hours else max(hours)
            ok = all(x["ok"] for x in stated)
            row["clauses"].append({"id": c.id, "label": c.label, "text": c.text, "stated": [x["phrase"] for x in stated],
                                   "hours": worst, "ok": ok, "late_start": o.max_hours is not None and bool(LATE_START.search(c.text)), "owner": workspace.doc_of[c.id].owner})
        if row["clauses"]:
            status = "met" if all(c["ok"] for c in row["clauses"]) else "conflict"
            bad = [c for c in row["clauses"] if not c["ok"]]
            if bad:
                row["why"] = f"{bad[0]['label']} {'states' if o.min_hours else 'allows'} {', '.join(bad[0]['stated'])}; the law {'asks for' if o.min_hours else 'allows'} {o.limit_text}"
        when = changed_since.get(o.provision)
        if when is not None and status != "missing" and any(workspace.clause_at.get(x["id"], 0.0) < when for x in row["clauses"]):
            from .corpus import by_id
            label = by_id()[o.provision].label if o.provision in by_id() else o.provision
            status, row["why"] = "recheck", f"{label} changed on EUR-Lex after the clause was written"
        if status == "missing":
            row["why"] = "no clause in the policies, contracts or procedures covers this"
        row["status"] = status
        rows.append(row)
    return rows


def summary(rows) -> dict:
    out = {"met": 0, "conflict": 0, "missing": 0, "recheck": 0}
    for r in rows:
        out[r["status"]] += 1
    return out
