#!/usr/bin/env python3
"""Forensics: map budget-exhausted agent tasks to node kind/role from acceptance evidence."""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
base = ROOT / "artifacts" / "midtest_lightweight_final"
conn = sqlite3.connect((ROOT / "data" / "orchestration.sqlite").as_uri() + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
total_ex = 0
kinds = {}
for mf in sorted(base.glob("scenario_*/task*_metrics.json")):
    m = json.loads(mf.read_text())
    wf = m["workflow_id"]
    nodes = {r["node_id"]: dict(r) for r in conn.execute(
        "SELECT node_id, plan_key, kind, assigned_agent FROM workflow_nodes WHERE workflow_id=?",
        (wf,))}
    print(f"== {mf.parent.name}/{mf.name} wf={wf[:14]} wall={m.get('wall_s')}s")
    for tid, c in m.get("agent_tasks", {}).items():
        nid = tid.split(":")[1]
        n = nodes.get(nid, {})
        kind = n.get("kind")
        role = str(n.get("assigned_agent", "")).split(":")[-1]
        rounds = c.get("llm")
        tools = c.get("tools")
        if c.get("budget_exhausted"):
            total_ex += 1
            kinds.setdefault(kind, [0, 0])
            kinds[kind][0] += 1
            print(f"   EXHAUSTED node={n.get('plan_key')} kind={kind} role={role} "
                  f"rounds={rounds} tools={tools} dup_blocked={c.get('dup_blocked')}")
        else:
            kinds.setdefault(kind, [0, 0])
            print(f"   ok        node={n.get('plan_key')} kind={kind} role={role} "
                  f"rounds={rounds} tools={tools}")
print("TOTAL EXHAUSTED:", total_ex)
print("per-kind exhausted/total:", {k: f"{v[0]}" for k, v in kinds.items()})
