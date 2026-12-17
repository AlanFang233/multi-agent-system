"""Multi-agent system interactive CLI.

    python -m agent_ecosystem.cli run "任务描述" [--mock|--live] [--follow]
    python -m agent_ecosystem.cli status <workflow_id>
    python -m agent_ecosystem.cli approvals
    python -m agent_ecosystem.cli approve <approval_id>
    python -m agent_ecosystem.cli reject <approval_id>
    python -m agent_ecosystem.cli clarify <clarification_id> "answer"
    python -m agent_ecosystem.cli dashboard
"""
from __future__ import annotations

import argparse, asyncio, os, sys
from datetime import datetime, timezone

import httpx

COORD = os.environ.get("AGENTFORGE_COORDINATOR", "http://127.0.0.1:8000")

# ── formatting ───────────────────────────────────────────────────────────────

C = {
    "reset": "\033[0m", "bold": "\033[1m", "dim": "\033[2m",
    "red": "\033[31m", "green": "\033[32m", "yellow": "\033[33m",
    "blue": "\033[34m", "magenta": "\033[35m", "cyan": "\033[36m",
    "white": "\033[37m",
}
USE_COLOR = sys.stdout.isatty()

def c(tag: str, text: str) -> str:
    return f"{C.get(tag,'')}{text}{C['reset']}" if USE_COLOR else text

def icon_status(s: str) -> str:
    return {"completed": c("green","✓"), "partial": c("yellow","◐"), "failed": c("red","✗"),
            "running": c("blue","●"), "waiting_input": c("yellow","⏳"),
            "pending": c("dim","○"), "cancelled": c("red","⊗"),
            }.get(s, s)

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S")


# ── API helpers ──────────────────────────────────────────────────────────────

async def _api(method: str, path: str, body: dict | None = None,
               timeout: float = 30) -> dict:
    async with httpx.AsyncClient(timeout=timeout) as client:
        if method == "GET":
            r = await client.get(f"{COORD}{path}")
        elif method == "POST":
            r = await client.post(f"{COORD}{path}", json=body or {})
        elif method == "DELETE":
            r = await client.delete(f"{COORD}{path}")
        else:
            raise ValueError(method)
        if r.status_code >= 400 and r.status_code != 409:
            print(f"API {method} {path}: {r.status_code}", file=sys.stderr)
        return r.json() if r.headers.get("content-type","").startswith("application/json") else {}


# ── commands ─────────────────────────────────────────────────────────────────

