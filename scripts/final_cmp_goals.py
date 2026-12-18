#!/usr/bin/env python3
"""Compare fresh ZIP-extract goal texts with repo RUN2 goal files (verbatim check)."""
import re
import sys
from pathlib import Path

ZIP = Path("/mnt/d/5202nlp课程project/work/midtest_final/zip_extract")
REPO = Path("/home/alan/projects/multi-agent-system/artifacts/mid_test_run2")
SCEN = {
    "1": "scenario_1_software_engineering 2",
    "2": "scenario_2_newsroom 2",
    "3": "scenario_3_securities_fund 2",
}

ok = True
goals = {}
for s, d in SCEN.items():
    for t, f in (("1", "02_task_1.md"), ("2", "03_task_2.md")):
        md = (ZIP / d / f).read_text(encoding="utf-8")
        m = re.search(r"```text\n(.*?)```", md, re.S)
        if not m:
            print(f"S{s}T{t}: no text block in ZIP md")
            ok = False
            continue
        zip_goal = m.group(1).strip()
        goals[f"S{s}T{t}"] = zip_goal
        cands = [
            REPO / f"scenario_{s}" / f"task{t}_goal.txt",
            REPO / f"scenario_{s}" / "attempt1_budget_gap" / f"task{t}_goal.txt",
            REPO / f"scenario_{s}" / "attempt1_llm_timeout_fail" / f"task{t}_goal.txt",
        ]
        found = next((c for c in cands if c.exists()), None)
        if found is None:
            print(f"S{s}T{t}: repo goal file absent (will write fresh) zip={len(zip_goal)}ch")
            continue
        repo_goal = found.read_text(encoding="utf-8").strip()
        same = repo_goal == zip_goal
        ok &= same
        print(f"S{s}T{t}: {'MATCH' if same else 'DIFFER'} (zip {len(zip_goal)}ch, repo {len(repo_goal)}ch)")

# Write canonical verbatim goals for the final run (from the fresh extract only)
out = REPO.parent / "midtest_lightweight_final"
for s in SCEN:
    d = out / f"scenario_{s}"
    d.mkdir(parents=True, exist_ok=True)
    for t in ("1", "2"):
        key = f"S{s}T{t}"
        if key in goals:
            (d / f"task{t}_goal.txt").write_text(goals[key] + "\n", encoding="utf-8")
print(f"canonical goals written under {out}")
sys.exit(0 if ok else 1)
