#!/usr/bin/env python3
"""Mid_Test RUN2 task driver: submits a teacher task VERBATIM to a group,
live-streams the workflow (events, node transitions, tool approvals,
clarifications), decides HITL tool gates as the operator (logging every one),
and RELAYS CLARIFICATION QUESTIONS TO THE REAL HUMAN via files:

  when a clarification appears:
    writes  {artdir}/{tag}_clarification_pending_{cid}.json  (the raw question)
    prints  AWAITING_HUMAN {cid} <question>
    then polls for {artdir}/{tag}_clarification_answer_{cid}.txt
    (written by the session orchestrator after the REAL user answers)
    and submits that answer verbatim. No canned/default answers are used.

Evidence exported: events jsonl, approvals, clarifications, workflow snapshot,
agent-side audit from the GROUP runtime memory DB, produced software files
copied out of sandbox workspaces.

Usage:
  python scripts/run2_task_driver.py --group team-XXXX \
      --goal-file artifacts/mid_test_run2/scenario_1/task1_goal.txt \
      --tag task1 --artdir artifacts/mid_test_run2/scenario_1 \
      --memdb <runtime_directory>/agent_memory.sqlite --timeout 7200
"""
import argparse
import asyncio
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
COORD = "http://127.0.0.1:8000"
ORCH_DB = ROOT / "data" / "orchestration.sqlite"
MAX_APPROVALS = 100  # runaway guard (cost control on the real model)


def ts() -> str:
    return time.strftime("%H:%M:%S")


def log(msg: str) -> None:
    print(f"[{ts()}] {msg}", flush=True)


