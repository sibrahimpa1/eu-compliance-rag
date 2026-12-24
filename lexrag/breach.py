"""The breach clock: what a personal data breach requires, by when, and what is still missing.

Deadlines and gates are computed from the facts (GDPR Articles 33 and 34):

- 72 hours run from the moment the company became aware, in elapsed hours across weekends. A processor's
  own deadline comes from its contract clause.
- The risk decides who is told: nobody (recorded with the reason), the authority, or the people too.
  Until the risk is assessed the clock runs as if the authority must be told.
- The first notification may go out with gaps (Article 33(4)); the case can't close until they are filled.
  After 72 hours it needs reasons for the delay.
- The company's own policy deadline is shown next to the legal one when it is later.

The draft notification is assembled from the recorded facts, in the order of Article 33(3); a gap is shown
as a gap. Times are seconds since 1970. Ported in web/rules.js, with a parity test."""
from __future__ import annotations

HOUR = 3600
LIMIT = 72 * HOUR
TEXT = ("title", "nature", "subjects", "records", "contact", "consequences", "measures", "risk_reason", "delay_reason")
NUMBER = ("subjects_n", "records_n")
TIME = ("aware_at", "processor_aware_at")
CHOICE = {"risk": ("", "none", "risk", "high"), "exempt": ("", "a", "b", "c")}
FACTS = TEXT + NUMBER + TIME + tuple(CHOICE) + ("processor",)
ITEMS = (("nature", "What happened", "a"), ("subjects", "Who is affected", "a"), ("subjects_n", "How many people", "a"),
         ("records", "Which data", "a"), ("records_n", "How many records", "a"), ("contact", "Contact point", "b"),
         ("consequences", "Likely consequences", "c"), ("measures", "Measures taken or planned", "d"))
ACTIONS = ("notify", "complete", "people", "close")


def check(facts: dict, now: float) -> dict:
    out = {}
    for k, v in facts.items():
        if k not in FACTS:
            raise ValueError(f"unknown field {k}")
        if v is None:
            out[k] = None
        elif k in CHOICE:
            if v not in CHOICE[k]:
                raise ValueError(f"{k}: not one of the choices")
            out[k] = v
        elif k in NUMBER:
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 10**9:
                raise ValueError(f"{k}: a whole number")
            out[k] = v
        elif k in TIME:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= now + 60:
                raise ValueError(f"{k}: a time that isn't in the future")
            out[k] = float(v)
        else:
            if not isinstance(v, str) or len(v) > 4000:
                raise ValueError(f"{k}: text up to 4000 characters")
            out[k] = v.strip()
    return out


def missing(f: dict) -> list:
    return [k for k, _, _ in ITEMS if f.get(k) in (None, "")]


def steps(f: dict, done: dict, now: float, policy_hours=None, contract_hours=None) -> list:
    """Every step with its deadline and state: done, late (done after the deadline), due, overdue, waiting, not needed."""
    aware, risk = f["aware_at"], f.get("risk") or ""
    out = []

    def add(sid, title, ref, due, at, need="yes"):
        if at is not None:       # what was done stays done, whatever the risk is changed to later
            state = "late" if due is not None and at > due else "done"
        elif need == "no":
            state = "not needed"
        elif need == "wait":
            state = "waiting"
        else:
            state = "overdue" if due is not None and now > due else "due"
        out.append({"id": sid, "title": title, "ref": ref, "due": due, "at": at, "state": state})
    if f.get("processor") and f.get("processor_aware_at"):
        due = f["processor_aware_at"] + contract_hours * HOUR if contract_hours else None
        add("processor", "Processor told us", "GDPR-article-33-2", due, aware)
    add("assess", "Assess the risk", "GDPR-article-33-1", aware + LIMIT, done.get("assess"))
    notify_need = "no" if risk == "none" else "yes"
    add("notify", "Notify the authority", "GDPR-article-33-1", aware + LIMIT, done.get("notify"), notify_need)
    gaps = missing(f)
    add("complete", "Send the remaining information", "GDPR-article-33-4", None, done.get("complete"),
        "no" if risk == "none" or (done.get("notify") is not None and not gaps and done.get("complete") is None and not done.get("gaps"))
        else "wait" if done.get("notify") is None else "yes")
    add("people", "Tell the people affected", "GDPR-article-34-1", None, done.get("people"),
        "wait" if not risk else "no" if risk != "high" or f.get("exempt") in ("a", "b") else "yes")
    add("record", "Keep the record", "GDPR-article-33-5", None, done.get("close"),
        "yes" if risk == "none" or all(s["state"] in ("done", "late", "not needed") for s in out) else "wait")
    if policy_hours is not None and policy_hours * HOUR > LIMIT and risk != "none":
        out[-1:-1] = [{"id": "policy", "title": "Your policy's deadline", "ref": None, "due": aware + policy_hours * HOUR, "at": None, "state": "too late"}]
    return out


