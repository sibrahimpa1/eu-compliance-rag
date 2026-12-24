"""Ingest the official EUR-Lex HTML of the GDPR and the EU AI Act into citable chunks.

Chunking follows the legal structure, never a fixed token window:
- one chunk per numbered paragraph of an article (Article 6(1), Article 6(2), ...);
  an article without numbered paragraphs is one chunk;
- one chunk per recital;
- annexes split at their own numbered points, so Annex III point 4 stays one unit.
Every chunk keeps its regulation, article, paragraph, title and chapter, and the text it
was built from, so a citation can always be traced back to EUR-Lex.

Run: python -m lexrag.ingest            (re-downloads from EUR-Lex, then rebuilds data/corpus.json)
     python -m lexrag.ingest --offline  (rebuilds from data/raw/*.html already on disk)
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.request
from pathlib import Path

import warnings

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
CORPUS = ROOT / "data" / "corpus.json"

SOURCES = {
    "GDPR": {"celex": "32016R0679", "name": "Regulation (EU) 2016/679 (GDPR)"},
    "AI Act": {"celex": "32024R1689", "name": "Regulation (EU) 2024/1689 (AI Act)"},
}
MAX_PAGE = 20_000_000   # bytes; both regulations are under 2 MB
HTML_URL = "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:{celex}"

# "Article 9(1) of Regulation (EU) 2016/679" -> a GDPR reference inside the AI Act
EXTERNAL_REF = re.compile(r"Articles?\s+(\d+)(?:\((\d+)\))?[^.;]{0,40}?of Regulation \(EU\) (2016/679|2024/1689)")
OTHER = {"2016/679": "GDPR", "2024/1689": "AI Act"}


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def download(reg: str) -> Path:
    RAW.mkdir(parents=True, exist_ok=True)
    celex = SOURCES[reg]["celex"]
    req = urllib.request.Request(HTML_URL.format(celex=celex), headers={"User-Agent": "lexrag-ingest/0.1"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read()
    if b'class="eli-subdivision"' not in body:
        raise RuntimeError(f"{celex}: EUR-Lex returned an unexpected page; keeping the old copy")
    path = RAW / f"{celex}.html"
    path.write_bytes(body)
    return path


def _chapter_titles(soup) -> dict:
    """Map art_N -> 'Chapter II: Principles' using the chapter divs that contain it."""
    out = {}
    for cpt in soup.select('div[id^="cpt_"]'):
        if "." in cpt["id"]:
            continue
        num = cpt.find("p", class_="oj-ti-section-1", recursive=False)
        name = cpt.find("p", class_="oj-ti-section-2")
        parts = []
        if num is not None:
            parts.append(clean(num.get_text(" ")).replace("CHAPTER", "Chapter"))
        if name is not None:
            parts.append(re.sub(r"\b(ai|eu)\b", lambda m: m.group().upper(), clean(name.get_text(" ")).capitalize(), flags=re.I))
        title = ": ".join(parts)
        for art in cpt.select('div.eli-subdivision[id^="art_"]'):
            out.setdefault(art["id"], title)
    return out


BARE_REF = re.compile(r"Regulations? \(EU\) (2016/679|2024/1689)")
LIMIT = 2800  # characters; longer paragraphs are split at their own points (a), (b), ...


def _refs(text: str, reg: str) -> list:
    refs, seen = [], set()
    for m in EXTERNAL_REF.finditer(text):
        target = OTHER[m.group(3)]
        if target != reg:
            refs.append({"regulation": target, "article": m.group(1), "paragraph": m.group(2)})
            seen.add(target)
    for m in BARE_REF.finditer(text):
        target = OTHER[m.group(1)]
        if target != reg and target not in seen:
            refs.append({"regulation": target, "article": None, "paragraph": None})
            seen.add(target)
    return refs


def split_points(text: str, numbered: bool) -> list:
    """Split a long provision at its top-level points, keeping the lead-in sentence with each.

    numbered=True splits definitions lists at (1), (2), ...; otherwise at (a), (b), ... in order,
    so a roman (i) inside point (h) is never mistaken for point (i)."""
    if numbered:
        marks = [m for m in re.finditer(r"(?:^| )\((\d+)\) ", text)]
        seq, out, want = [], [], 1
        for m in marks:
            if int(m.group(1)) == want:
                seq.append(m)
                want += 1
    else:
        seq, want = [], "a"
        for m in re.finditer(r"(?:^| )\(([a-z])\) ", text):
            # "(i)" right after a colon opens a roman sub-list inside the point, as in Article 5(1)(h)
            nested = m.group(1) == "i" and text[:m.start()].rstrip().endswith(":")
            if m.group(1) == want and not nested:
                seq.append(m)
                want = chr(ord(want) + 1)
    if len(seq) < 2:
        return [("", text)]
    lead = text[:seq[0].start()].strip()
    pieces = []
    for i, m in enumerate(seq):
        end = seq[i + 1].start() if i + 1 < len(seq) else len(text)
        body = text[m.start():end].strip()
        pieces.append((m.group(1), (lead + " " + body).strip() if lead and not numbered else body))
    return pieces


def parse(reg: str, html: str) -> list:
    soup = BeautifulSoup(html, "lxml")
    celex = SOURCES[reg]["celex"]
    url = HTML_URL.format(celex=celex)
    chapters = _chapter_titles(soup)
    chunks = []

    def add(kind, number, paragraph, title, text, anchor, chapter="", point=""):
        text = clean(text)
        if not text:
            return
        if kind == "article" and not point and len(text) > LIMIT:
            definitions = not paragraph and title.lower() == "definitions"
            pieces = split_points(text, numbered=definitions)
            if len(pieces) > 1:
                for label, body in pieces:
                    if definitions:
                        add(kind, number, label, title, body, anchor, chapter)
                    else:
                        add(kind, number, paragraph, title, body, anchor, chapter, point=label)
                return
        cid = f"{reg.replace(' ', '')}-{kind}-{number}" + (f"-{paragraph}" if paragraph else "") + (f"-{point}" if point else "")
        chunks.append({
            "id": cid, "regulation": reg, "kind": kind, "number": number, "paragraph": paragraph,
            "point": point, "title": title, "chapter": chapter, "text": text, "url": f"{url}#{anchor}",
            "refs": _refs(text, reg),
        })

    for div in soup.select('div.eli-subdivision[id^="rct_"]'):
        num = div["id"].split("_")[1]
        add("recital", num, "", "", div.get_text(" "), div["id"])

    for div in soup.select('div.eli-subdivision[id^="art_"]'):
        if "." in div["id"]:
            continue
        num = div["id"].split("_")[1]
        sti = div.find("p", class_="oj-sti-art")
        title = clean(sti.get_text(" ")) if sti else ""
        chapter = chapters.get(div["id"], "")
        paras = [d for d in div.find_all("div", recursive=False, id=re.compile(r"^\d{3}\.\d{3}$"))]
        if paras:
            for p in paras:
                pnum = str(int(p["id"].split(".")[1]))
                add("article", num, pnum, title, p.get_text(" "), div["id"], chapter)
        else:
            body = [c for c in div.children if getattr(c, "name", None) and "eli-title" not in (c.get("class") or [])
                    and "oj-ti-art" not in (c.get("class") or [])]
            add("article", num, "", title, " ".join(c.get_text(" ") for c in body), div["id"], chapter)

    for div in soup.select('div[id^="anx_"]'):
        if "." in div["id"]:
            continue
        heads = div.find_all("p", class_="oj-doc-ti", recursive=False)
        roman = clean(heads[0].get_text(" ")).replace("ANNEX", "").strip() if heads else div["id"][4:]
        title = clean(heads[1].get_text(" ")) if len(heads) > 1 else ""
        parts, current, point, section = [], [], "", ""
        for el in div.find_all(recursive=False):
            if el in heads:
                continue
            sec = re.match(r"Section ([A-Z])\b", clean(el.get_text(" "))) if el.name == "p" else None
            if sec and "oj-ti-grseq-1" in (el.get("class") or []):
                if current:
                    parts.append((point, current))
                current, section = [], sec.group(1)
                point = section
            first = el.find("td") if el.name == "table" else None
            label = clean(first.get_text(" ")) if first else ""
            if re.fullmatch(r"\d+\.", label):
                if current:
                    parts.append((point, current))
                current, point = [], (f"{section}.{label.rstrip('.')}" if section else label.rstrip("."))
            current.append(clean(el.get_text(" ")))
        if current:
            parts.append((point, current))
        for point, texts in parts:
            add("annex", roman, point, title, " ".join(texts), div["id"])
    return chunks


def build(offline: bool = False) -> dict:
    corpus = {"sources": {}, "chunks": []}
    for reg, meta in SOURCES.items():
        path = RAW / f"{meta['celex']}.html"
        if not offline:
            path = download(reg)
        chunks = parse(reg, path.read_text(encoding="utf-8"))
        corpus["chunks"].extend(chunks)
        corpus["sources"][reg] = {**meta, "url": HTML_URL.format(celex=meta["celex"]),
                                  "articles": len({c["number"] for c in chunks if c["kind"] == "article"}),
                                  "recitals": sum(1 for c in chunks if c["kind"] == "recital")}
    CORPUS.write_text(json.dumps(corpus, ensure_ascii=False, indent=0))
    return corpus


def fetch_texts(opener=urllib.request.urlopen) -> dict:
    """{provision id: text} as EUR-Lex serves it now, without touching the files in data/."""
    out = {}
    for reg, meta in SOURCES.items():
        req = urllib.request.Request(HTML_URL.format(celex=meta["celex"]), headers={"User-Agent": "lexrag-ingest/0.1"})
        with opener(req, timeout=60) as resp:
            body = resp.read(MAX_PAGE + 1)
        if len(body) > MAX_PAGE or b'class="eli-subdivision"' not in body:
            raise ConnectionError(f"{meta['celex']}: EUR-Lex returned an unexpected page")
        out.update({c["id"]: c["text"] for c in parse(reg, body.decode("utf-8"))})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lexrag.ingest")
    ap.add_argument("--offline", action="store_true", help="rebuild from data/raw without downloading")
    args = ap.parse_args(argv)
    corpus = build(offline=args.offline)
    for reg, s in corpus["sources"].items():
        print(f"{reg}: {s['articles']} articles, {s['recitals']} recitals")
    print(f"{len(corpus['chunks'])} chunks -> {CORPUS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
