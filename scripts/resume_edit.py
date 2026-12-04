"""Alfred · resume_edit — tailor the MASTER resume .docx by editing text only.

The format lock, enforced in code rather than by trust:

  * The master resume in data/ is the ONLY template. Its layout, fonts, colours,
    spacing, section order, header, title line, job titles, dates, skills and
    education are never changed — and nothing is ever rendered from another template.
  * Exactly two kinds of paragraph may get new text:
      - the summary paragraph(s)        (under SUMMARY / PROFILE / OBJECTIVE / ABOUT)
      - experience bullets              (list paragraphs under EXPERIENCE / PROJECTS)
    Any other index is refused with LockedParagraph.
  * An edited paragraph keeps its paragraph properties byte-for-byte and takes the
    formatting of its dominant run (the one holding the most text), so a bullet stays
    the same font, size and colour.
  * check(master, tailored) re-proves all of the above on the written file, and that
    the header still carries the required title ("Product Designer").

Public API:
    classify(docx_path)                      -> [{index, kind, editable, style, text}]
    apply_edits(master, {index: text}, out)  -> out        (raises LockedParagraph)
    check(master, tailored, required_title)  -> [problem, ...]   ([] means clean)
    header_name(docx_path)                   -> "Kishan Bhalani"

CLI:
    resume_edit.py classify <master.docx>
    resume_edit.py check <master.docx> <tailored.docx> [--title "Product Designer"]

Dependency: python-docx. No network.
"""

from __future__ import annotations

import copy
import json
import re
import sys
from typing import Dict, List, Optional

from docx import Document
from docx.oxml.ns import qn

DEFAULT_TITLE = "Product Designer"

_SUMMARY_HEADINGS = ("summary", "professional summary", "profile", "professional profile",
                     "objective", "career objective", "about", "about me", "career summary")
_EXPERIENCE_HEADINGS = ("experience", "work experience", "professional experience",
                        "employment", "employment history", "work history", "projects",
                        "selected projects", "freelance", "freelance work")
_OTHER_HEADINGS = ("education", "skills", "core competencies", "certifications", "languages",
                   "awards", "publications", "tools", "achievements", "interests", "references")
_BULLET_GLYPHS = ("•", "▪", "◦", "●", "", "-", "–", "*", "·")


