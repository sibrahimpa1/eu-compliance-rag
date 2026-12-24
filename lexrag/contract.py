"""Check a processor's contract against what the GDPR says it must contain: Article 28(3)(a) to (h), and
the breach notice of Article 33(2).

Each requirement is a few word patterns a clause must have, words that turn it around ("is not obliged to"),
and the details the article adds ("documented" instructions). The result says which clause covers it, what is
missing, and what to change: a period is replaced, a clause that rules a duty out is rewritten, and what the
contract lacks goes into a new section. The changes come back in the same Word file as tracked changes, with
everything else in it untouched. No model reads the contract. web/contract.js is the same in the browser.

This finds words, not meaning: an unusual sentence can be missed, so every result shows the clause it rests on."""
from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

from .obligations import BY_ID, limits

HELP = r"\b(?:assist|help|support)"
SUB = r"\b(?:sub-?\s?processor|another processor|other processor|sub-?contract)"
ITEMS = [
    {"id": "instructions", "title": "Acts only on instructions", "ref": "GDPR-article-28-3", "label": "GDPR Article 28(3)(a)",
     "find": [r"\binstruct", r"\bprocess"], "needs": [[r"document|writ", "documented instructions"]],
     "against": r"^(?!.*\b(?:not|never)\b).*\bprocess\w*\b[^.;]{0,200}\b(?:own purposes|own discretion|sees fit)\b",
     "wording": "The {p} processes the personal data only on documented instructions from the {c}, including for transfers to a third country, unless Union or Member State law requires otherwise."},
    {"id": "confidentiality", "title": "Staff bound by confidentiality", "ref": "GDPR-article-28-3", "label": "GDPR Article 28(3)(b)",
     "find": [r"\bconfidential", r"\b(?:person|staff|employee|personnel|anyone|authori[sz]ed|worker)"], "needs": [], "against": "",
     "wording": "The {p} ensures that everyone authorised to process the personal data is bound by confidentiality."},
    {"id": "security", "title": "Security of processing", "ref": "GDPR-article-28-3", "label": "GDPR Article 28(3)(c)",
     "find": [r"\b(?:security|secure|technical and organi[sz]ational)", r"\b(?:measure|article 32|safeguard)"], "needs": [], "against": "",
     "wording": "The {p} takes the technical and organisational security measures required by Article 32 of the GDPR."},
    {"id": "sub-processors", "title": "Sub-processors", "ref": "GDPR-article-28-3", "label": "GDPR Article 28(3)(d)",
     "find": [SUB, r"\b(?:authori[sz]|consent|approv)"],
     "needs": [[r"\b(?:written|writing)\b", "prior written authorisation"], [r"\b(?:same|equivalent|no less|as strict|identical)\b", "the same obligations for them"]],
     "against": r"^(?!.*\b(?:not|never)\b).*(?:sub-?\s?processor|another processor|other processor|sub-?contract)[^.;]{0,200}(?:\bwithout\b[^.;]{0,200}\b(?:authori[sz]ation|consent|approval|notice)|\bdiscretion\b)",
     "wording": "The {p} engages another processor only with the prior written authorisation of the {c}, and binds it by contract to the same data protection obligations."},
    {"id": "rights", "title": "Help with people's requests", "ref": "GDPR-article-28-3", "label": "GDPR Article 28(3)(e)",
     "find": [HELP, r"\b(?:data subject|individual|person)", r"\b(?:rights?|requests?)\b"], "needs": [], "against": "",
     "wording": "The {p} assists the {c} with appropriate measures in answering requests from data subjects to exercise their rights."},
    {"id": "assistance", "title": "Help with breaches and assessments", "ref": "GDPR-article-28-3", "label": "GDPR Article 28(3)(f)",
     "find": [HELP, r"\b(?:breach|impact assessment|supervisory authorit|articles? 3[2-6])"],
     "needs": [[r"impact assessment|articles? 3[56]|32 (?:to|and|-|\u2013) 36", "data protection impact assessments"]], "against": "",
     "wording": "The {p} assists the {c} in meeting Articles 32 to 36 of the GDPR: security, breach notification, data protection impact assessments and prior consultation."},
    {"id": "end", "title": "Deletion or return at the end", "ref": "GDPR-article-28-3", "label": "GDPR Article 28(3)(g)",
     "find": [r"\b(?:delet|return|eras|destr)", r"\b(?:end|ends|terminat\w*|expir\w*|complet\w*)\b", r"\b(?:data|copies)\b"],
     "needs": [[r"\b(?:choice|choos|option|elect|request|instruct|decid)", "the choice between deletion and return"]],
     "against": r"^(?!.*\b(?:not|never)\b).*\b(?:retain|keep|store)\b[^.;]{0,200}\bdata\b[^.;]{0,200}\b(?:indefinitely|own purposes|as long as it)\b",
     "wording": "At the end of the services the {p}, at the choice of the {c}, deletes or returns all personal data and deletes existing copies unless Union or Member State law requires storage."},
    {"id": "audits", "title": "Information and audits", "ref": "GDPR-article-28-3", "label": "GDPR Article 28(3)(h)",
     "find": [r"\b(?:audit|inspect)", r"\b(?:allow|contribut|permit|available|demonstrat|right|may|entitled|submit|cooperat)"], "needs": [],
     "against": r"\b(?:no right to|may not|shall not|cannot|no)\s+(?:(?:be (?:permitted|entitled) to|conduct|carry out|perform|request|on-site|any)\s+)*(?:audit|inspect)",
     "wording": "The {p} makes available all information needed to demonstrate compliance with Article 28 of the GDPR, and allows and contributes to audits and inspections by the {c} or an auditor it mandates."},
    {"id": "breach", "title": "Breach notice in time", "ref": "GDPR-article-33-2", "label": "GDPR Article 33(2)",
     "find": [r"\bbreach|\bincident", r"\b(?:notif\w*|inform|informs|alert|alerts|tell|tells|report|reports)\s+(?!(?:to )?(?:the |any |relevant |competent |affected )*(?:supervisory|authorit|individual|data subject|people))"],
     "needs": [], "against": "", "deadline": "breach-processor",
     "wording": "The {p} notifies the {c} of a personal data breach without undue delay and at the latest within 48 hours of becoming aware of it."},
]
RULES_OUT = r"\b(?:not|nor|no)\b[^.;]{0,30}\b(?:required|obliged|obligated|obligation|duty)\b|\bwithout (?:any )?(?:obligation|duty)\b|\bmay refuse\b"
SOON = r"undue delay|\bimmediate|\bprompt"
DEFINES = r"\bmeans\b(?!.*\b(?:shall|will|must|undertakes?|agrees? to)\b)"
THEIRS = r"^(?:\(?[0-9a-z][0-9.]*[.)]?\s+)?the (?:controller|customer|client|company) (?:shall|will|must|is responsible|undertakes|agrees)\b(?!.*\b(?:processor|supplier|vendor|provider|contractor)\s+(?:shall|will|must)\b)"
PARTIES = {"p": ["Processor", "Supplier", "Vendor", "Service Provider", "Provider", "Contractor"], "c": ["Controller", "Customer", "Client", "Company"]}
SECTION = "Data protection terms"
WORDS = {"rules_out": RULES_OUT, "soon": SOON, "defines": DEFINES, "theirs": THEIRS, "parties": PARTIES, "section": SECTION}
NUMBER = re.compile(r"^\s*(?:\(?[0-9]+(?:\.[0-9]+)*[.)]?|\([a-z]{1,3}\)|[a-z]\))\s+")
START = re.compile(r"^(?:\(?[0-9]+(?:\.[0-9]+)*[.)]?|\([a-z]{1,3}\)|[a-z]\)|[-*\u2022])\s")
STOP = re.compile(r"^\s*(?:annex|schedule|appendix|exhibit|signed|signature|in witness)\b", re.I)
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")     # not allowed in XML 1.0
LONG = 8000      # characters of one paragraph that are read: a clause is shorter
MAX_TEXT, MAX_XML = 400_000, 20_000_000


