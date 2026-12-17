#!/usr/bin/env python3
"""Mid_Test FINAL (lite acceptance) per-task timing/metrics extractor.

Reads ONLY persisted state (orchestration DB, group memory DB, driver log) —
never modifies anything. Produces a per-task JSON and appends one CSV row to
the consolidated performance CSV.

Time decomposition (second granularity, estimates labelled est.):
- wall_s            : workflow created_at -> finished_at (orch DB)
- plan_s            : workflow created_at -> plan_validated event
- model_wait_est_s  : sum of gaps ENDING at each LLM-completion marker
                      (llm_tool_requests / task_completed / tool_budget_exhausted
                      / no_progress_stop) inside each agent task
- tool_time_est_s   : sum of gaps llm_tool_requests -> first following tool_result
- sched_overhead_s  : sum over nodes of (agent task_started - coordinator
                      node_dispatched), clamped >= 0
- agent_exec_s      : sum of node durations (dispatch->complete, incl. model+tools)
- parallel_overlap_s: wall time saved by concurrently running nodes
- human_wait_s      : clarification wait (created->answered) + HITL approval wait
                      (created->decided) for rows of this workflow

Usage:
  python scripts/final_metrics.py --scenario 1 --task 1 --wf wf_xxx \
      --memdb mcp_workspace/sandboxes/<gid>/agent_memory.sqlite \
      --driver-log artifacts/midtest_lightweight_final/scenario_1/task1_driver.log \
      --out artifacts/midtest_lightweight_final/scenario_1/task1_metrics.json \
      --csv artifacts/midtest_lightweight_final/performance.csv
"""
import argparse
import csv
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORCH = ROOT / "data" / "orchestration.sqlite"

CSV_FIELDS = [
    "scenario", "task", "workflow_id", "status", "start_ts", "end_ts", "wall_s",
    "nodes_total", "nodes_completed", "agents_used", "a2a_calls", "retries",
    "plan_s", "plan_attempts", "llm_calls_est", "model_wait_est_s",
    "tool_calls", "tool_time_est_s", "sched_overhead_s", "agent_exec_s",
    "parallel_overlap_s", "human_wait_s", "approvals_human", "approvals_auto",
    "clarifications", "budget_exhausted_nodes", "dup_blocked", "batch_replays",
    "group_create_s",
]


