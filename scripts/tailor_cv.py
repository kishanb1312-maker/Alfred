#!/usr/bin/env python3
"""Alfred · tailor_cv — one job's CV, made from the MASTER resume .docx and nothing else.

    tailor_cv.py --out-dir output/<job-folder> --edits edits.json [--master data/x.docx]

`edits.json` maps paragraph index -> new text, for summary and experience-bullet
paragraphs only (see `resume_edit.py classify <master>` for the indices):

    {"4": "Product Designer with 4+ years ...", "12": "Led the end-to-end redesign ..."}

Steps, each one a hard stop on failure (exit code in brackets):
  1. find the master resume (exactly one .docx in data/, or --master)      [2]
  2. write <Name>_Resume.docx with only those paragraphs re-worded           [3 locked]
  3. re-check the format lock on the written file + the title line            [4]
  4. convert to PDF with LibreOffice; same page count as the master           [4, 5 no LibreOffice]
  5. fact gate (career-ops verify-cv-facts) on the tailored text vs cv.md     [verdict]
  6. what_i_changed.md — every edit, before → after

Prints one JSON object: cv_pdf, cv_docx, cv_text, fact_check, fact_warnings, changes,
problems. Never edits the master; never renders any other template.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import sys
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths  # noqa: E402
import resume_edit  # noqa: E402


def find_master(explicit: Optional[str] = None) -> str:
    if explicit:
        if not os.path.isfile(explicit):
            raise FileNotFoundError(f"master resume not found: {explicit}")
        return explicit
    found = [p for p in sorted(glob.glob(paths.resume_glob()))
             if not os.path.basename(p).startswith("~$")]
    if not found:
        raise FileNotFoundError(f"no master resume .docx in {paths.data_dir()} "
                                "(put your master resume there — it is the only CV template)")
    if len(found) > 1:
        raise FileNotFoundError("more than one .docx in data/ — keep only the master resume "
                                f"there, or pass --master: {', '.join(map(os.path.basename, found))}")
    return found[0]


def required_title() -> str:
    """config/search.yaml → cv.title, default 'Product Designer'."""
    try:
        import yaml
        with open(paths.search_config(), encoding="utf-8") as fh:
            cfg = yaml.safe_load(fh) or {}
        title = ((cfg.get("cv") or {}).get("title") or "").strip()
        return title or resume_edit.DEFAULT_TITLE
    except Exception:  # noqa: BLE001
        return resume_edit.DEFAULT_TITLE


def file_stem(master: str) -> str:
    name = resume_edit.header_name(master) or "Resume"
    name = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")
    return f"{name}_Resume"


def _master_pdf(master: str, convert) -> str:
    """The master rendered once (cached by mtime) — the page-count yardstick."""
    cache = os.path.join(paths.output_dir(), ".master")
    os.makedirs(cache, exist_ok=True)
    stem = os.path.splitext(os.path.basename(master))[0]
    pdf = os.path.join(cache, stem + ".pdf")
    if not os.path.exists(pdf) or os.path.getmtime(pdf) < os.path.getmtime(master):
        src = os.path.join(cache, os.path.basename(master))
        shutil.copy2(master, src)
        pdf = convert(src, cache)
    return pdf


def _what_i_changed(path: str, company: str, changed: List[Dict[str, Any]]) -> None:
    lines = [f"# What I changed — {company or 'this job'}", "",
             "Made from the master resume. Layout, title, headings, job titles, dates, skills "
             "and education are untouched; only the paragraphs below were re-worded.", ""]
    if not changed:
        lines.append("_No text changes — this is the master resume as is._")
    for c in changed:
        lines += [f"## Paragraph {c['index']} ({c['kind']})", "",
                  f"- **Before:** {c['before']}", f"- **After:** {c['after']}", ""]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines).rstrip() + "\n")


def tailor(out_dir: str, edits: Dict[int, str], master: Optional[str] = None,
           company: str = "", title: Optional[str] = None,
           run_fact_gate: bool = True) -> Dict[str, Any]:
    import cv_from_docx
    import docx_to_pdf

    result: Dict[str, Any] = {"cv_pdf": None, "cv_docx": None, "cv_text": None,
                              "fact_check": None, "fact_warnings": [], "changes": [],
                              "problems": [], "exit": 0}
    master = find_master(master)
    title = title or required_title()
    os.makedirs(out_dir, exist_ok=True)
    stem = file_stem(master)
    out_docx = os.path.join(out_dir, stem + ".docx")
    result["master"] = master

    try:
        resume_edit.apply_edits(master, edits, out_docx)
    except resume_edit.LockedParagraph as exc:
        result.update(problems=[str(exc)], exit=3)
        return result
    result["cv_docx"] = out_docx

    problems = resume_edit.check(master, out_docx, title)
    result["changes"] = resume_edit.changes(master, out_docx)
    if problems:
        result.update(problems=problems, exit=4)
        return result

    try:
        pdf = docx_to_pdf.convert(out_docx, out_dir)
        m_pages = docx_to_pdf.page_count(_master_pdf(master, docx_to_pdf.convert))
    except docx_to_pdf.LibreOfficeNotFound as exc:
        result.update(problems=[str(exc).splitlines()[0]], exit=5)
        return result
    t_pages = docx_to_pdf.page_count(pdf)
    result["cv_pdf"], result["pages"] = pdf, t_pages
    if m_pages and t_pages and t_pages != m_pages:
        result.update(problems=[f"the tailored CV is {t_pages} page(s), the master is {m_pages} "
                                "— shorten the re-worded text"], exit=4)
        return result

    text_path = os.path.join(out_dir, "cv_text.md")
    with open(text_path, "w", encoding="utf-8") as fh:
        fh.write(cv_from_docx.convert(out_docx))
    result["cv_text"] = text_path

    if run_fact_gate:
        import careerops_bridge as cob
        reason = cob.unavailable_reason()
        if reason:
            result["fact_check"] = "unavailable"
            result["fact_warnings"] = [reason]
        else:
            verdict = cob.verify_facts(text_path, [paths.cv_md()])
            result["fact_check"] = verdict.get("verdict")
            notes: List[Any] = []
            for key in ("invented", "forbidden", "unsupportedFacts", "advisoryFacts",
                        "warnings", "errors"):
                notes += [f"{key}: {n}" for n in (verdict.get(key) or [])]
            result["fact_warnings"] = notes

    _what_i_changed(os.path.join(out_dir, "what_i_changed.md"), company, result["changes"])
    return result


def _load_edits(path: str) -> Dict[int, str]:
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    if isinstance(raw, dict) and "edits" in raw:
        raw = raw["edits"]
    if isinstance(raw, list):
        return {int(e["index"]): str(e["text"]) for e in raw}
    return {int(k): str(v) for k, v in raw.items()}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--edits", required=True, help="JSON {paragraph index: new text}")
    ap.add_argument("--master", help="master resume .docx (default: the one in data/)")
    ap.add_argument("--company", default="")
    ap.add_argument("--title", help="title the header must carry (default: cv.title or "
                                    "'Product Designer')")
    ap.add_argument("--no-fact-gate", action="store_true", help="tests only")
    a = ap.parse_args(argv)
    try:
        res = tailor(a.out_dir, _load_edits(a.edits), a.master, a.company, a.title,
                     run_fact_gate=not a.no_fact_gate)
    except FileNotFoundError as exc:
        print(json.dumps({"problems": [str(exc)], "exit": 2}, indent=2))
        return 2
    print(json.dumps({k: v for k, v in res.items() if k != "exit"}, indent=2, ensure_ascii=False))
    return int(res["exit"])


if __name__ == "__main__":
    raise SystemExit(main())
