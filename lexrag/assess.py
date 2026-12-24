"""Classify an AI system under the AI Act, and list what follows from it.

The questions follow the order of the Act: is it an AI system at all (Article 3), is the practice
prohibited (Article 5), is it a safety component (Article 6(1)), is it in an Annex III area (Article
6(2)), does the exception in Article 6(3) hold. Each answer may be "unsure".

- While a deciding question is open, the result is the set of classes still possible, found by trying
  every answer to it, not a guess.
- "What it rests on" is found the same way: each deciding answer is flipped, and the ones that would
  change the class are listed with the class they would lead to.
- Duties come with the provision they rest on and, where the obligation map checks one, its status in
  the company's own documents.

QUESTIONS is data and is shared with the browser demo; the logic is ported in web/rules.js and a
parity test compares the two over generated answers. This sorts facts; it is not legal advice, and
it does not track from which date each duty applies."""
from __future__ import annotations

YES_NO = [["yes", "Yes"], ["no", "No"]]
A = "AIAct-article-"
G = "GDPR-article-"
AREAS = [["none", "None of these"], ["1", "Biometrics"], ["2", "Critical infrastructure"], ["3", "Education and training"],
         ["4", "Hiring and managing workers"], ["5", "Essential services and benefits"], ["6", "Law enforcement"],
         ["7", "Migration and borders"], ["8", "Justice and elections"]]
# id, question, options, the provision, and whether several options may be picked
QUESTIONS = [
    {"id": "is_ai", "q": "Does it infer its outputs from input, with some autonomy?", "options": YES_NO, "ref": A + "3-1", "part": "Scope"},
    {"id": "role", "q": "What is your role?", "options": [["deployer", "We use it"], ["provider", "We build or sell it"], ["both", "Both"]],
     "ref": A + "3-4", "part": "Scope"},
    {"id": "practice", "q": "Does it do anything the Act prohibits?", "many": True, "ref": A + "5-1-a", "part": "Prohibited practices", "options": [
        ["none", "None of these"], ["a", "Manipulate people subliminally or deceptively"], ["b", "Exploit age, disability or hardship"], ["c", "Score people socially"],
        ["d", "Predict crime from profiling alone"], ["e", "Scrape faces to build a database"], ["f", "Read emotions at work or in education"],
        ["g", "Infer sensitive traits from biometrics"], ["h", "Identify people live in public for law enforcement"]]},
    {"id": "medical", "q": "Is reading emotions only for medical or safety reasons?", "options": YES_NO, "ref": A + "5-1-f", "part": "Prohibited practices"},
    {"id": "product", "q": "Is it a safety component of a product that needs third-party conformity assessment?", "options": YES_NO, "ref": A + "6-1", "part": "High risk"},
    {"id": "area", "q": "Which area is it used in?", "options": AREAS, "ref": "AIAct-annex-III", "part": "High risk"},
    {"id": "profiling", "q": "Does it profile people?", "options": YES_NO, "ref": A + "6-3", "part": "High risk"},
    {"id": "narrow", "q": "Is it limited to one of these?", "many": True, "ref": A + "6-3", "part": "High risk", "options": [
        ["none", "None of these"], ["a", "A narrow procedural task"], ["b", "Improving work a person has finished"],
        ["c", "Spotting deviations from past decisions"], ["d", "Preparing for an assessment"]]},
    {"id": "influence", "q": "Could it still materially influence a decision about a person?", "options": YES_NO, "ref": A + "6-3", "part": "High risk"},
    {"id": "rebrand", "q": "Have you put your name on it, modified it substantially or changed its purpose?", "options": YES_NO, "ref": A + "25-1", "part": "Your use"},
    {"id": "workplace", "q": "Is it used on your own workers or at their workplace?", "options": YES_NO, "ref": A + "26-7", "part": "Your use"},
    {"id": "people", "q": "Does it make or assist decisions about people?", "options": YES_NO, "ref": A + "26-11", "part": "Your use"},
    {"id": "public", "q": "Are you a public body, or do you provide public services with it?", "options": YES_NO, "ref": A + "27-1", "part": "Your use"},
    {"id": "credit", "q": "Does it score credit, or price life or health insurance?", "options": YES_NO, "ref": A + "27-1", "part": "Your use"},
    {"id": "shows", "q": "Does it do anything people must be told about?", "many": True, "ref": A + "50-1", "part": "Transparency", "options": [
        ["none", "None of these"], ["chat", "Talk to people directly"], ["synth", "Generate text, images, audio or video"],
        ["emotion", "Recognise emotions or categorise by biometrics"], ["fake", "Produce deep fakes"]]},
    {"id": "personal", "q": "Does it process personal data?", "options": YES_NO, "ref": G + "4-1", "part": "Personal data"},
    {"id": "solely", "q": "Does it decide about people with no human involved, with legal or similar effect?", "options": YES_NO, "ref": G + "22-1", "part": "Personal data"},
    {"id": "scale", "q": "Does the processing include any of these?", "many": True, "ref": G + "35-3", "part": "Personal data", "options": [
        ["none", "None of these"], ["a", "Extensive automated evaluation that decisions rest on"], ["b", "Special categories on a large scale"],
        ["c", "Large-scale monitoring of a public area"]]},
]
Q = {q["id"]: q for q in QUESTIONS}
CLASSES = {"outside": "Outside the AI Act", "prohibited": "Prohibited", "high": "High risk", "exempt": "Annex III, not high risk",
           "transparency": "Transparency duties", "minimal": "No specific duties", "open": "Not decided"}