class Evidence:
    def __init__(self, tag: str, artdir: Path, memdb: Path):
        self.dir = artdir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.memdb = memdb
        self.events_f = open(self.dir / f"{tag}_events.jsonl", "a", encoding="utf-8")
        self.approvals = []
        self.clarifications = []
        self.tag = tag

    def event(self, kind: str, payload: dict) -> None:
        rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, **payload}
        self.events_f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        self.events_f.flush()

    def close(self, wf_id: str, snap: dict | None) -> None:
        self.events_f.close()
        (self.dir / f"{self.tag}_approvals.json").write_text(
            json.dumps(self.approvals, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.dir / f"{self.tag}_clarifications.json").write_text(
            json.dumps(self.clarifications, ensure_ascii=False, indent=2),
            encoding="utf-8")
        if snap is not None:
            (self.dir / f"{self.tag}_workflow_final.json").write_text(
                json.dumps(snap, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8")
        self.export_audit(wf_id)

    def export_audit(self, wf_id: str) -> None:
        """Export agent-side audit (GROUP memory DB) + approval rows (orch DB)."""
        out = {"workflow_id": wf_id, "tasks": [], "tool_results": [], "approvals": []}
        if not Path(self.memdb).exists():
            log(f"WARN: group memory DB not found at {self.memdb}; audit limited")
        conn = sqlite3.connect(str(self.memdb), timeout=10)
        conn.row_factory = sqlite3.Row
        like = wf_id + ":%"
        try:
            for r in conn.execute("SELECT agent_id, task_id, status, goal, executed_json, "
                                  "answer FROM tasks WHERE task_id LIKE ?", (like,)):
                d = dict(r)
                d["answer"] = (d.get("answer") or "")[:4000]
                out["tasks"].append(d)
            counts = {}
            for r in conn.execute("SELECT task_id, event_type, COUNT(*) AS n FROM task_events "
                                  "WHERE task_id LIKE ? GROUP BY task_id, event_type", (like,)):
                counts.setdefault(r["task_id"], {})[r["event_type"]] = r["n"]
            out["event_counts"] = counts
            for r in conn.execute("SELECT task_id, tool_id, is_truncated, created_at, "
                                  "substr(body,1,600) AS body_head FROM tool_results "
                                  "WHERE task_id LIKE ? ORDER BY created_at", (like,)):
                out["tool_results"].append(dict(r))
        except sqlite3.OperationalError as exc:
            log(f"WARN: memory DB query failed: {exc}")
            out["db_error"] = str(exc)
        conn.close()
        llm_calls = sum(c.get("llm_tool_requests", 0) + c.get("task_completed", 0)
                        + c.get("tool_budget_exhausted", 0)
                        for c in out.get("event_counts", {}).values())
        out["llm_call_estimate"] = llm_calls
        conn = sqlite3.connect(str(ORCH_DB), timeout=10)
        conn.row_factory = sqlite3.Row
        for r in conn.execute("SELECT approval_id, node_id, agent_id, tool_id, status, "
                              "decision, consumed_at, argument_digest, summary "
                              "FROM approvals WHERE workflow_id=?", (wf_id,)):
            out["approvals"].append(dict(r))
        conn.close()
        (self.dir / f"{self.tag}_audit.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        log(f"audit exported: llm_call_estimate={llm_calls} "
            f"tool_results={len(out['tool_results'])} approvals={len(out['approvals'])}")
        # copy produced files out of the sandbox workspaces
        workspaces = set()
        for tr in out["tool_results"]:
            body = tr.get("body_head") or ""
            if tr["tool_id"] == "sandbox:create":
                try:
                    j = json.loads(body)
                    ws = None
                    txt = j.get("result")
                    if isinstance(txt, list) and txt:
                        inner = json.loads(txt[0].get("text", "{}"))
                        ws = inner.get("workspace")
                    if ws:
                        workspaces.add(ws)
                except Exception:
                    pass
        copied = []
        for ws in workspaces:
            p = Path(ws)
            if p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file() and f.suffix in (".py", ".json", ".md", ".html",
                                                    ".csv", ".txt", ".png", ".svg",
                                                    ".js", ".css", ".ipynb", ".pdf",
                                                    ".docx", ".xlsx", ".pptx"):
                        dest = self.dir / f"{self.tag}_software" / p.name / f.relative_to(p)
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, dest)
                        copied.append(str(dest.relative_to(self.dir)))
        # also copy the group workspace files (filesystem_code root) if present
        ws_root = self.memdb.parent / "workspace"
        if ws_root.is_dir():
            for f in ws_root.rglob("*"):
                if f.is_file() and f.stat().st_size < 20 * 1024 * 1024:
                    dest = self.dir / f"{self.tag}_group_workspace" / f.relative_to(ws_root)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dest)
                    copied.append(str(dest.relative_to(self.dir)))
        if copied:
            log(f"produced files copied to artifacts: {len(copied)}")
            (self.dir / f"{self.tag}_software_files.json").write_text(
                json.dumps({"workspaces": sorted(workspaces), "copied": copied},
                           ensure_ascii=False, indent=2), encoding="utf-8")


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", required=True)
    ap.add_argument("--goal-file", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--artdir", required=True)
    ap.add_argument("--memdb", required=True)
    ap.add_argument("--timeout", type=float, default=7200.0)
    args = ap.parse_args()

    artdir = Path(args.artdir)
    if not artdir.is_absolute():
        artdir = ROOT / artdir
    memdb = Path(args.memdb)
    if not memdb.is_absolute():
        memdb = ROOT / memdb

    goal = Path(args.goal_file).read_text(encoding="utf-8").strip()
    ev = Evidence(args.tag, artdir, memdb)
    (artdir / f"{args.tag}_goal.txt").write_text(goal, encoding="utf-8")
    log(f"goal ({len(goal)} chars) submitted to group {args.group}")
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.post(f"{COORD}/groups/{args.group}/messages", json={"goal": goal})
        if r.status_code != 200:
            log(f"SUBMIT FAILED rc={r.status_code} {r.text[:300]}")
            return 1
        wf = r.json()["workflow_id"]
        log(f"workflow_id={wf}")
        ev.event("submitted", {"workflow_id": wf, "group": args.group, "goal": goal})

        seen_events = 0
        seen_states: dict[str, str] = {}
        decided = 0
        answered = 0
        awaiting: dict[str, float] = {}  # cid -> first-seen monotonic
        snap = None
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            try:
                snap = (await c.get(f"{COORD}/workflows/{wf}")).json()
            except httpx.HTTPError as e:
                log(f"poll error (retrying): {e}")
                await asyncio.sleep(3)
                continue
            events = snap.get("events") or []
            while seen_events < len(events):
                e = events[seen_events]
                seen_events += 1
                et = e.get("event_type")
                p = e.get("payload") or {}
                brief = {k: (str(v)[:160]) for k, v in list(p.items())[:8]}
                log(f"EVENT {et} {json.dumps(brief, ensure_ascii=False)}")
                ev.event(et, {"payload": p})
            for n in snap.get("nodes") or []:
                old = seen_states.get(n["node_id"])
                if old != n["status"]:
                    seen_states[n["node_id"]] = n["status"]
                    log(f"NODE {n.get('plan_key') or n['node_id'][:12]} "
                        f"agent={n.get('assigned_agent')} {old or '-'} -> {n['status']}")
                    ev.event("node_status", {"node_id": n["node_id"],
                                             "plan_key": n.get("plan_key"),
                                             "agent": n.get("assigned_agent"),
                                             "from": old, "to": n["status"]})
            st = snap["workflow"]["status"]
            if st in ("completed", "failed", "cancelled"):
                break
            # HITL approvals - operator decides (approve), logging every gate
            pend = (await c.get(f"{COORD}/approvals",
                                params={"workflow_id": wf, "status": "pending"})).json()
            for a in pend:
                if decided >= MAX_APPROVALS:
                    log(f"RUNAWAY GUARD: {decided} approvals exceeded, stopping")
                    ev.event("runaway_guard", {"decided": decided})
                    snap = None
                    break
                decided += 1
                log(f"APPROVAL#{decided} tool={a['tool_id']} node={a['node_id'][:16]} "
                    f"agent={a['agent_id']} args={a['summary'][:180]!r}")
                rr = await c.post(f"{COORD}/approvals/{a['approval_id']}/decide",
                                  json={"decision": "approve",
                                        "decided_by": "operator(run2-driver)",
                                        "comment": f"midtest run2 {args.tag} approval #{decided}"})
                rec = {"approval_id": a["approval_id"], "tool_id": a["tool_id"],
                       "node_id": a["node_id"], "agent_id": a["agent_id"],
                       "summary": a["summary"][:500], "decide_rc": rr.status_code,
                       "decided_at": time.strftime("%H:%M:%S")}
                ev.approvals.append(rec)
                ev.event("approval_decided", rec)
            if snap is None:
                break
            # clarifications - RELAY TO REAL HUMAN via files (no canned answers)
            cls = (await c.get(f"{COORD}/clarifications",
                               params={"workflow_id": wf})).json()
            for q in cls:
                cid = q["clarification_id"]
                pend_f = artdir / f"{args.tag}_clarification_pending_{cid}.json"
                ans_f = artdir / f"{args.tag}_clarification_answer_{cid}.txt"
                if not pend_f.exists():
                    pend_f.write_text(json.dumps(
                        {"clarification_id": cid, "agent_id": q.get("agent_id"),
                         "node_id": q.get("node_id"), "question": q.get("question"),
                         "asked_at": time.strftime("%Y-%m-%d %H:%M:%S")},
                        ensure_ascii=False, indent=2), encoding="utf-8")
                    awaiting[cid] = time.monotonic()
                    log(f"AWAITING_HUMAN {cid} from {q.get('agent_id')}: "
                        f"{q.get('question')}")
                    ev.event("clarification_asked", {
                        "clarification_id": cid, "agent_id": q.get("agent_id"),
                        "question": q.get("question")})
                elif ans_f.exists():
                    ans = ans_f.read_text(encoding="utf-8").strip()
                    answered += 1
                    awaiting.pop(cid, None)
                    rr = await c.post(
                        f"{COORD}/clarifications/{cid}/answer",
                        json={"answer": ans, "answered_by": "human-requester(via-run2)"})
                    log(f"CLARIFICATION {cid} ANSWERED by real human "
                        f"({len(ans)} chars) rc={rr.status_code}")
                    rec = {"clarification_id": cid, "agent_id": q.get("agent_id"),
                           "question": q.get("question"), "answer": ans,
                           "answered_by": "REAL_HUMAN", "rc": rr.status_code}
                    ev.clarifications.append(rec)
                    ev.event("clarification_answered", rec)
                else:
                    waited = time.monotonic() - awaiting.get(cid, time.monotonic())
                    if int(waited) % 60 < 4:
                        log(f"still awaiting human answer for {cid} "
                            f"({waited/60:.0f} min)")
            await asyncio.sleep(3)

    if snap is None:
        log("RESULT: FAIL (runaway guard)")
        ev.close(wf, None)
        return 2
    st = snap["workflow"]["status"]
    final = snap["workflow"].get("final_result") or ""
    err = snap["workflow"].get("error") or ""
    log("=" * 70)
    log(f"WORKFLOW {wf} -> {st}  (approvals={decided}, clarifications={answered})")
    if err:
        log(f"error: {err[:400]}")
    for n in snap.get("nodes") or []:
        log(f"  node {n.get('plan_key') or n['node_id'][:12]:<22} "
            f"agent={str(n.get('assigned_agent')):<24} status={n['status']}")
    log("-" * 70)
    log("FINAL RESULT (first 3000 chars):")
    print(final[:3000], flush=True)
    (artdir / f"{args.tag}_final_result.txt").write_text(final, encoding="utf-8")
    ev.event("final", {"status": st, "error": err, "final_result_chars": len(final),
                       "approvals_decided": decided, "clarifications_answered": answered})
    ev.close(wf, snap)
    log(f"evidence saved under {artdir} (tag={args.tag})")
    return 0 if st == "completed" else 3


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