def ts(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = str(raw).strip().replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        m = re.match(r"(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})", s)
        if not m:
            return None
        d = datetime.fromisoformat(m.group(1))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def rows(conn, sql, params=()):
    conn.row_factory = sqlite3.Row
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--wf", required=True)
    ap.add_argument("--memdb", required=True)
    ap.add_argument("--driver-log", default="")
    ap.add_argument("--group-create-s", type=float, default=0.0,
                    help="team plan+provision wall seconds (recorded separately)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--csv", required=True)
    args = ap.parse_args()

    out = {"scenario": args.scenario, "task": args.task, "workflow_id": args.wf,
           "group_create_s": args.group_create_s}

    oconn = sqlite3.connect(str(ORCH), timeout=10)
    wf = rows(oconn, "SELECT * FROM workflows WHERE workflow_id=?", (args.wf,))
    if not wf:
        print(f"FATAL: workflow {args.wf} not in orch DB")
        return 2
    wf = wf[0]
    metrics = json.loads(wf.get("metrics_json") or "{}")
    start, end = ts(wf["created_at"]), ts(wf["finished_at"])
    out["status"] = wf["status"]
    out["start_ts"] = wf["created_at"]
    out["end_ts"] = wf["finished_at"]
    out["wall_s"] = round((end - start).total_seconds(), 1) if start and end else None
    out["metrics_db"] = metrics
    out["error"] = wf.get("error")

    nodes = rows(oconn, "SELECT * FROM workflow_nodes WHERE workflow_id=? ORDER BY created_at",
                 (args.wf,))
    out["nodes"] = [{
        "plan_key": n["plan_key"], "agent": n["assigned_agent"], "status": n["status"],
        "kind": n["kind"], "started_at": n["started_at"], "finished_at": n["finished_at"],
        "duration_s": (round((ts(n["finished_at"]) - ts(n["started_at"])).total_seconds(), 1)
                       if ts(n["started_at"]) and ts(n["finished_at"]) else None),
        "dispatches": (json.loads(n["metadata_json"] or "{}").get("dispatches")),
        "retries": (json.loads(n["metadata_json"] or "{}").get("retries", 0)),
    } for n in nodes]
    out["nodes_total"] = len(nodes)
    out["nodes_completed"] = sum(1 for n in nodes if n["status"] == "completed")
    out["agents_used"] = sorted({n["assigned_agent"] for n in nodes})

    evs = rows(oconn, "SELECT * FROM node_events WHERE workflow_id=? ORDER BY id", (args.wf,))
    out["event_type_counts"] = {}
    for e in evs:
        out["event_type_counts"][e["event_type"]] = \
            out["event_type_counts"].get(e["event_type"], 0) + 1
    plan_ev = next((e for e in evs if e["event_type"] == "plan_validated"), None)
    if plan_ev and start:
        out["plan_s"] = round((ts(plan_ev["created_at"]) - start).total_seconds(), 1)
        try:
            out["plan_attempts"] = len(json.loads(plan_ev["payload_json"]).get("attempts", []))
        except (ValueError, TypeError):
            out["plan_attempts"] = None
    out["a2a_calls"] = metrics.get("a2a_calls")
    out["retries"] = metrics.get("retries")

    # scheduler overhead + parallel overlap from coordinator events
    disp = {}   # node_id -> [dispatch timestamps]
    comp = {}   # node_id -> completion timestamp
    for e in evs:
        p = json.loads(e["payload_json"] or "{}")
        nid = p.get("node_id") or e.get("node_id")
        if e["event_type"] == "node_dispatched" and nid:
            disp.setdefault(nid, []).append(ts(e["created_at"]))
        if e["event_type"] == "node_completed" and nid:
            comp[nid] = ts(e["created_at"])
    intervals = []
    for nid, t0s in disp.items():
        t1 = comp.get(nid)
        if t0s and t1:
            intervals.append((min(t0s), t1))
    union = 0.0
    if intervals:
        intervals.sort()
        cur_s, cur_e = intervals[0]
        for s0, e0 in intervals[1:]:
            if s0 <= cur_e:
                cur_e = max(cur_e, e0)
            else:
                union += (cur_e - cur_s).total_seconds()
                cur_s, cur_e = s0, e0
        union += (cur_e - cur_s).total_seconds()
    busy = sum((e0 - s0).total_seconds() for s0, e0 in intervals)
    out["agent_exec_s"] = round(busy, 1)
    out["parallel_overlap_s"] = round(busy - union, 1)

    # approvals / clarifications (orch DB)
    aps = rows(oconn, "SELECT * FROM approvals WHERE workflow_id=?", (args.wf,))
    human = [a for a in aps if a["status"] not in ("auto_approved",)]
    auto = [a for a in aps if a["status"] == "auto_approved"]
    out["approvals_human"] = len(human)
    out["approvals_auto"] = len(auto)
    out["approvals_human_detail"] = [{
        "tool_id": a["tool_id"], "status": a["status"], "decision": a["decision"],
        "created_at": a["created_at"], "decided_at": a["decided_at"]} for a in human]
    wait = 0.0
    for a in human:
        c, d = ts(a["created_at"]), ts(a["decided_at"] or a["consumed_at"])
        if c and d:
            wait += max(0.0, (d - c).total_seconds())
    cls = rows(oconn, "SELECT * FROM clarifications WHERE workflow_id=?", (args.wf,))
    out["clarifications"] = len(cls)
    out["clarifications_detail"] = [{
        "question": c["question"][:300], "status": c["status"],
        "created_at": c["created_at"], "answered_at": c["answered_at"],
        "answer_chars": len(c["answer"] or "")} for c in cls]
    for c in cls:
        a, b = ts(c["created_at"]), ts(c["answered_at"])
        if a and b:
            wait += max(0.0, (b - a).total_seconds())
    out["human_wait_s"] = round(wait, 1)
    oconn.close()

    # agent-side memory DB: LLM wait / tool time / counters
    mconn = sqlite3.connect(args.memdb, timeout=10)
    like = args.wf + ":%"
    tasks = rows(mconn, "SELECT agent_id, task_id, status, executed_json FROM tasks "
                        "WHERE task_id LIKE ?", (like,))
    ev = rows(mconn, "SELECT task_id, event_type, created_at, payload_json FROM task_events "
                     "WHERE task_id LIKE ? ORDER BY task_id, id", (like,))
    mconn.close()
    by_task: dict[str, list] = {}
    for e in ev:
        by_task.setdefault(e["task_id"], []).append(e)
    llm_markers = {"llm_tool_requests", "task_completed", "tool_budget_exhausted",
                   "no_progress_stop"}
    model_wait = tool_time = 0.0
    llm_calls = tool_calls = dup = replays = budget_hits = noprogress = 0
    per_task = {}
    first_started: dict[str, datetime] = {}
    for tid, evs2 in by_task.items():
        prev = None
        round_open = None
        t_llm = t_tool = 0.0
        c = {"llm": 0, "tools": 0, "dup_blocked": 0, "batch_replay": 0,
             "budget_exhausted": 0, "no_progress": 0, "compacted": 0,
             "started": None, "ended": None}
        for e in evs2:
            t = ts(e["created_at"])
            et = e["event_type"]
            if et == "task_started":
                c["started"] = e["created_at"]
                first_started[tid] = t
            if et in llm_markers:
                c["llm"] += 1
                if prev and t:
                    gap = (t - prev).total_seconds()
                    if 0 <= gap <= 600:
                        t_llm += gap
                if round_open and t:
                    g2 = (t - round_open).total_seconds()
                    round_open = None
                prev = t
            elif et == "tool_result":
                c["tools"] += 1
                if round_open and t:
                    gap = (t - round_open).total_seconds()
                    if 0 <= gap <= 600:
                        t_tool += gap
                    round_open = None
                prev = t
            elif et == "llm_tool_requests":
                pass  # counted above via llm_markers
            if et == "duplicate_tool_blocked":
                c["dup_blocked"] += 1
            if et == "batch_replay":
                c["batch_replay"] += 1
            if et == "tool_budget_exhausted":
                c["budget_exhausted"] += 1
            if et == "no_progress_stop":
                c["no_progress"] += 1
            if et == "context_compacted":
                c["compacted"] += 1
            if et in ("task_completed", "task_failed", "tool_budget_exhausted"):
                c["ended"] = e["created_at"]
        # llm_tool_requests marks the START of tool execution for the round
        for e in evs2:
            if e["event_type"] == "llm_tool_requests":
                pass
        # second pass for round_open (llm request -> first tool result)
        round_open = None
        for e in evs2:
            t = ts(e["created_at"])
            if e["event_type"] == "llm_tool_requests":
                round_open = t
            elif e["event_type"] == "tool_result" and round_open:
                if t:
                    gap = (t - round_open).total_seconds()
                    if 0 <= gap <= 600:
                        t_tool += gap
                round_open = None
        # recompute t_tool cleanly (avoid double count from first pass)
        c["model_wait_est_s"] = round(t_llm, 1)
        c["tool_time_est_s"] = round(t_tool, 1)
        model_wait += t_llm
        llm_calls += c["llm"]
        tool_calls += c["tools"]
        dup += c["dup_blocked"]
        replays += c["batch_replay"]
        budget_hits += c["budget_exhausted"]
        noprogress += c["no_progress"]
        per_task[tid] = c
    # note: first pass also added tool gaps into t_tool; recompute per task to
    # avoid double counting — redo cleanly:
    model_wait = tool_time = 0.0
    for tid, evs2 in by_task.items():
        prev = None
        mw = 0.0
        for e in evs2:
            t = ts(e["created_at"])
            if e["event_type"] in llm_markers:
                if prev and t:
                    gap = (t - prev).total_seconds()
                    if 0 <= gap <= 600:
                        mw += gap
                prev = t
            else:
                prev = t
        tt = 0.0
        round_open = None
        for e in evs2:
            t = ts(e["created_at"])
            if e["event_type"] == "llm_tool_requests":
                round_open = t
            elif e["event_type"] == "tool_result" and round_open is not None:
                if t:
                    gap = (t - round_open).total_seconds()
                    if 0 <= gap <= 600:
                        tt += gap
                round_open = None
        per_task[tid]["model_wait_est_s"] = round(mw, 1)
        per_task[tid]["tool_time_est_s"] = round(tt, 1)
        model_wait += mw
        tool_time += tt

    out["agent_tasks"] = per_task
    out["llm_calls_est"] = llm_calls
    out["model_wait_est_s"] = round(model_wait, 1)
    out["tool_calls"] = tool_calls
    out["tool_time_est_s"] = round(tool_time, 1)
    out["dup_blocked"] = dup
    out["batch_replays"] = replays
    out["budget_exhausted_nodes"] = budget_hits
    out["no_progress_stops"] = noprogress

    # scheduler overhead: node_dispatched -> agent task_started
    overhead = 0.0
    for nid, t0s in disp.items():
        t0 = min(t0s) if t0s else None
        node_row = next((n for n in nodes if n["node_id"] == nid), None)
        if not node_row or not t0:
            continue
        cand = [t for tid, t in first_started.items()
                if tid.startswith(args.wf + ":" + nid) and t]
        if cand:
            d = (min(cand) - t0).total_seconds()
            if 0 <= d <= 600:
                overhead += d
    out["sched_overhead_s"] = round(overhead, 1)

    # driver log first/last timestamps as an independent wall check
    if args.driver_log and Path(args.driver_log).exists():
        text = Path(args.driver_log).read_text(encoding="utf-8", errors="replace")
        stamps = re.findall(r"^\[(\d{2}:\d{2}:\d{2})\]", text, re.M)
        if stamps:
            out["driver_first_ts"] = stamps[0]
            out["driver_last_ts"] = stamps[-1]

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str),
                              encoding="utf-8")

    row = {k: out.get(k) for k in CSV_FIELDS}
    csv_path = Path(args.csv)
    write_header = not csv_path.exists()
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if write_header:
            w.writeheader()
        w.writerow(row)
    print(json.dumps({k: out.get(k) for k in (
        "status", "wall_s", "nodes_completed", "nodes_total", "llm_calls_est",
        "tool_calls", "approvals_human", "approvals_auto", "clarifications",
        "model_wait_est_s", "tool_time_est_s", "parallel_overlap_s",
        "budget_exhausted_nodes")}, ensure_ascii=False))
    print(f"metrics -> {args.out}\ncsv -> {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