async def cmd_run(goal: str, *, mock: bool = True, follow: bool = True):
    mode = "MOCK" if mock else "LIVE"
    print(c("bold", f"\n{'='*60}"))
    print(c("bold", f"  Task: {goal[:100]}"))
    print(c("dim", f"  Mode: {mode}  |  {_now()}"))
    print(c("bold", f"{'='*60}\n"))

    result = await _api("POST", "/workflows", {"goal": goal})
    wf_id = result.get("workflow_id", "")
    if not wf_id:
        return 1
    print(f"  Workflow ID: {c('cyan', wf_id)}")
    print(f"  Status:      {c('blue', 'submitted')}")

    if not follow:
        print(f"\n  Use: {c('cyan', f'python -m agent_ecosystem.cli status {wf_id}')}")
        return 0

    seen_nodes = set()
    seen_events = 0
    last_status = ""
    hitl_prompted = set()

    while True:
        await asyncio.sleep(1.5)
        try:
            snap = await _api("GET", f"/workflows/{wf_id}")
        except Exception:
            continue
        wf = snap.get("workflow", {})
        status = wf.get("status", "unknown")
        nodes = snap.get("nodes", [])
        events = snap.get("events", [])
        error = wf.get("error", "")

        # ── status change header ─────────────────────────────
        if status != last_status:
            last_status = status
            icon = icon_status(status)
            print(f"\n  {c('bold', '═══')} Workflow {icon} {c('bold',status.upper())} {c('dim',_now())} {c('bold','═══')}")

        # ── new nodes ─────────────────────────────────────────────
        for node in nodes:
            nid = node.get("node_id", "")
            if nid in seen_nodes:
                continue
            seen_nodes.add(nid)
            plan = node.get("plan_key", nid[:12])
            agent = node.get("assigned_agent", "?")
            nstatus = node.get("status", "?")
            kind = node.get("kind", "")
            synthesis = " 🔗SYNTHESIS" if kind == "synthesis" else ""
            deps = node.get("dependencies", [])
            dep_txt = f" ← {len(deps)} deps" if deps else ""
            print(f"  {icon_status(nstatus)} [{c('cyan',agent)}] {plan}{synthesis}{dep_txt}")

        # ── tool evidence ─────────────────────────────────────────────
        for node in nodes:
            ev = (node.get("metadata") or {}).get("evidence") or {}
            tools = ev.get("executed_tools") or []
            tool_events = ev.get("tool_events") or []
            for te in tool_events:
                tid = te.get("tool_id", "?")
                is_err = te.get("is_error", False)
                mark = c("green","OK") if not is_err else c("red","ERR")
                print(f"    {c('dim','▸')} MCP: {tid} [{mark}]")

        # ── HITL detection ─────────────────────────────────────────────
        for node in nodes:
            if node.get("status") != "waiting_input":
                continue
            nid = node.get("node_id", "")[:12]
            # Check for pending approvals
            approvals = await _api("GET", "/approvals", None)
            for a in (approvals if isinstance(approvals, list) else []):
                aid = a.get("approval_id","")
                if aid in hitl_prompted:
                    continue
                hitl_prompted.add(aid)
                print(c("yellow", "\n  ⏳ HITL APPROVAL REQUIRED"))
                print(f"    Tool:    {c('cyan', a.get('tool_id','?'))}")
                print(f"    Risk:    {c('red', a.get('risk_level','?'))}")
                print(f"    Summary: {a.get('summary','')[:200]}")
                print(f"    ID:      {aid}")
                print(f"\n  {c('green','[A]pprove')} / {c('red','[R]eject')} / [S]kip: ", end="", flush=True)
                # Non-blocking check via polling — user types in separate terminal
                print(c("dim", f"\n  → Use: approve {aid}  OR  reject {aid}"))

            # Check for clarifications
            clarifs = await _api("GET", "/clarifications", None)
            for cl in (clarifs if isinstance(clarifs, list) else []):
                cid = cl.get("clarification_id","")
                if cid in hitl_prompted:
                    continue
                hitl_prompted.add(cid)
                print(c("yellow", "\n  ❓ CLARIFICATION NEEDED"))
                print(f"    Q: {cl.get('question','?')}")
                print(f"    ID: {cid}")
                print(c("dim", f"    → Use: clarify {cid} \"your answer\""))

        # ── terminal state ─────────────────────────────────────────────
        if status in ("completed", "partial", "failed", "cancelled"):
            print()
            if status in ("completed", "partial"):
                try:
                    r = await _api("GET", f"/workflows/{wf_id}/result")
                    final = r.get("final_result", "")
                    if final:
                        print(c("bold", "  ── Final Result ──"))
                        for line in final.split("\n")[:30]:
                            print(f"  {c('dim',line)}")
                        print(c("bold", "  ── End ──"))
                except Exception:
                    pass
                print(c("green" if status == "completed" else "yellow",
                        f"\n  Workflow {status.upper()} ({len(nodes)} nodes)"))
            elif status == "failed":
                print(c("red", "\n  ✗ Workflow FAILED"))
                if error:
                    print(c("red", f"    {error[:300]}"))
            else:
                print(f"\n  Workflow {status.upper()}")
            return 0 if status == "completed" else 1


async def cmd_status(wf_id: str):
    snap = await _api("GET", f"/workflows/{wf_id}")
    wf = snap.get("workflow", {})
    print(c("bold", f"Workflow {wf_id}"))
    print(f"  Status: {icon_status(wf.get('status','?'))} {wf.get('status','?')}")
    print(f"  Goal:   {wf.get('goal','')[:120]}")
    if wf.get("final_result"):
        print(f"  Result: {wf['final_result'][:500]}")
    if wf.get("error"):
        print(c("red", f"  Error:  {wf['error'][:300]}"))
    nodes = snap.get("nodes", [])
    print(c("bold", f"\n  Nodes ({len(nodes)}):"))
    for n in nodes:
        print(f"    {icon_status(n.get('status','?'))} [{n.get('assigned_agent','?')}] "
              f"{n.get('plan_key', n.get('node_id','')[:12])}  "
              f"{c('dim', n.get('status','?'))}  "
              f"depth={n.get('depth',1)}  deps={len(n.get('dependencies',[]))}")


