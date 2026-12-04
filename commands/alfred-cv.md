---
description: Run ONLY CV tailoring — the master resume .docx with only its summary and experience bullets re-worded (same layout, title and page count), converted to PDF, then the fact gate that blocks invented claims, and a short email when a contact exists. Puts passing jobs on the review list. No cover letters, no other CV template, no sends.
disable-model-invocation: true
---

# /alfred-cv — tailored CV (from the master resume) + fact check

Run Alfred's scripts with `${ALFRED_HOME:-$HOME/.alfred}/.venv/bin/python` (fall back to `python3`); scripts live in
`${CLAUDE_PLUGIN_ROOT}/scripts/`. career-ops lives in `${ALFRED_HOME:-$HOME/.alfred}/vendor/career-ops`: run its `node` scripts from
there with `CAREER_OPS_ROOT=${ALFRED_HOME:-$HOME/.alfred}` exported, so it reads and writes Alfred's own files.

1. Needs `data/evaluation_output.json` and exactly one master resume `.docx` in `data/`.
   For one job: `/alfred:alfred-cv <report number>`.
2. Invoke `alfred:cv-tailor`. It builds every CV with `scripts/tailor_cv.py` from the master —
   never with career-ops's `pdf` mode or any other template.
3. Report per job: CV path, what changed (from `what_i_changed.md`), fact-check verdict
   (pass / warn / block with the claims), email drafted or not. Then point to
   `/alfred:alfred-approve`.
