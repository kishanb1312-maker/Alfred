"""Alfred · tailor_cv DRY-RUN (OFFLINE) — the master-resume format lock.

Builds a FAKE master resume .docx shaped like a real one (name, title line, contact,
SUMMARY, SKILLS, EXPERIENCE with role lines + bullets, EDUCATION) and proves:
  1. only the summary and experience bullets are editable; the name, title, contact,
     headings, role lines, skills and education are locked,
  2. an edit to a locked paragraph is refused and nothing is written,
  3. a clean edit keeps every style, spacing and run font; check() finds nothing,
  4. check() catches a changed title, a changed heading and a missing required title,
  5. the file is named <Name>_Resume — no tracker numbers, no company slug,
  6. with LibreOffice: a real PDF, same page count as the master, what_i_changed.md;
     an edit that spills onto an extra page is refused.
No network; the fact gate is skipped (it has its own self-test).
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["ALFRED_HOME"] = tempfile.mkdtemp(prefix="alfred_tailor_")

import resume_edit  # noqa: E402
import tailor_cv  # noqa: E402

FAILS = []


def check(ok: bool, label: str) -> None:
    print(f"  {'✅' if ok else '❌'} {label}")
    if not ok:
        FAILS.append(label)


def build(path: str, title: str = "Product Designer | UI/UX Designer") -> None:
    import docx
    from docx.shared import Pt, RGBColor
    d = docx.Document()

    def para(text, bold=False, italic=False, size=10.5, style=None):
        p = d.add_paragraph(style=style)
        r = p.add_run(text)
        r.bold, r.italic, r.font.size = bold, italic, Pt(size)
        r.font.name = "Lato"
        r.font.color.rgb = RGBColor(0x22, 0x22, 0x22)
        return p

    para("Asha Rao", bold=True, size=20)                                  # 0 header
    para(title, bold=True, size=11)                                       # 1 header (title)
    para("Pune, India • +91 00000 00000 • asha@example.com", size=9)      # 2 header
    para("SUMMARY", bold=True, size=11)                                   # 3 heading
    para("Product designer with 4+ years designing web and mobile apps.")  # 4 summary
    para("SKILLS", bold=True, size=11)                                    # 5 heading
    para("Design & Tools: Figma, Framer, Prototyping")                    # 6 other
    para("EXPERIENCE", bold=True, size=11)                                # 7 heading
    para("Product Designer — Fakeco Studios    May 2022 – Present", bold=True)  # 8 role
    para("A fake product studio", italic=True)                            # 9 role
    para("Redesigned the checkout flow from usability testing.", style="List Bullet")  # 10
    para("Built a design system for 90+ components.", style="List Bullet")            # 11
    para("EDUCATION", bold=True, size=11)                                 # 12 heading
    para("Graphic Design — Fake Institute")                               # 13 other
    d.save(path)


def main() -> int:
    print("Alfred · tailor_cv — DRY RUN (offline, fake resume)")
    print("-" * 60)
    tmp = tempfile.mkdtemp(prefix="alfred_tailor_case_")
    master = os.path.join(tmp, "master.docx")
    build(master)
    master_bytes = open(master, "rb").read()

    # 1. classification
    rows = {r["index"]: r for r in resume_edit.classify(master)}
    editable = sorted(i for i, r in rows.items() if r["editable"])
    check(editable == [4, 10, 11], f"only summary + experience bullets editable (got {editable})")
    check([rows[i]["kind"] for i in (0, 1, 2)] == ["header"] * 3, "name, title, contact = header")
    check(rows[8]["kind"] == "role" and rows[6]["kind"] == "other" and rows[13]["kind"] == "other",
          "role line, skills, education are locked")

    # 2. locked edits refused, nothing written
    out = os.path.join(tmp, "out.docx")
    for idx, what in ((1, "title"), (0, "name"), (8, "role line"), (6, "skills"), (3, "heading")):
        try:
            resume_edit.apply_edits(master, {idx: "UX Designer"}, out)
            check(False, f"editing the {what} is refused")
        except resume_edit.LockedParagraph:
            check(not os.path.exists(out), f"editing the {what} is refused, nothing written")

    # 3. clean edit
    resume_edit.apply_edits(master, {
        4: "Product designer with 4+ years designing checkout and booking flows for web and mobile.",
        10: "Redesigned the multi-step checkout flow from usability testing.",
    }, out)
    check(open(master, "rb").read() == master_bytes, "master file untouched")
    check(resume_edit.check(master, out) == [], "format lock holds after a clean edit")
    import docx
    a, b = docx.Document(master).paragraphs, docx.Document(out).paragraphs
    fa, fb = a[10].runs[0].font, b[10].runs[0].font
    check((fa.name, fa.size, fa.color.rgb) == (fb.name, fb.size, fb.color.rgb),
          "edited bullet keeps its font, size and colour")
    check(b[1].text == "Product Designer | UI/UX Designer", "title line unchanged")
    ch = resume_edit.changes(master, out)
    check([c["index"] for c in ch] == [4, 10], "changes() lists exactly the two edits")

    # 4. tampering is caught
    t = docx.Document(out)
    t.paragraphs[1].runs[0].text = "UX Designer"
    t.paragraphs[7].runs[0].text = "WORK HISTORY"
    bad = os.path.join(tmp, "bad.docx")
    t.save(bad)
    probs = resume_edit.check(master, bad)
    check(any("paragraph 1" in p for p in probs), "changed title is caught")
    check(any("paragraph 7" in p for p in probs), "changed heading is caught")
    ux_master = os.path.join(tmp, "ux.docx")
    build(ux_master, title="UX Designer")
    check(any("Product Designer" in p for p in resume_edit.check(ux_master, ux_master)),
          "a header without 'Product Designer' is refused")

    # 5. file name
    check(tailor_cv.file_stem(master) == "Asha_Rao_Resume", "file named Asha_Rao_Resume")

    # 6. end to end (needs LibreOffice)
    import docx_to_pdf
    if not docx_to_pdf.is_available():
        print("  •  LibreOffice not installed — PDF steps skipped")
    else:
        job = os.path.join(tmp, "job")
        res = tailor_cv.tailor(job, {4: "Product designer with 4+ years designing web and "
                                        "mobile apps end to end."},
                               master=master, company="Fakeco", run_fact_gate=False)
        check(res["exit"] == 0 and res["cv_pdf"] and os.path.exists(res["cv_pdf"]),
              f"PDF written ({os.path.basename(res['cv_pdf'] or '-')})")
        check(os.path.basename(res["cv_pdf"] or "") == "Asha_Rao_Resume.pdf",
              "PDF named Asha_Rao_Resume.pdf")
        check(res.get("pages") == 1, "same page count as the master (1)")
        note = open(os.path.join(job, "what_i_changed.md"), encoding="utf-8").read()
        check("Before:" in note and "After:" in note, "what_i_changed.md written")
        long = tailor_cv.tailor(os.path.join(tmp, "long"),
                                {4: "Product designer. " + "Designed many flows end to end. " * 260},
                                master=master, run_fact_gate=False)
        check(long["exit"] == 4 and any("page" in p for p in long["problems"]),
              "an edit that spills onto another page is refused")

    print("-" * 60)
    print(f"RESULT: {'PASS ✅' if not FAILS else 'FAIL ❌'}"
          + (f" — {len(FAILS)} failed" if FAILS else " — master resume only, text edits only."))
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