async def cmd_approvals():
    apps = await _api("GET", "/approvals?status=pending")
    apps = apps if isinstance(apps, list) else []
    if not apps:
        print(c("dim", "No pending approvals."))
        return
    for a in apps:
        print(f"  {c('yellow','⏳')} {a['approval_id'][:16]}  {a['tool_id']}  "
              f"risk={a.get('risk_level','?')}  {a.get('summary','')[:100]}")

async def cmd_approve(aid: str):
    await _api("POST", f"/approvals/{aid}/decide", {"decision": "approve"})
    print(c("green", f"  ✓ Approved {aid}"))

async def cmd_reject(aid: str):
    await _api("POST", f"/approvals/{aid}/decide", {"decision": "reject"})
    print(c("red", f"  ✗ Rejected {aid}"))

async def cmd_group_create(group_id: str, group_name: str, scenario: str = "dev-team"):
    roles = []
    if scenario == "dev-team":
        from agent_ecosystem.orchestration.group_service import SCENARIO_1_ROLES
        roles = list(SCENARIO_1_ROLES)
    body = {"group_id": group_id, "group_name": group_name, "agents": roles}
    result = await _api("POST", "/groups", body)
    print(c("green", f"Group created: {group_id} ({len(roles)} roles)"))
    for r in roles:
        print(f"  [{c('cyan', r['agent_id'])}] {r['role_name']}")

async def cmd_group_activate(group_id: str):
    result = await _api("POST", f"/groups/{group_id}/activate")
    agents = result.get("agents", {})
    print(c("green", f"Group {group_id} activated"))
    for aid, url in sorted(agents.items()):
        print(f"  [{c('cyan', aid)}] {url}")

async def cmd_group_message(group_id: str, goal: str):
    result = await _api("POST", f"/groups/{group_id}/messages", {"goal": goal})
    wf_id = result.get("workflow_id", "")
    print(f"Message sent to group {group_id}")
    print(f"Workflow: {c('cyan', wf_id)}")
    print(f"Monitor: {c('dim', f'python -m agent_ecosystem.cli status {wf_id}')}")

async def cmd_group_show(group_id: str):
    result = await _api("GET", f"/groups/{group_id}")
    print(c("bold", f"Group: {result.get('group_name', '?')} ({group_id})"))
    for a in result.get("agents", []):
        print(f"  [{c('cyan', a['agent_id'])}] {a['role_name']} "
              f"caps={a.get('capabilities',[])} port={a.get('port')}")
    print(f"  Workflows: {result.get('workflow_ids', [])}")


async def cmd_clarify(cid: str, answer: str):
    await _api("POST", f"/clarifications/{cid}/answer", {"answer": answer})
    print(c("green", f"  Answered {cid}"))


# ── lite demo: one-terminal team creation + task execution with live view ──

def _read_text(value: str | None, file_value: str | None) -> str:
    if file_value:
        from pathlib import Path
        return Path(file_value).read_text(encoding="utf-8").strip()
    return (value or "").strip()


async def _stdin_line(prompt: str) -> str:
    import asyncio as _a
    print(prompt, end="", flush=True)
    loop = _a.get_running_loop()
    line = await loop.run_in_executor(None, sys.stdin.readline)
    return (line or "").strip()


