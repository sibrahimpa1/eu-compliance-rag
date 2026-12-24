"""A redline as a Word document with real tracked changes, so the owner can accept it in the tool the
document lives in. A .docx is a zip of XML; the three parts Word needs are written here."""
from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape, quoteattr

from .redline import diff

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
         '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" '
         'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>')


def _t(text, tag="t"):
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text)     # not allowed in XML 1.0
    return f'<w:r><w:{tag} xml:space="preserve">{escape(text)}</w:{tag}></w:r>'


def _p(inner, bold=False):
    if bold:
        inner = inner.replace("<w:r>", "<w:r><w:rPr><w:b/></w:rPr>")
    return f"<w:p>{inner}</w:p>"


def tracked(doc, edit: dict, author: str, date: str) -> bytes:
    """The whole document, with the edited or inserted clause as tracked changes."""
    who = f"w:author={quoteattr(author)} w:date={quoteattr(date)}"
    n = [0]

    def mark(op, text):
        n[0] += 1
        return (f'<w:ins w:id="{n[0]}" {who}>{_t(text)}</w:ins>' if op == "ins" else
                f'<w:del w:id="{n[0]}" {who}>{_t(text, "delText")}</w:del>')
    paras, section, done = [_p(_t(doc.title), True)], None, False
    new = _p(mark("ins", edit["after"]))
    number = edit["clause"].rsplit("-", 2)[1]
    for c in doc.chunks:
        if c.number != section:
            if edit["kind"] == "insert" and section == number:
                paras.append(new)
                done = True
            section = c.number
            paras.append(_p(_t(f"{c.number}. {c.title}"), True))
        if edit["kind"] == "replace" and c.id == edit["clause"]:
            paras.append(_p("".join(_t(t + " ") if op == "same" else mark(op, t + " ") for op, t in diff(edit["before"], edit["after"]))))
        else:
            paras.append(_p(_t(c.text)))
    if edit["kind"] == "insert" and not done:
        if section != number:
            paras.append(_p(mark("ins", f"{number}. {edit['heading']}")))
        paras.append(new)
    body = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{"".join(paras)}</w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in (("[Content_Types].xml", TYPES), ("_rels/.rels", RELS), ("word/document.xml", body)):
            z.writestr(name, text)
    return buf.getvalue()