def blocked(action: str, f: dict, done: dict, now: float) -> str:
    """Why an action can't be taken now, or "" when it can."""
    risk = f.get("risk") or ""
    if done.get("close") is not None:
        return "This case is closed."
    if action == "notify":
        if done.get("notify") is not None:
            return "The authority has been notified."
        if risk == "none":
            return "No notification is needed when a risk is unlikely."
        need = [k for k in ("nature", "contact") if not f.get(k)]
        if need:
            return "Say what happened and who the contact point is."
        if now > f["aware_at"] + LIMIT and not f.get("delay_reason"):
            return "After 72 hours the notification needs the reasons for the delay."
        return ""
    if action == "complete":
        if done.get("notify") is None:
            return "Notify the authority first."
        if done.get("complete") is not None or not done.get("gaps"):
            return "Nothing is left to send."
        gaps = missing(f)
        return "Still missing: " + ", ".join(label.lower() for k, label, _ in ITEMS if k in gaps) + "." if gaps else ""
    if action == "people":
        if done.get("people") is not None:
            return "The people affected have been told."
        if risk != "high" or f.get("exempt") in ("a", "b"):
            return "This is needed only for a high risk."
        need = [k for k in ("nature", "contact", "consequences", "measures") if not f.get(k)]
        return "Fill in what happened, the contact point, the consequences and the measures." if need else ""
    if action == "close":
        if not risk:
            return "Assess the risk first."
        if risk == "none":
            return "" if f.get("risk_reason") and f.get("nature") else "Record what happened and why a risk is unlikely."
        if done.get("notify") is None:
            return "Notify the authority first."
        if done.get("gaps") and done.get("complete") is None:
            return "Send the remaining information first."
        if risk == "high" and f.get("exempt") not in ("a", "b") and done.get("people") is None:
            return "Tell the people affected first."
        return ""
    raise ValueError("unknown action")


def notification(f: dict, now: float) -> list:
    """The Article 33(3) notification as [label, text or None] rows."""
    def count(n, what):
        return f"about {n:,} {what}" if n is not None else None
    rows = [["Nature of the breach", f.get("nature") or None, "GDPR-article-33-3"],
            ["People concerned", f.get("subjects") or None, "GDPR-article-33-3"], ["Number of people", count(f.get("subjects_n"), "people"), "GDPR-article-33-3"],
            ["Data concerned", f.get("records") or None, "GDPR-article-33-3"], ["Number of records", count(f.get("records_n"), "records"), "GDPR-article-33-3"],
            ["Contact point", f.get("contact") or None, "GDPR-article-33-3"], ["Likely consequences", f.get("consequences") or None, "GDPR-article-33-3"],
            ["Measures taken or proposed", f.get("measures") or None, "GDPR-article-33-3"]]
    if now > f["aware_at"] + LIMIT or f.get("delay_reason"):
        rows.append(["Reasons for the delay", f.get("delay_reason") or None, "GDPR-article-33-1"])
    return rows


def letter(f: dict) -> list:
    """What Article 34(2) requires in the message to the people affected."""
    return [["What happened", f.get("nature") or None, "GDPR-article-34-2"], ["What it could mean for you", f.get("consequences") or None, "GDPR-article-34-2"],
            ["What we are doing", f.get("measures") or None, "GDPR-article-34-2"], ["Who to contact", f.get("contact") or None, "GDPR-article-34-2"]]