async def cmd_demo(*, team_prompt: str, goal: str, group_id: str | None = None,
                   yes: bool = False, auto_approve: bool = False,
                   stop_group: bool = False) -> int:
    """Lite default path demo: plan team -> provision -> submit task -> live follow.

    Shows everything the course flow requires in ONE terminal: dynamic agent
    creation, role prompts, task assignment, per-agent tool calls (tailed from
    the group runtime logs), HITL prompts (interactive by default), final
    result and total wall time."""
    import time
    from pathlib import Path

    t0 = time.monotonic()
    def elapsed() -> str:
        m, s = divmod(int(time.monotonic() - t0), 60)
        return f"{m:02d}:{s:02d}"

    print(c("bold", f"\n{'='*66}"))
    print(c("bold", "  MULTI-AGENT LITE DEMO"))
    print(c("dim", f"  coordinator={COORD}  started={_now()}"))
    print(c("bold", f"{'='*66}"))

    # ── Step 1: team ────────────────────────────────────────────────
    if group_id is None:
        print(c("bold", "\n[1/4] 理解任务并规划团队 (single LLM plan call)..."))
        print(c("dim", f"  team prompt: {team_prompt[:160]}{'...' if len(team_prompt)>160 else ''}"))
        plan = await _api("POST", "/groups/plan", {"prompt": team_prompt}, timeout=600)
        if not plan.get("group_id"):
            print(c("red", f"  Team planning failed: {plan.get('error') or plan.get('detail') or 'no group ID'}"))
            return 1
        group_id = plan["group_id"]
        spec = plan.get("spec", {})
        print(c("green", f"  ✓ 团队方案: {spec.get('group_name','?')} — {len(spec.get('agents',[]))} 个 Agent  [{elapsed()}]"))
        for a in spec.get("agents", []):
            print(f"    {c('cyan','•')} {c('bold', a.get('agent_id','?'))} — {a.get('role_name','?')}")
            print(f"      {c('dim','capabilities:')} {', '.join(a.get('capabilities', []))}")
            print(f"      {c('dim','mcp tools:')}    {', '.join(a.get('mcp_tools', []))}")
            print(f"      {c('dim','skills:')}       {', '.join(s.get('name','?') for s in a.get('skills', []))}")
        if not yes:
            answer = await _stdin_line(c("yellow", "\n  确认创建并启动这些 Agent? [Y/n] "))
            if answer.lower() in {"n", "no"}:
                print(c("red", "  已取消。"))
                return 1
        prov = await _api("POST", "/groups/provision",
                          {"group_id": group_id, "confirmed": True}, timeout=180)
        if not prov.get("agents"):
            print(c("red", f"  Provision failed: {prov.get('error') or prov.get('detail') or 'no active agents'}"))
            return 1
        print(c("green", f"  ✓ Agent 已启动  [{elapsed()}]"))
        for aid, url in sorted((prov.get("agents") or {}).items()):
            print(f"    {c('cyan','▶')} {aid}  {url}")
        runtime = Path(prov.get("runtime_directory", f"mcp_workspace/sandboxes/{group_id}"))
    else:
        info = await _api("GET", f"/groups/{group_id}")
        if not info.get("group_id"):
            print(c("red", f"  Unknown group: {info.get('error') or info.get('detail') or group_id}"))
            return 1
        print(c("green", f"\n[1/4] 复用已有 Group: {group_id} ({len(info.get('agents',[]))} agents)"))
        runtime = Path(f"mcp_workspace/sandboxes/{group_id}")

    # ── Step 2: submit task ─────────────────────────────────────────
    print(c("bold", f"\n[2/4] 提交用户任务  [{elapsed()}]"))
    print(f"  {c('dim','goal:')} {goal[:300]}{'...' if len(goal)>300 else ''}")
    sub = await _api("POST", f"/groups/{group_id}/messages", {"goal": goal})
    wf_id = sub.get("workflow_id", "")
    if not wf_id:
        print(c("red", f"  Submit failed: {sub}"))
        return 1
    print(c("green", f"  ✓ workflow_id = {wf_id}"))

    # ── Step 3: live follow ─────────────────────────────────────────
    print(c("bold", f"\n[3/4] 实时执行 (Ctrl-C 中止; 审批/澄清会在本终端交互)  [{elapsed()}]"))
    log_dir = runtime / "logs"
    log_pos: dict[str, int] = {}
    shown_tools: set[tuple[str, str]] = set()
    folded_tools: dict[str, int] = {}
    seen_nodes: set[str] = set()
    seen_events: set[int] = set()
    hitl_seen: set[str] = set()
    last_status = ""
    import asyncio

    def tail_logs():
        if not log_dir.exists():
            return
        for f in sorted(log_dir.glob("*.log")):
            try:
                size = f.stat().st_size
                pos = log_pos.get(f.name, 0)
                if size < pos:
                    pos = 0
                if size == pos:
                    continue
                with open(f, "r", encoding="utf-8", errors="replace") as fh:
                    fh.seek(pos)
                    chunk = fh.read()
                    log_pos[f.name] = fh.tell()
                role = f.stem
                for line in chunk.splitlines():
                    if f" task={wf_id}:" not in line or "[工具已调用" not in line:
                        continue
                    tool = line.split(" -> ", 1)[-1].split(" task=", 1)[0]
                    key = (role, tool)
                    if key in shown_tools:
                        folded_tools[role] = folded_tools.get(role, 0) + 1
                    else:
                        shown_tools.add(key)
                        print(f"  {c('magenta', role[:14]):<14} {c('dim', tool[:160])}")
            except OSError:
                pass

    while True:
        await asyncio.sleep(1.2)
        tail_logs()
        snap = await _api("GET", f"/workflows/{wf_id}")
        if not snap.get("workflow"):
            print(c("red", f"  Cannot follow workflow {wf_id}: {snap.get('error', 'missing status')}"))
            return 1
        wf = snap.get("workflow", {})
        status = wf.get("status", "unknown")
        nodes = snap.get("nodes", [])
        events = snap.get("events", [])

        if status != last_status:
            last_status = status
            print(f"\n  {c('bold','═══')} Workflow {icon_status(status)} {c('bold', status.upper())} "
                  f"{c('dim', _now())} {c('bold','═══')}")

        for i, ev in enumerate(events):
            if i in seen_events:
                continue
            seen_events.add(i)
            et = ev.get("event_type", "")
            md = ev.get("metadata") or ev.get("payload") or {}
            if et == "node_created":
                nid = md.get("node_id", "")
                if nid not in seen_nodes:
                    seen_nodes.add(nid)
                    dependency_count = md.get("depends_on_count", len(md.get("depends_on", [])))
                    print(f"  {c('blue','+')} 节点 {c('bold', str(md.get('plan_key','?')))} → "
                          f"{c('cyan', str(md.get('agent','?')).split(':')[-1])}"
                          f"{c('dim', f'  deps={dependency_count}') if dependency_count else c('green','  (可立即并行)')}")
            elif et == "node_dispatched":
                print(f"  {c('blue','→')} 分派 {md.get('plan_key','?')} ⇒ "
                      f"{str(md.get('agent','?')).split(':')[-1]}  {c('dim', f'[{elapsed()}]')}")
            elif et in ("node_completed", "node_partial"):
                label = c("green", "✓ 完成") if et == "node_completed" else c("yellow", "◐ 部分完成")
                print(f"  {label} {str(md.get('node_id',''))[:12]}… "
                      f"耗时 {md.get('duration_s','?')}s  工具事件 {md.get('tool_events','?')}  "
                      f"证据 {md.get('evidence_refs','?')}  {c('dim', f'[{elapsed()}]')}")
            elif et == "node_failed":
                print(f"  {c('red','✗')} 节点失败: {str(md.get('error',''))[:180]}")
            elif et == "node_retry_scheduled":
                print(f"  {c('yellow','↻')} 节点重试 #{md.get('retry')}: {str(md.get('agent','')).split(':')[-1]}")
            elif et == "plan_validated":
                print(f"  {c('green','✓')} 规划完成: {md.get('subtasks')}  {c('dim', f'[{elapsed()}]')}")
            elif et == "scheduler_aborted":
                print(f"  {c('red','⛔')} 调度中止: {md.get('reason','')}")

        # HITL: approvals (scoped to THIS workflow; old pending rows from other
        # runs must never leak into this demo)
        approvals = await _api("GET", f"/approvals?workflow_id={wf_id}&status=pending")
        for a in (approvals if isinstance(approvals, list) else []):
            aid = a.get("approval_id", "")
            if aid in hitl_seen:
                continue
            hitl_seen.add(aid)
            print(c("yellow", "\n  ⏳ 需要人工审批 (真实风险操作)"))
            print(f"    Tool:    {c('cyan', a.get('tool_id','?'))}")
            print(f"    Summary: {a.get('summary','')[:300]}")
            if auto_approve:
                await _api("POST", f"/approvals/{aid}/decide", {"decision": "approve", "decided_by": "demo-auto"})
                print(c("dim", f"    → auto-approved (--auto-approve)  [{elapsed()}]"))
            else:
                choice = await _stdin_line(c("yellow", "    [a]批准 / [r]拒绝 > "))
                decision = "reject" if choice.lower().startswith("r") else "approve"
                await _api("POST", f"/approvals/{aid}/decide",
                           {"decision": decision, "decided_by": "demo-human"})
                print(c("green" if decision == "approve" else "red", f"    → {decision}"))
        # HITL: clarifications (scoped to THIS workflow)
        clarifs = await _api("GET", f"/clarifications?workflow_id={wf_id}")
        for cl in (clarifs if isinstance(clarifs, list) else []):
            cid = cl.get("clarification_id", "")
            if cid in hitl_seen:
                continue
            hitl_seen.add(cid)
            print(c("yellow", "\n  ❓ Agent 请求澄清 (真实用户问题)"))
            print(f"    Q: {cl.get('question','?')}")
            answer = await _stdin_line(c("yellow", "    输入回答 > "))
            if answer:
                await _api("POST", f"/clarifications/{cid}/answer", {"answer": answer})
                print(c("green", "    → 已回答"))

        if status in ("completed", "partial", "failed", "cancelled"):
            break

    # ── Step 4: result ──────────────────────────────────────────────
    total = time.monotonic() - t0
    print(c("bold", f"\n[4/4] 最终结果  [{elapsed()}]"))
    snap = await _api("GET", f"/workflows/{wf_id}") or snap  # refresh metrics
    metrics = (snap.get("workflow") or {}).get("metrics") or {}
    print(f"  status={status}  nodes={metrics.get('total_nodes','?')} "
          f"completed={metrics.get('completed_nodes','?')} a2a_calls={metrics.get('a2a_calls','?')} "
          f"retries={metrics.get('retries','?')}")
    if (snap.get("workflow") or {}).get("final_result"):
        r = await _api("GET", f"/workflows/{wf_id}/result")
        final = r.get("final_result", "")
        print(c("bold", "  ── Final Result ──"))
        for line in final.split("\n"):
            print(f"  {line}")
        print(c("bold", "  ── End ──"))
    else:
        print(c("red", f"  error: {(snap.get('workflow') or {}).get('error','')[:400]}"))
    ws = runtime / "workspace"
    facts = (snap.get("workflow") or {}).get("metadata", {}).get("deliverable_validation", {})
    files = [entry["path"] for entry in facts.get("files", [])
             if entry["integrity"] == "verified"]
    if files:
        print(c("bold", f"\n  本次产物 ({ws}):"))
        for path in files:
            print(f"    {c('dim','·')} {path}")
    if folded_tools:
        print(c("dim", f"  已折叠 {sum(folded_tools.values())} 条重复工具进度。完整日志: {log_dir}"))
    print(c("bold", f"\n  总耗时: {total:.1f}s ({total/60:.1f} min)"))
    if stop_group:
        await _api("DELETE", f"/groups/{group_id}")
        print(c("dim", f"  group {group_id} stopped"))
    else:
        print(c("dim", f"  group {group_id} 仍在运行（Task 2 可复用上下文）; 停止: "
                       f"python -m agent_ecosystem.cli group-stop {group_id}"))
    return 0 if status == "completed" else 1


