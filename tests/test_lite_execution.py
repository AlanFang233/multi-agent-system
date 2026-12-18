"""Lite-execution tests: argument-aware pre-authorization policy, auto-approval
audit rows, duplicate-call blocking and the no-progress breaker.

All offline: temporary SQLite databases, fake LLM client, no Docker/MCP/HKGAI.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from agent_ecosystem.memory.runner import run_tool_loop_with_memory
from agent_ecosystem.memory.store import MemoryDB
from agent_ecosystem.orchestration.sqlite_store import SQLiteWorkflowStore
from agent_ecosystem.orchestration.tool_policy import (
    ToolPolicy,
    _is_unsafe_path,
    log_auto_approval,
)


# ── ToolPolicy classification ────────────────────────────────────────────────

class TestToolPolicy:
    def test_relative_write_inside_workspace_is_auto(self, tmp_path):
        policy = ToolPolicy(str(tmp_path / "ws"), str(tmp_path / "ws"))
        decision, reason = policy.classify(
            "filesystem_code:write_file", {"path": "proj/app.py", "content": "x"})
        assert decision == "auto"

    def test_absolute_write_inside_workspace_is_auto(self, tmp_path):
        ws = tmp_path / "ws"
        ws.mkdir()
        policy = ToolPolicy(str(ws), str(ws))
        decision, _ = policy.classify(
            "filesystem_code:edit_file", {"path": str(ws / "proj" / "app.py")})
        assert decision == "auto"

    def test_absolute_write_outside_workspace_is_hitl(self, tmp_path):
        policy = ToolPolicy(str(tmp_path / "ws"), str(tmp_path / "ws"))
        decision, reason = policy.classify(
            "filesystem_code:write_file", {"path": "/etc/cron.d/x", "content": "x"})
        assert decision == "hitl"
        assert "outside" in reason

    def test_traversal_write_is_hitl(self, tmp_path):
        policy = ToolPolicy(str(tmp_path / "ws"), str(tmp_path / "ws"))
        decision, _ = policy.classify(
            "filesystem_code:write_file", {"path": "../../escape.py", "content": "x"})
        assert decision == "hitl"

    def test_no_root_fails_closed_to_hitl(self):
        policy = ToolPolicy(None, None)
        assert policy.classify("filesystem_code:write_file", {"path": "a.py"})[0] == "hitl"
        assert policy.classify("sandbox:run_python", {"script": "a.py"})[0] == "hitl"

    def test_write_without_path_is_hitl(self, tmp_path):
        policy = ToolPolicy(str(tmp_path), str(tmp_path))
        assert policy.classify("filesystem_code:write_file", {})[0] == "hitl"

    def test_sandbox_relative_args_are_auto(self, tmp_path):
        policy = ToolPolicy(str(tmp_path), str(tmp_path))
        assert policy.classify(
            "sandbox:run_python",
            {"sandbox_id": "0" * 32, "script": "demo.py"})[0] == "auto"
        assert policy.classify(
            "sandbox:run_pytest",
            {"sandbox_id": "0" * 32, "test_path": "tests/"})[0] == "auto"
        assert policy.classify("sandbox:create", {})[0] == "auto"

    def test_sandbox_absolute_path_arg_is_hitl(self, tmp_path):
        policy = ToolPolicy(str(tmp_path), str(tmp_path))
        decision, _ = policy.classify(
            "sandbox:run_python",
            {"sandbox_id": "0" * 32, "script": "/home/alan/evil.py"})
        assert decision == "hitl"

    def test_read_and_search_tools_are_auto(self, tmp_path):
        policy = ToolPolicy(str(tmp_path), str(tmp_path))
        for tool in ("filesystem:read_file", "free_search:search", "fetch:fetch",
                     "git:git_status", "calculator:add", "skills:load"):
            assert policy.classify(tool, {})[0] == "auto"

    def test_strict_mode_restores_full_hitl(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MAS_STRICT_APPROVALS", "1")
        policy = ToolPolicy(str(tmp_path), str(tmp_path))
        assert policy.classify(
            "filesystem_code:write_file", {"path": "a.py"})[0] == "hitl"
        assert policy.classify("sandbox:run_python", {"script": "a.py"})[0] == "hitl"
        # reads stay auto even in strict mode
        assert policy.classify("filesystem:read_file", {"path": "a"})[0] == "auto"

    def test_from_registry_config_reads_confinement_roots(self, tmp_path):
        ws = tmp_path / "group-ws"
        ws.mkdir()
        cfg = tmp_path / "mcp_registry.yaml"
        cfg.write_text(yaml.safe_dump({
            "servers": {
                "filesystem_code": {
                    "transport": "stdio", "command": "/bin/true",
                    "env": {"MAS_FILESYSTEM_ROOT": str(ws)},
                },
                "sandbox": {
                    "transport": "stdio", "command": "/bin/true",
                    "env": {"MAS_SANDBOX_ROOT": str(ws)},
                },
            },
            "permissions": {},
        }), encoding="utf-8")
        policy = ToolPolicy.from_registry_config(cfg)
        assert policy.workspace_root == str(ws.resolve())
        assert policy.classify("filesystem_code:write_file", {"path": "x.py"})[0] == "auto"

    def test_from_registry_config_missing_file_fails_closed(self, tmp_path):
        policy = ToolPolicy.from_registry_config(tmp_path / "nope.yaml")
        assert policy.workspace_root is None
        assert policy.classify("filesystem_code:write_file", {"path": "x.py"})[0] == "hitl"

    def test_unsafe_path_helper(self):
        assert _is_unsafe_path("/etc/passwd")
        assert _is_unsafe_path("../x")
        assert _is_unsafe_path("C:\\Windows\\x")
        assert not _is_unsafe_path("proj/app.py")
        assert not _is_unsafe_path("a/b/c.txt")


class TestAutoApprovalAudit:
    def test_log_auto_approval_is_digest_bound(self, tmp_path):
        db = tmp_path / "orch.sqlite"
        SQLiteWorkflowStore(db)  # creates the approvals DDL
        args = {"path": "proj/app.py", "content": "print(1)"}
        aid = log_auto_approval(
            str(db), workflow_id="wf1", node_id="n1", agent_id="g:dev",
            tool_id="filesystem_code:write_file", arguments=args,
            reason="relative path confined to group workspace")
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM approvals WHERE approval_id=?", (aid,)).fetchone()
        conn.close()
        assert row["status"] == "auto_approved"
        assert row["decision"] == "policy"
        assert row["decided_by"] == "policy"
        assert row["risk_level"] == "low"
        assert row["consumed_at"]  # single-use semantics preserved
        assert json.loads(row["arguments_json"]) == args
        assert len(row["argument_digest"]) == 64

    def test_auto_rows_never_appear_as_pending(self, tmp_path):
        db = tmp_path / "orch.sqlite"
        SQLiteWorkflowStore(db)
        log_auto_approval(str(db), workflow_id="wf1", node_id="n1",
                          agent_id="g:dev", tool_id="sandbox:run_python",
                          arguments={"script": "d.py"}, reason="sandbox")
        conn = sqlite3.connect(db)
        n = conn.execute(
            "SELECT COUNT(*) FROM approvals WHERE status='pending'").fetchone()[0]
        conn.close()
        assert n == 0


# ── runner integration (fake LLM, fake registry) ─────────────────────────────

class WriteRegistry:
    """Serves one gated write tool + one read tool; records every execution."""

    def __init__(self, *, fail_writes=False):
        self.calls: list[tuple] = []
        self.fail_writes = fail_writes

    def list_for_agent(self, role):
        return [
            {"tool_id": "filesystem_code:write_file", "description": "write",
             "input_schema": {"type": "object",
                              "properties": {"path": {"type": "string"},
                                             "content": {"type": "string"}},
                              "required": ["path", "content"],
                              "additionalProperties": False}},
            {"tool_id": "filesystem:list_directory", "description": "list",
             "input_schema": {"type": "object",
                              "properties": {"path": {"type": "string"}},
                              "required": ["path"], "additionalProperties": False}},
        ]

    async def call(self, agent_id, tool_id, arguments):
        self.calls.append((tool_id, json.dumps(arguments, sort_keys=True)))
        if self.fail_writes:
            return {"is_error": True, "structured_content": {"error": "disk full"}}
        return {"is_error": False,
                "structured_content": {"ok": True, "tool": tool_id}}


def make_client(script_tools: str, steps):
    """FakeClient whose tool rounds call the tool whose fn name contains
    ``script_tools`` substring mapping handled by the caller's step tuples:
    each step is either a str (final answer) or (tool_substr, args_dict, n)."""
    class Client:
        def __init__(self):
            self.calls = []
            self.steps = list(steps)
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(create=self.create))

        async def create(self, **kwargs):
            self.calls.append(kwargs)
            step = self.steps.pop(0) if self.steps else "done"
            if isinstance(step, str):
                msg = SimpleNamespace(content=step, tool_calls=[])
            else:
                substr, args, n = step
                batch = []
                for i in range(n):
                    name = next(x["function"]["name"] for x in kwargs["tools"]
                                if substr in x["function"]["name"])
                    batch.append(SimpleNamespace(
                        id=f"c{len(self.calls)}-{i}",
                        function=SimpleNamespace(name=name,
                                                 arguments=json.dumps(args))))
                msg = SimpleNamespace(content=None, tool_calls=batch)
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    return Client()


def memory_config(tmp_path, orch_db):
    f = tmp_path / "memory.yaml"
    f.write_text(f"""