class Unreadable(ValueError):
    pass


def _has(pattern, text):
    return re.search(pattern, text, re.I | re.S) is not None


# ---------------------------------------------------------------- reading
def from_text(text: str) -> dict:
    """Pasted text or Markdown as paragraphs. Lines cut at a fixed width are put back together."""
    text = CONTROL.sub("", text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n"))
    title = ""
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if m:
        t = re.search(r"^title:[ \t]*(.+)$", m.group(1), re.M)
        title, text = t.group(1).strip() if t else "", text[m.end():]
    lines = text.split("\n")
    wrapped = max([len(x) for x in lines] or [0]) <= 100
    blocks, gap = [], True
    for line in lines:
        s = re.sub(r"\s+", " ", line).strip()
        if not s:
            gap = True
            continue
        head = re.match(r"^#+\s+", s)
        if head:
            s = s[head.end():]
        head = bool(head) or (len(s) < 80 and re.match(r"^[0-9]+\.?\s+\S", s) is not None and s[-1] not in ".;:,")
        if wrapped and not gap and not head and blocks and not blocks[-1]["head"] and not START.match(s):
            blocks[-1]["text"] += " " + s
        else:
            blocks.append({"text": s, "head": head})
        gap = False
    return _named(title, blocks)


def _named(title, blocks):
    if not title and blocks and len(blocks[0]["text"]) < 120 and not NUMBER.match(blocks[0]["text"]):
        title, blocks[0]["head"] = blocks[0]["text"].strip(), True
    if not blocks:
        raise Unreadable("There is no text in it.")
    if sum(len(b["text"]) for b in blocks) > MAX_TEXT:
        raise Unreadable("This is longer than a contract: 400,000 characters at most.")
    return {"title": title or "Contract", "blocks": blocks}


def from_docx(data: bytes) -> dict:
    return from_xml(document_xml(data))


def document_xml(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > MAX_XML:
                raise Unreadable("This Word file is too large.")
            with z.open(info) as f:
                raw = f.read(MAX_XML + 1)
        if len(raw) > MAX_XML:
            raise Unreadable("This Word file is too large.")
        return raw.decode("utf-8")
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError, RuntimeError, NotImplementedError, EOFError, OSError):
        raise Unreadable("This isn't a Word document (.docx).") from None
    except Exception as e:      # zlib.error and the like: a damaged file
        if isinstance(e, Unreadable):
            raise
        raise Unreadable("This Word file is damaged.") from None


ENTITY = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}
TAG = re.compile(r"<[^>]*>|[^<]+")