async def _cmd_groups():
    groups = await _api("GET", "/groups")
    if not groups:
        print(c("dim", "No groups."))
        return
    for g in groups:
        print(f"  {c('cyan', g['group_id'])}  {g['group_name']}  "
              f"agents={g['agent_count']}  created={g['created_at']}")


# ── main ─────────────────────────────────────────────────────────────────────

def main():
    p = argparse.ArgumentParser(description="Multi-Agent System CLI")
    sub = p.add_subparsers(dest="cmd")

    run_p = sub.add_parser("run", help="Submit and follow a workflow")
    run_p.add_argument("goal", help="Natural language task")
    run_p.add_argument("--mock", action="store_true", default=True)
    run_p.add_argument("--live", action="store_true")
    run_p.add_argument("--follow", action="store_true", default=True)
    run_p.add_argument("--no-follow", action="store_false", dest="follow")

    status_p = sub.add_parser("status", help="Show workflow status")
    status_p.add_argument("workflow_id")

    sub.add_parser("approvals", help="List pending approvals")
    approve_p = sub.add_parser("approve", help="Approve a pending approval")
    approve_p.add_argument("approval_id")
    reject_p = sub.add_parser("reject", help="Reject a pending approval")
    reject_p.add_argument("approval_id")
    clarify_p = sub.add_parser("clarify", help="Answer a clarification")
    clarify_p.add_argument("clarification_id")
    clarify_p.add_argument("answer")
    sub.add_parser("dashboard", help="Open dashboard URL")

    # Group commands
    group_p = sub.add_parser("group-create", help="Create a new agent group")
    group_p.add_argument("group_id")
    group_p.add_argument("group_name")
    group_p.add_argument("--scenario", choices=["dev-team"], default="dev-team")
    grp_msg = sub.add_parser("group-message", help="Send a message to a group")
    grp_msg.add_argument("group_id")
    grp_msg.add_argument("goal")
    sub.add_parser("groups", help="List all groups")
    group_show = sub.add_parser("group-show", help="Show group details")
    group_show.add_argument("group_id")
    group_activate = sub.add_parser("group-activate", help="Activate a group (start agents)")
    group_activate.add_argument("group_id")
    group_stop = sub.add_parser("group-stop", help="Stop a group's agents")
    group_stop.add_argument("group_id")

    demo_p = sub.add_parser(
        "demo", help="Lite one-terminal flow: plan team -> provision -> task -> live follow")
    demo_p.add_argument("--team", help="Team prompt (roles/count/responsibilities)")
    demo_p.add_argument("--team-file", help="Read team prompt from file")
    demo_p.add_argument("--task", help="User task (goal)")
    demo_p.add_argument("--task-file", help="Read user task from file")
    demo_p.add_argument("--group", help="Reuse an existing group instead of planning a team")
    demo_p.add_argument("--yes", action="store_true", help="Skip the team confirmation prompt")
    demo_p.add_argument("--auto-approve", action="store_true",
                        help="Auto-approve HITL approvals (unattended runs; logged as demo-auto)")
    demo_p.add_argument("--stop-group", action="store_true",
                        help="Stop the group's agents when the workflow finishes")

    args = p.parse_args()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    if args.cmd == "run":
        raise SystemExit(loop.run_until_complete(cmd_run(args.goal, mock=not args.live, follow=args.follow)))
    elif args.cmd == "status":
        loop.run_until_complete(cmd_status(args.workflow_id))
    elif args.cmd == "approvals":
        loop.run_until_complete(cmd_approvals())
    elif args.cmd == "approve":
        loop.run_until_complete(cmd_approve(args.approval_id))
    elif args.cmd == "reject":
        loop.run_until_complete(cmd_reject(args.approval_id))
    elif args.cmd == "clarify":
        loop.run_until_complete(cmd_clarify(args.clarification_id, args.answer))
    elif args.cmd == "dashboard":
        print(f"Dashboard: {COORD}/dashboard")
    elif args.cmd == "group-create":
        loop.run_until_complete(cmd_group_create(args.group_id, args.group_name, args.scenario))
    elif args.cmd == "group-activate":
        loop.run_until_complete(cmd_group_activate(args.group_id))
    elif args.cmd == "group-message":
        loop.run_until_complete(cmd_group_message(args.group_id, args.goal))
    elif args.cmd == "groups":
        loop.run_until_complete(_cmd_groups())
    elif args.cmd == "group-show":
        loop.run_until_complete(cmd_group_show(args.group_id))
    elif args.cmd == "group-stop":
        from agent_ecosystem.orchestration.group_service import GroupService
        GroupService().stop_agents(args.group_id)
        print(f"Group {args.group_id} deactivated")
    elif args.cmd == "demo":
        team_prompt = _read_text(args.team, args.team_file)
        goal = _read_text(args.task, args.task_file)
        if not args.group and not team_prompt:
            p.error("demo needs --team/--team-file (or --group to reuse a team)")
        if not goal:
            p.error("demo needs --task/--task-file")
        raise SystemExit(loop.run_until_complete(cmd_demo(
            team_prompt=team_prompt, goal=goal, group_id=args.group,
            yes=args.yes, auto_approve=args.auto_approve,
            stop_group=args.stop_group,
        )))
    else:
        p.print_help()


if __name__ == "__main__":
    main()