database: {tmp_path/'memory.sqlite'}
orchestration_database: {orch_db}
max_input_chars: 20000
compact_trigger_chars: 14000
keep_recent_groups: 3
summary_chars: 800
max_tool_preview_chars: 700
memory_retrieval_limit: 2
""", encoding="utf-8")
    return f


def group_registry_config(tmp_path):
    ws = tmp_path / "group-ws"
    ws.mkdir(exist_ok=True)
    cfg = tmp_path / "group_mcp_registry.yaml"
    cfg.write_text(yaml.safe_dump({
        "servers": {
            "filesystem_code": {"transport": "stdio", "command": "/bin/true",
                                "env": {"MAS_FILESYSTEM_ROOT": str(ws)}},
            "sandbox": {"transport": "stdio", "command": "/bin/true",
                        "env": {"MAS_SANDBOX_ROOT": str(ws)}},
        },
        "permissions": {},
    }), encoding="utf-8")
    return cfg


WF_TASK = "wf_lite:node_a:0"  # workflow-node mode (contains ':')


@pytest.mark.asyncio
async def test_workspace_write_auto_approved_without_suspension(tmp_path, monkeypatch):
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    monkeypatch.setenv("MAS_MCP_REGISTRY", str(group_registry_config(tmp_path)))
    monkeypatch.delenv("MAS_STRICT_APPROVALS", raising=False)
    reg = WriteRegistry()
    client = make_client("write", [
        ("filesystem_code_write_file", {"path": "app.py", "content": "print(1)"}, 1),
        "written",
    ])
    answer, used = await run_tool_loop_with_memory(
        role="coding", prompt="build it", registry=reg, client=client,
        model="fake", task_id=WF_TASK,
        config_path=memory_config(tmp_path, orch))
    assert answer == "written"
    assert used == ["filesystem_code:write_file"]
    conn = sqlite3.connect(orch)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT * FROM approvals").fetchall()]
    conn.close()
    assert len(rows) == 1
    assert rows[0]["status"] == "auto_approved"
    assert rows[0]["tool_id"] == "filesystem_code:write_file"


@pytest.mark.asyncio
async def test_outside_write_still_suspends_for_human(tmp_path, monkeypatch):
    from agent_ecosystem.orchestration.suspension import WorkflowSuspension
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    monkeypatch.setenv("MAS_MCP_REGISTRY", str(group_registry_config(tmp_path)))
    monkeypatch.delenv("MAS_STRICT_APPROVALS", raising=False)
    reg = WriteRegistry()
    client = make_client("write", [
        ("filesystem_code_write_file", {"path": "/etc/cron.d/job", "content": "x"}, 1),
    ])
    with pytest.raises(WorkflowSuspension) as exc:
        await run_tool_loop_with_memory(
            role="coding", prompt="escape", registry=reg, client=client,
            model="fake", task_id=WF_TASK,
            config_path=memory_config(tmp_path, orch))
    assert exc.value.kind == "approval"
    assert reg.calls == []  # never executed
    conn = sqlite3.connect(orch)
    row = conn.execute(
        "SELECT status, tool_id FROM approvals").fetchone()
    conn.close()
    assert row[0] == "pending"  # real HITL row awaits a human decision


@pytest.mark.asyncio
async def test_strict_mode_suspends_even_inside_workspace(tmp_path, monkeypatch):
    from agent_ecosystem.orchestration.suspension import WorkflowSuspension
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    monkeypatch.setenv("MAS_MCP_REGISTRY", str(group_registry_config(tmp_path)))
    monkeypatch.setenv("MAS_STRICT_APPROVALS", "1")
    reg = WriteRegistry()
    client = make_client("write", [
        ("filesystem_code_write_file", {"path": "app.py", "content": "x"}, 1),
    ])
    with pytest.raises(WorkflowSuspension):
        await run_tool_loop_with_memory(
            role="coding", prompt="compat", registry=reg, client=client,
            model="fake", task_id=WF_TASK,
            config_path=memory_config(tmp_path, orch))
    assert reg.calls == []


@pytest.mark.asyncio
async def test_duplicate_identical_call_is_blocked_and_cached(tmp_path, monkeypatch):
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    monkeypatch.setenv("MAS_MCP_REGISTRY", str(group_registry_config(tmp_path)))
    args = {"path": "app.py", "content": "print(1)"}
    class WorkspaceWriteRegistry(WriteRegistry):
        async def call(self, agent_id, tool_id, arguments):
            result = await super().call(agent_id, tool_id, arguments)
            (tmp_path / "group-ws" / arguments["path"]).write_text(arguments["content"])
            return result

    reg = WorkspaceWriteRegistry()
    client = make_client("write", [
        ("filesystem_code_write_file", args, 1),   # executed
        ("filesystem_code_write_file", args, 1),   # identical -> blocked
        ("filesystem_code_write_file", args, 1),   # identical -> blocked
        "finished",
    ])
    answer, used = await run_tool_loop_with_memory(
        role="coding", prompt="loop", registry=reg, client=client,
        model="fake", task_id=WF_TASK,
        config_path=memory_config(tmp_path, orch))
    assert answer == "finished"
    assert len(reg.calls) == 1          # only the first call ever executed
    assert used == ["filesystem_code:write_file"]
    db = MemoryDB(tmp_path / "memory.sqlite")
    events = db.events("coding", WF_TASK)
    assert sum(e["event_type"] == "duplicate_tool_blocked" for e in events) == 2
    # the blocked round produced no progress -> the breaker must not fire yet
    # because rounds 2/3 are all-blocked... rounds 2 and 3 have no successful
    # execution, so the no-progress breaker ends the loop before "finished".
    # Whichever path returns first, the model was never allowed to re-execute.


@pytest.mark.asyncio
async def test_no_progress_breaker_stops_all_error_rounds(tmp_path, monkeypatch):
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    monkeypatch.setenv("MAS_MCP_REGISTRY", str(group_registry_config(tmp_path)))
    reg = WriteRegistry(fail_writes=True)
    client = make_client("write", [
        ("filesystem_code_write_file", {"path": "a.py", "content": "1"}, 1),
        ("filesystem_code_write_file", {"path": "b.py", "content": "2"}, 1),
        "best-effort-summary",
    ])
    answer, used = await run_tool_loop_with_memory(
        role="coding", prompt="failing", registry=reg, client=client,
        model="fake", max_rounds=10, task_id=WF_TASK,
        config_path=memory_config(tmp_path, orch))
    # breaker fires after 2 consecutive all-error rounds: only 2 tool rounds
    # run, then the budget-exhausted summarizer produces the final answer.
    assert len(reg.calls) == 2
    assert answer == "best-effort-summary"
    db = MemoryDB(tmp_path / "memory.sqlite")
    events = db.events("coding", WF_TASK)
    assert any(e["event_type"] == "no_progress_stop" for e in events)
    assert any(e["event_type"] == "tool_budget_exhausted" for e in events)


@pytest.mark.asyncio
async def test_standalone_task_keeps_legacy_repeat_semantics(tmp_path, monkeypatch):
    """task_id without ':' (CLI smoke / legacy mode) must NOT block repeats."""
    monkeypatch.setenv("MAS_MCP_REGISTRY", str(group_registry_config(tmp_path)))
    reg = WriteRegistry()
    args = {"path": ".", "content": "x"}
    client = make_client("list", [
        ("filesystem_list_directory", {"path": "."}, 1),
        ("filesystem_list_directory", {"path": "."}, 1),
        ("filesystem_list_directory", {"path": "."}, 1),
        "ok",
    ])
    answer, used = await run_tool_loop_with_memory(
        role="coding", prompt="legacy", registry=reg, client=client,
        model="fake", task_id="standalone-1",
        config_path=memory_config(tmp_path, tmp_path / "orch.sqlite"))
    assert answer == "ok"
    assert len(reg.calls) == 3  # all repeats executed, as before


# ── prompt-level lite rules ──────────────────────────────────────────────────

def test_planner_protocol_contains_lean_rules():
    from agent_ecosystem.orchestration.planner import PLANNER_PROTOCOL
    assert "PLAN LEAN" in PLANNER_PROTOCOL
    assert "FEWEST subtasks" in PLANNER_PROTOCOL


def test_node_prompt_contains_lite_constraints():
    from agent_ecosystem.orchestration.models import Workflow, WorkflowStatus
    from agent_ecosystem.orchestration.service import render_node_prompt
    wf = Workflow(goal="g", status=WorkflowStatus.RUNNING)
    from agent_ecosystem.orchestration.models import WorkflowNode
    node = WorkflowNode(workflow_id=wf.workflow_id, plan_key="k",
                        description="d", required_capabilities=["web_search"],
                        assigned_agent="a")
    text = render_node_prompt(wf, node, [], [])
    assert "[[CLARIFY" in text          # clarification discipline survives
    assert "默认值" in text               # defaults-for-non-critical rule
    assert "委托" in text                 # no re-delegation rule


def test_team_role_prompt_wrapper_has_clarification_discipline():
    from agent_ecosystem.orchestration.team_builder import (
        AgentSpec, SkillSpec, TeamSpec, agent_definitions,
    )
    spec = TeamSpec(
        group_name="t", agent_count=1,
        agents=[AgentSpec(
            agent_id="lead", role_name="Lead",
            responsibilities=["Coordinate the work and deliver the report."],
            capabilities=["evidence_synthesis", "documentation_research"],
            tool_profile="research",
            mcp_tools=["filesystem:read_text_file", "filesystem:list_directory",
                       "filesystem:read_multiple_files", "fetch:fetch"],
            skills=[SkillSpec(name="s", description="d", instructions="i")],
        )])
    defs = agent_definitions(spec)
    prompt = defs[0]["role_prompt"]
    assert "Clarification discipline" in prompt
    assert "at most one clarification per task" in prompt
    assert "Execution efficiency" in prompt
    # teacher verbatim responsibilities still pass through untouched
    assert "Coordinate the work and deliver the report." in prompt



async def test_identical_failed_tool_is_cached_with_clear_feedback(tmp_path, monkeypatch):
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    monkeypatch.setenv("MAS_MCP_REGISTRY", str(group_registry_config(tmp_path)))
    reg = WriteRegistry(fail_writes=True)
    args = {"path": "missing.py", "content": "1"}
    client = make_client("write", [
        ("filesystem_code_write_file", args, 1),
        ("filesystem_code_write_file", args, 1),
        "reported failure",
    ])
    await run_tool_loop_with_memory(role="coding", prompt="try safely", registry=reg, client=client,
                                    model="fake", max_rounds=10, task_id=WF_TASK,
                                    config_path=memory_config(tmp_path, orch))
    assert len(reg.calls) == 1
    latest = client.calls[-1]["messages"]
    assert any("Identical call skipped" in (m.get("content") or "") for m in latest)
    assert any("disk full" in (m.get("content") or "") for m in latest)


def test_large_page_feedback_cursors_match_utf8_and_memory():
    from agent_ecosystem.memory.runner import _page_feedback
    data = "文😀\t" * 600
    for page, content_key, cursor, expected in (
        ({"start": 0, "next_start": len(data.encode()), "complete": True, "content": data,
          "size": len(data.encode())}, "content", "next_start", lambda text: len(text.encode())),
        ({"start": 0, "end": len(data), "text": data, "total_chars": len(data), "complete": True},
         "text", "end", len),
    ):
        output = _page_feedback(json.dumps({"result": page}, ensure_ascii=False), 700)
        returned = json.loads(output)["result"]
        assert len(output) <= 700
        assert returned[content_key] and returned[cursor] == expected(returned[content_key])
        assert not returned["complete"]