def _plain(t):
    def one(m):
        if m.group(1) in ENTITY:
            return ENTITY[m.group(1)]
        n = int(m.group(1)[2:], 16) if m.group(1)[1] in "xX" else int(m.group(1)[1:])
        return chr(n) if 0 < n < 0x110000 and not 0xD800 <= n < 0xE000 else "\ufffd"
    return re.sub(r"&(amp|lt|gt|quot|apos|#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6});", one, t)


def _mark(x, key, end, m):
    """Properties can hold their own older version inside: the outer pair counts."""
    if end:
        x[key][1] = m.end()
    elif x[key] is None:
        x[key] = [m.start(), 0]


def paragraphs(xml: str) -> list:
    """Every paragraph of document.xml with its place in the string, its text and its runs. The string is
    scanned, not rebuilt, so what isn't changed stays byte for byte what Word wrote."""
    out, open_, runs, gone, added = [], [], [], 0, 0
    text_at = None
    for m in TAG.finditer(xml):
        tok = m.group(0)
        if tok[0] != "<":
            if text_at is not None and runs and not gone:
                runs[-1]["parts"].append(["t", _plain(tok)])
            continue
        name = re.match(r"</?([^\s/>]+)", tok)
        name, end, empty = name.group(1) if name else "", tok.startswith("</"), tok.endswith("/>")
        if name == "w:p":
            if end and open_:
                p = open_.pop()
                p["e"] = m.end()
                p["text"] = "".join(x[1] if x[0] == "t" else x[2] for r in p["runs"] for x in r["parts"])
                out.append(p)
            elif not end and not empty:
                open_.append({"s": m.start(), "e": 0, "runs": [], "ppr": None, "text": ""})
        elif name in ("w:del", "w:moveFrom") and not empty:
            gone += -1 if end else 1
        elif name in ("w:ins", "w:moveTo") and not empty:
            added += -1 if end else 1
        elif name == "w:pPr" and open_ and not empty:
            _mark(open_[-1], "ppr", end, m)
        elif name == "w:r":
            if end and runs:
                r = runs.pop()
                r["e"] = m.end()
                if open_ and not r["gone"]:
                    open_[-1]["runs"].append(r)
            elif not end and not empty:
                runs.append({"s": m.start(), "e": 0, "rpr": None, "parts": [], "gone": gone > 0, "ins": added > 0, "odd": False})
        elif name == "w:rPr" and runs and not empty and (not open_ or runs[-1]["s"] > open_[-1]["s"]):
            _mark(runs[-1], "rpr", end, m)
        elif name == "w:t":
            text_at = None if end or empty else m.end()
        elif name in ("w:tab", "w:br", "w:cr", "w:noBreakHyphen") and runs and empty and not (runs[-1]["rpr"] and not runs[-1]["rpr"][1]):
            if not gone:
                runs[-1]["parts"].append(["x", tok, "-" if name == "w:noBreakHyphen" else " "])
        elif runs and not end and name not in ("w:rPr",) and not (runs[-1]["rpr"] and not runs[-1]["rpr"][1]):
            runs[-1]["odd"] = True       # a picture, a field or a note mark: a run that can't be cut
    return sorted(out, key=lambda p: p["s"])


