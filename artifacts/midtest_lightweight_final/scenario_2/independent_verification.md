# Scenario 2 — Independent Verification (session operator)

Group: team-7e1015916a9c4a8c98b61cec2c0213f4 (fresh; teacher verbatim role prompts 4/4
content-verified). Model: real HKGAI. Evidence dir: this directory.

## Task 1 — news report on "AI on HKUST University Campuses"
Workflow wf_2a2d8c11327e490f9512f7c6677831f7: **COMPLETED**, wall 345.0s (5m45s),
5/5 nodes, 51 LLM calls est., 72 tool calls, 0 human approvals (2 auto audit rows),
0 clarifications, 3 nodes ended at 12-round budget with honest summaries.

Deliverables: `ai-hkust-ai-common-core-report.md` (web report) +
`ai-hkust-ai-common-core-channel-variants.md` (channel adaptations).

Verification:
- Story is REAL and current: HKUST mandatory six-credit AI Common Core from 2026/27
  intake. Core claim independently confirmed against the live primary source
  https://hkustprovost.hkust.edu.hk/haic-horizon ("six dedicated credits of AI and data
  literacy for every undergraduate, beginning in 2026–27") — same source family the
  agents fetched (tool audit shows real free_search/fetch calls, is_error=False).
- Article quality: audience framing (students AND faculty) as the teacher task asked;
  explicit correction of an overstated social-media claim; "What is still unclear"
  section flags an unresolved date discrepancy (29 Apr vs 14 Jul) and single-source
  figures — no overstatement.
- Grade: **PASS** (report + channel variants delivered; claims consistent with live
  sources; uncertainties honestly labeled).

## Task 2 — fact-check "AI-writing detectors can reliably determine…"
Workflow wf_47e262eb8e184ae691127a0bce4acf4f (SAME group → context inherited):
**COMPLETED**, wall 259.2s (4m19s), 4/4 nodes, 40 LLM est., 65 tool calls,
0 human approvals (3 auto), 0 clarifications, parallel_overlap 137.9s (two research
branches truly parallel), 1 budget-exhausted node.

Deliverable: `factcheck-ai-writing-detectors-article.md` (15.7 KB).

Verification:
- Verdict "mostly false" with an explicit 5-part operational definition of "reliably"
  — matches the teacher ask (conclusion + remaining uncertainty).
- Citations: 7 study references (Weber-Wulff/arXiv:2306.15666, Liang/Patterns
  arXiv:2304.02819 lineage) + 5 URLs; operator live-checked
  https://www.vanderbilt.edu/brightspace/2023-08-16/guidance-on-ai-detection-and-why-were-disabling-turnitins-ai-detector
  → live, content matches usage ("Vanderbilt has decided to disable Turnitin's AI
  detection tool"). Earlier lite-branch run also verified arXiv figures (61.22% FPR,
  91 TOEFL essays, 18/91) against the published study.
- Context inheritance: Task 1 files still present in the same workspace; Task 2 ran
  on the same group/memory DB without re-creating the team.
- Grade: **PASS**.

## Scenario 2 totals
Wall: T1 345.0s + T2 259.2s = 604.2s (10m04s) + group creation 27s.
HITL human interventions across both tasks: 0. Clarifications: 0. Retries: 0.