class LockedParagraph(ValueError):
    """An edit named a paragraph the format lock does not allow to change."""


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _style_name(par) -> str:
    try:
        return (par.style.name or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def _has_numbering(par) -> bool:
    ppr = par._p.pPr
    if ppr is not None and ppr.numPr is not None:
        return True
    try:  # numbering inherited from the paragraph style
        sppr = par.style.element.pPr
        return sppr is not None and sppr.numPr is not None
    except Exception:  # noqa: BLE001
        return False


def _is_bullet(par) -> bool:
    text = _norm(par.text)
    return bool(text) and (_has_numbering(par) or "list" in _style_name(par)
                           or text[:1] in _BULLET_GLYPHS)


def _heading_key(par, first_text_seen: bool) -> Optional[str]:
    """The lower-cased heading text if `par` is a section heading, else None."""
    text = _norm(par.text)
    if not text or not first_text_seen:  # the very first line is always the name
        return None
    low = text.lower().rstrip(":")
    if re.match(r"heading\s*\d", _style_name(par)):
        return low
    if low in _SUMMARY_HEADINGS + _EXPERIENCE_HEADINGS + _OTHER_HEADINGS:
        return low
    if text.isupper() and len(text) < 40 and not _is_bullet(par):
        return low
    return None


def classify(docx_path: str) -> List[Dict[str, object]]:
    """Every body paragraph with its kind and whether the format lock lets it change.

    kind: header | heading | summary | bullet | role | other | blank
    Only `summary` and `bullet` (inside an experience/projects section) are editable.
    """
    doc = Document(docx_path)
    out: List[Dict[str, object]] = []
    section: Optional[str] = None      # None until the first heading → header block
    first_text_seen = False
    for i, par in enumerate(doc.paragraphs):
        text = _norm(par.text)
        head = _heading_key(par, first_text_seen)
        if text:
            first_text_seen = True
        if head is not None:
            section = head
            kind = "heading"
        elif not text:
            kind = "blank"
        elif section is None:
            kind = "header"
        elif section in _SUMMARY_HEADINGS:
            kind = "summary"
        elif section in _EXPERIENCE_HEADINGS:
            kind = "bullet" if _is_bullet(par) else "role"
        else:
            kind = "other"
        editable = kind in ("summary", "bullet") and not _has_link_or_field(par)
        out.append({"index": i, "kind": kind, "editable": editable,
                    "style": _style_name(par), "text": text})
    return out


def _has_link_or_field(par) -> bool:
    p = par._p
    return bool(p.findall(qn("w:hyperlink")) or p.findall(qn("w:fldSimple"))
                or p.findall(".//" + qn("w:fldChar")) or p.findall(".//" + qn("w:drawing")))


def header_name(docx_path: str) -> str:
    """The candidate's name: the first non-empty paragraph of the master."""
    for row in classify(docx_path):
        if row["text"]:
            return str(row["text"])
    return ""


# ---------------------------------------------------------------------------
# Editing
# ---------------------------------------------------------------------------

def _set_text_keeping_format(par, new_text: str) -> None:
    """Put `new_text` in the paragraph's dominant run and drop the other runs.

    The paragraph's own <w:pPr> (spacing, indent, numbering, alignment) is untouched.
    The dominant run — the one with the most characters — keeps its <w:rPr>, so the
    text stays in the font, size and colour that most of the line already used. A
    leading glyph bullet typed as text ("• ") is kept as typed.
    """
    runs = [r for r in par.runs]
    if not runs:
        raise LockedParagraph("paragraph has no text runs to edit")
    glyph = ""
    old = _norm(par.text)
    if old[:1] in _BULLET_GLYPHS and not _has_numbering(par):
        m = re.match(r"^\s*([" + re.escape("".join(_BULLET_GLYPHS)) + r"]\s*)", par.text)
        glyph = m.group(1) if m else ""
        new_text = re.sub(r"^\s*[" + re.escape("".join(_BULLET_GLYPHS)) + r"]\s*", "", new_text)
    dominant = max(runs, key=lambda r: len(r.text or ""))
    keep = copy.deepcopy(dominant._r)
    for r in runs:
        r._r.getparent().remove(r._r)
    # rebuild one run with the dominant formatting and the new text
    for child in list(keep):
        if child.tag != qn("w:rPr"):
            keep.remove(child)
    par._p.append(keep)
    par.runs[-1].text = glyph + new_text


def apply_edits(master_path: str, edits: Dict[int, str], out_path: str) -> str:
    """Write a tailored copy of `master_path` with ONLY the named paragraphs re-worded.

    `edits` maps paragraph index -> new text. Every index must be an editable summary
    or experience-bullet paragraph (see classify); anything else raises LockedParagraph
    and nothing is written. The master file itself is never modified.
    """
    rows = classify(master_path)
    problems = []
    for idx, text in edits.items():
        if not isinstance(idx, int) or idx < 0 or idx >= len(rows):
            problems.append(f"paragraph {idx}: no such paragraph")
            continue
        row = rows[idx]
        if not row["editable"]:
            problems.append(f"paragraph {idx} is {row['kind']} — locked: {row['text'][:70]!r}")
        if not _norm(text):
            problems.append(f"paragraph {idx}: new text is empty")
        if "\n" in text:
            problems.append(f"paragraph {idx}: new text has a line break")
    if problems:
        raise LockedParagraph("; ".join(problems))
    doc = Document(master_path)
    for idx, text in edits.items():
        _set_text_keeping_format(doc.paragraphs[idx], _norm(text))
    doc.save(out_path)
    return out_path


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

def _ppr_xml(par) -> bytes:
    from lxml import etree
    ppr = par._p.pPr
    return etree.tostring(ppr) if ppr is not None else b""


def _part_text(doc) -> List[str]:
    out = []
    for s in doc.sections:
        for part in (s.header, s.footer):
            out.append(" | ".join(_norm(p.text) for p in part.paragraphs))
    return out


def check(master_path: str, tailored_path: str,
          required_title: Optional[str] = DEFAULT_TITLE) -> List[str]:
    """Problems that would make the tailored file anything but the master with re-worded
    summary/bullets. An empty list means the format lock held."""
    problems: List[str] = []
    m_doc, t_doc = Document(master_path), Document(tailored_path)
    rows = classify(master_path)
    mp, tp = m_doc.paragraphs, t_doc.paragraphs
    if len(mp) != len(tp):
        return [f"paragraph count changed: master {len(mp)}, tailored {len(tp)}"]
    for row, a, b in zip(rows, mp, tp):
        i = row["index"]
        if _style_name(a) != _style_name(b):
            problems.append(f"paragraph {i}: style changed ({_style_name(a)} → {_style_name(b)})")
        if _ppr_xml(a) != _ppr_xml(b):
            problems.append(f"paragraph {i}: spacing/indent/numbering changed")
        if not row["editable"] and _norm(a.text) != _norm(b.text):
            problems.append(f"paragraph {i} ({row['kind']}) is locked but its text changed: "
                            f"{_norm(a.text)[:60]!r} → {_norm(b.text)[:60]!r}")
    if len(m_doc.tables) != len(t_doc.tables):
        problems.append("table count changed")
    else:
        for n, (ta, tb) in enumerate(zip(m_doc.tables, t_doc.tables)):
            if [c.text for r in ta.rows for c in r.cells] != [c.text for r in tb.rows for c in r.cells]:
                problems.append(f"table {n} changed (tables are locked)")
    if len(m_doc.inline_shapes) != len(t_doc.inline_shapes):
        problems.append("images changed")
    if _part_text(m_doc) != _part_text(t_doc):
        problems.append("page header/footer changed")
    if required_title:
        header = " ".join(str(r["text"]) for r in rows if r["kind"] == "header")
        if required_title.lower() not in header.lower():
            problems.append(f"the resume header does not say {required_title!r} "
                            f"(header: {header[:120]!r}) — fix the master resume, not the copy")
    return problems


def changes(master_path: str, tailored_path: str) -> List[Dict[str, object]]:
    """[{index, kind, before, after}] for every paragraph whose text differs."""
    rows = classify(master_path)
    tp = Document(tailored_path).paragraphs
    out = []
    for row, b in zip(rows, tp):
        if _norm(b.text) != row["text"]:
            out.append({"index": row["index"], "kind": row["kind"],
                        "before": row["text"], "after": _norm(b.text)})
    return out


def _cli(argv: List[str]) -> int:
    if len(argv) >= 2 and argv[0] == "classify":
        print(json.dumps(classify(argv[1]), indent=2, ensure_ascii=False))
        return 0
    if len(argv) >= 3 and argv[0] == "check":
        title = argv[argv.index("--title") + 1] if "--title" in argv else DEFAULT_TITLE
        problems = check(argv[1], argv[2], title)
        print(json.dumps({"ok": not problems, "problems": problems}, indent=2, ensure_ascii=False))
        return 0 if not problems else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli(sys.argv[1:]))