def from_xml(xml: str) -> dict:
    blocks = []
    for i, p in enumerate(paragraphs(xml)):
        if p["text"].strip():
            style = re.search(r'<w:pStyle w:val="([^"]*)"', xml[p["ppr"][0]:p["ppr"][1]]) if p["ppr"] else None
            blocks.append({"text": p["text"], "head": bool(style and re.match(r"(?:heading|title)", style.group(1), re.I)), "p": i})
    return _named("", blocks)


# ---------------------------------------------------------------- checking
def parties(blocks: list) -> dict:
    """What the contract calls the two sides, so that new wording uses the same names."""
    text = "\n".join(b["text"] for b in blocks)
    out = {}
    for k, names in PARTIES.items():
        counts = [len(re.findall(r"\bthe " + n + r"\b", text, re.I)) for n in names]
        out[k] = names[counts.index(max(counts))]
    return out


def check(contract: dict) -> list:
    """One result per requirement: covered, partial, conflict or missing, with the clauses it rests on."""
    blocks, who = contract["blocks"], parties(contract["blocks"])
    live = [(i, b["text"][:LONG]) for i, b in enumerate(blocks) if not b["head"] and not _has(DEFINES, b["text"][:LONG]) and not _has(THEIRS, b["text"][:LONG].strip())]
    out = []
    for item in ITEMS:
        found, against = [], []
        for i, t in live:
            hit = all(_has(p, t) for p in item["find"])
            if (item["against"] and _has(item["against"], t)) or (hit and _has(RULES_OUT, t)):
                against.append(i)
            elif hit:
                found.append(i)
        joined = "\n".join(blocks[i]["text"] for i in found)
        lacks = [what for p, what in item["needs"] if found and not _has(p, joined)]
        late = []
        if item.get("deadline") and found:
            timed = [(i, limits(BY_ID[item["deadline"]], blocks[i]["text"][:LONG])) for i in found]
            late = [[i, [x["start"], x["end"], x["phrase"], x["fix"]]] for i, xs in timed for x in xs if not x["ok"]]
            if not any(xs for _, xs in timed) and not _has(SOON, joined):
                lacks.append("a deadline")
        status = "conflict" if against or late else "missing" if not found else "partial" if lacks else "covered"
        out.append({"id": item["id"], "title": item["title"], "ref": item["ref"], "label": item["label"], "status": status,
                    "clauses": against or list(dict.fromkeys(x[0] for x in late)) or found, "against": bool(against), "late": [] if against else late,
                    "lacks": lacks if status == "partial" else [],
                    "wording": "" if status == "covered" else item["wording"].replace("{p}", who["p"]).replace("{c}", who["c"])})
    return out