DECIDING = ("is_ai", "practice", "medical", "product", "area", "profiling", "narrow", "influence", "shows")


def known(facts, qid):
    """The answer, or None when it is missing or unsure. For "pick any": the picked options without "none"."""
    v = facts.get(qid)
    if Q[qid].get("many"):
        if not isinstance(v, list) or not v or "unsure" in v:
            return None
        return [x for x in v if x != "none"]
    return None if v in (None, "", "unsure") else v


def check(facts: dict) -> dict:
    """Facts as they may be stored: known questions, known options, "none" never next to another option."""
    out = {}
    if not isinstance(facts, dict):
        raise ValueError("answers must be an object")
    for qid, v in facts.items():
        if qid not in Q:
            raise ValueError(f"unknown question {qid}")
        allowed = [o[0] for o in Q[qid]["options"]] + ["unsure"]
        vals = v if isinstance(v, list) else [v]
        if bool(Q[qid].get("many")) != isinstance(v, list) or any(x not in allowed for x in vals) or len(set(map(str, vals))) != len(vals):
            raise ValueError(f"{qid}: not an answer to this question")
        if len(vals) > 1 and ("none" in vals or "unsure" in vals):
            raise ValueError(f"{qid}: that answer stands alone")
        if v != []:
            out[qid] = v
    return out


def _walk(facts):
    """(class or "open", the question it is open on, deciding questions passed, provisions it rests on)."""
    seen, refs = [], []

    def get(qid, ref=None):
        seen.append(qid)
        v = known(facts, qid)
        if v is not None:
            refs.append(ref or Q[qid]["ref"])
        return v
    ai = get("is_ai")
    if ai != "yes":
        return ("open" if ai is None else "outside"), "is_ai" if ai is None else None, seen, refs
    p = get("practice")
    if p is None:
        return "open", "practice", seen, refs
    if p == ["f"]:
        refs[-1] = A + "5-1-f"
        m = get("medical", A + "5-1-f")
        if m is None:
            return "open", "medical", seen, refs
        if m == "no":
            return "prohibited", None, seen, refs
    elif p:
        refs[-1:] = [A + "5-1-" + x for x in p]
        return "prohibited", None, seen, refs
    product = get("product")
    if product == "yes":
        return "high", None, seen, refs
    if product is None:
        return "open", "product", seen, refs
    area = get("area")
    if area is None:
        return "open", "area", seen, refs
    if area != "none":
        refs[-1:] = ["AIAct-annex-III-" + area, A + "6-2"]
        prof = get("profiling")
        if prof != "no":
            return ("open" if prof is None else "high"), "profiling" if prof is None else None, seen, refs
        narrow = get("narrow")
        if narrow is None:
            return "open", "narrow", seen, refs
        if not narrow:
            return "high", None, seen, refs
        inf = get("influence")
        if inf is None:
            return "open", "influence", seen, refs
        return ("high" if inf == "yes" else "exempt"), None, seen, refs
    shows = get("shows", A + "50-1")
    if shows is None:
        return "open", "shows", seen, refs
    refs[-1:] = [SHOW_REF[x] for x in shows]
    return ("transparency" if shows else "minimal"), None, seen, refs


SHOW_REF = {"chat": A + "50-1", "synth": A + "50-2", "emotion": A + "50-3", "fake": A + "50-4"}


def _tries(qid):
    many = Q[qid].get("many")
    return [[o[0]] if many else o[0] for o in Q[qid]["options"]]


def possible(facts) -> list:
    cls, ask, _, _ = _walk(facts)
    if cls != "open":
        return [cls]
    found = {c for v in _tries(ask) for c in possible({**facts, ask: v})}
    return [c for c in CLASSES if c in found]