def plan(contract: dict, results: list, picked=None) -> dict:
    """The changes for the picked requirements (all by default): new text per paragraph, and a section to add."""
    blocks, change, add = contract["blocks"], {}, []
    for r in results:
        if r["status"] == "covered" or (picked is not None and r["id"] not in picked):
            continue
        if r["against"]:
            for n, i in enumerate(r["clauses"]):
                change.setdefault(i, {"whole": [], "spans": []})["whole"] += [r["wording"]] if n == 0 else []
        elif r["late"]:
            for i, x in r["late"]:
                change.setdefault(i, {"whole": [], "spans": []})["spans"].append(x)
        else:
            add.append(r["wording"])
    edits = []
    for i in sorted(change):
        t, c = blocks[i]["text"], change[i]
        m = NUMBER.match(t)
        if not c["spans"] or c["whole"]:
            edits.append({"at": i, "cuts": [[m.end() if m else 0, len(t), " ".join(c["whole"])]]})
        else:
            edits.append({"at": i, "cuts": [[s, e, fix] for s, e, _, fix in c["spans"]]})
        for s, e, new in reversed(edits[-1]["cuts"]):
            t = t[:s] + new + t[e:]
        edits[-1]["after"] = t
    if not add:
        return {"edits": edits, "after": None, "section": []}
    hits = [i for r in results for i in r["clauses"]]
    stop = next((i for i, b in enumerate(blocks) if STOP.match(b["text"]) and len(b["text"]) < 80 and i > min(hits or [0])), len(blocks))
    numbered = [m for b in blocks[:stop] for m in [re.match(r"^\s*([0-9]{1,2})(\.[0-9]{1,2})?[.)]?\s", b["text"])] if m]
    if sum(1 for m in numbered if m.group(2)) >= 2:
        n = max(int(m.group(1)) for m in numbered) + 1
        section = [f"{n}. {SECTION}"] + [f"{n}.{k} {w}" for k, w in enumerate(add, 1)]
    else:
        section = [SECTION] + add
    return {"edits": edits, "after": stop - 1, "section": section}


# ---------------------------------------------------------------- writing
def _esc(t):
    return escape(CONTROL.sub("", t))


def amend(xml: str, contract: dict, planned: dict, author: str, date: str) -> str:
    """document.xml with the plan as tracked changes. Runs keep their formatting; only the ones cut are rewritten."""
    ps = paragraphs(xml)
    quote = lambda t: '"' + _esc(t).replace('"', "&quot;") + '"'  # noqa: E731
    who = f"w:author={quote(author)} w:date={quote(date)}"
    ids = [max([int(x) for x in re.findall(r'w:id="([0-9]{1,9})"', xml)] or [0])]

    def tag():
        ids[0] += 1
        return f'w:id="{ids[0]}" {who}'
    swaps = []
    for e in planned["edits"]:
        p = ps[contract["blocks"][e["at"]]["p"]]
        at, cuts, placed = 0, e["cuts"], set()
        for r in p["runs"]:
            size = sum(len(x[1] if x[0] == "t" else x[2]) for x in r["parts"])
            a, b = at, at + size
            at = b
            if r["odd"] or not any(s < b and end > a for s, end, _ in cuts):
                continue
            rpr = xml[r["rpr"][0]:r["rpr"][1]] if r["rpr"] else ""
            pos, bits = a, []
            for part in r["parts"]:
                if part[0] == "x":
                    cut = any(s <= pos < end for s, end, _ in cuts)
                    bits.append(f"<w:del {tag()}><w:r>{rpr}{part[1]}</w:r></w:del>" if cut else f"<w:r>{rpr}{part[1]}</w:r>")
                    pos += len(part[2])
                    continue
                edge = sorted({pos, pos + len(part[1])} | {x for s, end, _ in cuts for x in (s, end) if pos < x < pos + len(part[1])})
                for s, t in zip(edge, edge[1:]):
                    piece = _esc(part[1][s - pos:t - pos])
                    k = next((k for k, c in enumerate(cuts) if c[0] <= s < c[1]), None)
                    if k is None:
                        bits.append(f'<w:r>{rpr}<w:t xml:space="preserve">{piece}</w:t></w:r>')
                        continue
                    if k not in placed and cuts[k][2]:
                        new = f'<w:r>{rpr}<w:t xml:space="preserve">{_esc(cuts[k][2])}</w:t></w:r>'
                        bits.append(new if r["ins"] else f"<w:ins {tag()}>{new}</w:ins>")
                    placed.add(k)
                    bits.append(f'<w:del {tag()}><w:r>{rpr}<w:delText xml:space="preserve">{piece}</w:delText></w:r></w:del>')
                pos += len(part[1])
            swaps.append((r["s"], r["e"], "".join(bits)))
        for k, c in enumerate(cuts):
            if k not in placed and c[2]:      # the words sit in a run that can't be cut: the new ones go after them
                end = p["e"] - len("</w:p>")
                swaps.append((end, end, f'<w:ins {tag()}><w:r><w:t xml:space="preserve"> {_esc(c[2])}</w:t></w:r></w:ins>'))
    if planned["section"]:
        p = ps[contract["blocks"][planned["after"]]["p"]]
        ppr = xml[p["ppr"][0]:p["ppr"][1]] if p["ppr"] else "<w:pPr></w:pPr>"
        ppr = re.sub(r"<w:(sectPr|rPr|pPrChange|numPr)\b[^>]*/>|<w:(sectPr|rPr|pPrChange|numPr)\b.*?</w:\2>", "", ppr, flags=re.S)
        first = next((r for r in p["runs"] if r["rpr"]), None)
        look = xml[first["rpr"][0]:first["rpr"][1]] if first else ""
        bold = "".join(m.group(0) for m in [re.search(r"<w:rFonts\b[^>]*/>", look)] if m) + "<w:b/>" + "".join(m.group(0) for m in [re.search(r"<w:sz\b[^>]*/>", look)] if m)
        new = ""
        for i, t in enumerate(planned["section"]):
            rpr = look if i else f"<w:rPr>{bold}</w:rPr>"
            new += (f'<w:p>{ppr[:-len("</w:pPr>")]}<w:rPr><w:ins {tag()}/></w:rPr></w:pPr><w:ins {tag()}><w:r>{rpr}'
                    f'<w:t xml:space="preserve">{_esc(t)}</w:t></w:r></w:ins></w:p>')
        swaps.append((p["e"], p["e"], new))
    for s, e, new in sorted(swaps, key=lambda x: (-x[0], -x[1])):
        xml = xml[:s] + new + xml[e:]
    return xml


def plain_xml(contract: dict) -> str:
    """A document.xml for a contract that came as text."""
    from .docx import NS
    paras = "".join(f'<w:p><w:r>{"<w:rPr><w:b/></w:rPr>" if b["head"] else ""}<w:t xml:space="preserve">{_esc(b["text"])}</w:t></w:r></w:p>' for b in contract["blocks"])
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{paras}</w:body></w:document>'


def report(data, picked=None) -> tuple:
    """(contract, results, plan) for text or the bytes of a Word file."""
    contract = from_docx(data) if isinstance(data, bytes) else from_text(data)
    results = check(contract)
    return contract, results, plan(contract, results, picked)


def redlined(data, author: str, date: str, picked=None) -> bytes:
    """The contract as a Word file with the changes tracked. A Word file comes back as itself."""
    from .docx import RELS, TYPES
    contract, _, planned = report(data, picked)
    if isinstance(data, bytes):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if len(z.infolist()) > 2000 or sum(i.file_size for i in z.infolist()) > 5 * MAX_XML:
                raise Unreadable("This Word file is too large.")
            try:
                parts = [(i.filename, z.read(i)) for i in z.infolist()]
            except Exception:  # noqa: BLE001 - a part next to the text is damaged
                raise Unreadable("This Word file is damaged.") from None
        xml = document_xml(data)
    else:
        xml = plain_xml(contract)
        parts = [("[Content_Types].xml", TYPES), ("_rels/.rels", RELS), ("word/document.xml", b"")]
        for i, b in enumerate(contract["blocks"]):
            b["p"] = i
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for name, content in parts:
            out.writestr(name, amend(xml, contract, planned, author, date) if name == "word/document.xml" else content)
    return buf.getvalue()