def rests_on(facts) -> list:
    """The answers that decide the class: flipping any one of them could change it."""
    cls, _, seen, _ = _walk(facts)
    out = []
    if cls == "open":
        return out
    for qid in seen:
        leads = {c for v in _tries(qid) if v != facts[qid] for c in possible({**facts, qid: v})} - {cls}
        if leads:
            out.append({"id": qid, "leads": [c for c in CLASSES if c in leads]})
    return out


def visible(facts) -> list:
    """The questions that matter given the answers so far, in order."""
    cls, _, seen, _ = _walk(facts)
    ids = list(seen)
    if known(facts, "is_ai") == "yes":
        ids.append("role")
    role = known(facts, "role")
    uses = role in ("deployer", "both")
    area = known(facts, "area")
    if cls == "high":
        if role == "deployer":
            ids.append("rebrand")
        if uses:
            ids.append("workplace")
            if area not in (None, "none"):
                ids.append("people")
                if area != "2":
                    ids.append("public")
                if area == "5":
                    ids.append("credit")
    if cls in ("high", "exempt", "transparency", "minimal"):
        ids.append("shows")
    if cls not in ("open", "outside", "prohibited"):
        ids.append("personal")
        if known(facts, "personal") == "yes":
            ids += ["solely", "scale"]
    return [q["id"] for q in QUESTIONS if q["id"] in ids]


def _duties(facts, cls) -> list:
    yes = lambda q: known(facts, q) == "yes"        # noqa: E731
    role, area = known(facts, "role"), known(facts, "area")
    uses, builds = role in ("deployer", "both"), role in ("provider", "both")
    out = []

    def add(text, ref, obligation=None):
        out.append({"text": text, "ref": ref, "obligation": obligation})
    if cls == "outside":
        return out
    if cls == "prohibited":
        add("Stop, or do not start, using it", _walk(facts)[3][-1], "emotion-recognition" if "f" in (known(facts, "practice") or []) else None)
        return out
    if role:
        add("Make sure the people working with it are AI literate", A + "4", "ai-literacy")
    if cls == "high":
        if builds or yes("rebrand"):
            add("Meet the provider obligations", A + "16")
            add("Complete the conformity assessment", A + ("43-1" if area == "1" else "43-2" if area not in (None, "none") else "43-3"))
            if area not in (None, "none", "2"):
                add("Register it in the EU database", A + "49-1")
        if uses:
            add("Use it according to the provider's instructions", A + "26-1")
            add("Assign human oversight to competent people", A + "26-2", "human-oversight")
            add("Check that input data is relevant and representative", A + "26-4")
            add("Monitor it and report risks and serious incidents", A + "26-5")
            add("Keep its logs for at least six months", A + "26-6", "ai-logs")
            if yes("workplace"):
                add("Tell workers and their representatives first", A + "26-7", "worker-notice")
            if yes("people"):
                add("Tell people that it helps decide about them", A + "26-11", "inform-candidates")
            if yes("public") or yes("credit"):
                add("Carry out a fundamental rights impact assessment", A + "27-1")
    if cls == "exempt" and builds:
        add("Document why it is not high risk", A + "6-4")
        add("Register it in the EU database", A + "49-2")
    for s in known(facts, "shows") or []:
        needs_provider = s in ("chat", "synth")
        if (needs_provider and builds) or (not needs_provider and uses):
            add({"chat": "Make clear that people are talking to an AI system", "synth": "Mark its output as artificially generated",
                 "emotion": "Tell the people exposed to it", "fake": "Disclose that the content is artificial"}[s], SHOW_REF[s])
    if yes("personal"):
        if yes("solely"):
            add("Offer human intervention and a way to contest the decision", G + "22-3")
        if known(facts, "scale"):
            add("Carry out a data protection impact assessment", G + "35-3", "dpia")
        elif cls == "high":
            add("Decide whether a data protection impact assessment is needed", G + "35-1", "dpia")
    return out


def result(facts: dict, map_status: dict | None = None) -> dict:
    cls, ask, seen, refs = _walk(facts)
    show = visible(facts)
    duties = [] if cls == "open" else _duties(facts, cls)
    for d in duties:
        d["status"] = (map_status or {}).get(d["obligation"]) if d["obligation"] else None
    return {"class": cls, "open_on": ask, "possible": possible(facts), "rests_on": rests_on(facts), "visible": show,
            "unanswered": [q for q in show if known(facts, q) is None], "duties": duties,
            "refs": list(dict.fromkeys(refs + [d["ref"] for d in duties]))}
