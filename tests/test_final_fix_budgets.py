"""Final Fix tests: tiered node budgets, bounded extension, honest exhaustion,
deliverable check block and status marker parsing."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent_ecosystem.memory.runner import run_tool_loop_with_memory
from agent_ecosystem.memory.store import MemoryDB
from agent_ecosystem.orchestration.models import (
    Workflow, WorkflowNode, WorkflowStatus,
)
from agent_ecosystem.orchestration.service import (
    DEFAULT_CONFIG, budget_for_kind, build_deliverable_check,
    parse_deliverable_status, render_node_prompt,
)


# ── tier tables ──────────────────────────────────────────────────────────────

def test_budget_tiers_match_forensics():
    cfg = dict(DEFAULT_CONFIG)
    cfg.update({
        "node_budgets": {"implementation": 16, "verification": 14, "research": 12,
                         "writing": 12, "design": 8, "synthesis": 10},
        "node_budget_extensions": {"implementation": 4, "verification": 2,
                                   "research": 4, "writing": 4, "design": 2,
                                   "synthesis": 2, "default": 2},
        "max_node_rounds_cap": 20,
    })
    assert budget_for_kind("implementation", cfg) == (16, 4)
    assert budget_for_kind("verification", cfg) == (14, 2)
    assert budget_for_kind("research", cfg) == (12, 4)
    assert budget_for_kind("design", cfg) == (8, 2)
    assert budget_for_kind("unknown-kind", cfg) == (12, 2)  # fallback + default ext


def test_synthesis_scales_with_dependencies_and_caps():
    cfg = dict(DEFAULT_CONFIG)
    base0, _ = budget_for_kind("synthesis", cfg, dependency_count=0)
    base3, _ = budget_for_kind("synthesis", cfg, dependency_count=3)
    base9, _ = budget_for_kind("synthesis", cfg, dependency_count=9)
    assert base0 == 10 and base3 == 16 and base9 == 16  # capped


def test_hard_cap_never_exceeded():
    cfg = dict(DEFAULT_CONFIG)
    cfg["node_budgets"] = {"implementation": 50}
    cfg["node_budget_extensions"] = {"implementation": 50}
    rounds, ext = budget_for_kind("implementation", cfg)
    assert rounds == 20 and ext == 0  # cap clamps base, extension shrinks to fit


# ── runner extension behaviour ───────────────────────────────────────────────

class OneToolRegistry:
    def __init__(self, fail_from=None):
        self.calls = 0
        self.fail_from = fail_from

    def list_for_agent(self, role):
        return [{"tool_id": "filesystem_code:write_file", "description": "w",
                 "input_schema": {"type": "object",
                                  "properties": {"path": {"type": "string"},
                                                 "content": {"type": "string"}},
                                  "required": ["path", "content"],
                                  "additionalProperties": False}}]

    async def call(self, agent_id, tool_id, arguments):
        self.calls += 1
        if self.fail_from and self.calls >= self.fail_from:
            return {"is_error": True, "structured_content": {"error": "boom"}}
        return {"is_error": False, "structured_content": {"ok": self.calls}}


class ScriptedClient:
    """Returns `tool_rounds` batches of one write call each, then final text."""

    def __init__(self, tool_rounds: int):
        self.tool_rounds = tool_rounds
        self.round = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    async def create(self, **kwargs):
        if kwargs.get("tool_choice") == "none" or self.round >= self.tool_rounds:
            return SimpleNamespace(choices=[SimpleNamespace(
                message=SimpleNamespace(content="final-summary", tool_calls=[]))])
        self.round += 1
        name = next(x["function"]["name"] for x in kwargs["tools"]
                    if "write_file" in x["function"]["name"])
        tc = SimpleNamespace(id=f"c{self.round}",
                             function=SimpleNamespace(
                                 name=name,
                                 arguments=json.dumps(
                                     {"path": f"f{self.round}.py",
                                      "content": str(self.round)})))
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content=None, tool_calls=[tc]))])


def mem_cfg(tmp_path, orch):
    f = tmp_path / "memory.yaml"
    f.write_text(f"""
database: {tmp_path/'mem.sqlite'}
orchestration_database: {orch}
max_input_chars: 20000
compact_trigger_chars: 14000
keep_recent_groups: 3
summary_chars: 800
max_tool_preview_chars: 700
memory_retrieval_limit: 2
""", encoding="utf-8")
    return f


WF = "wf_b:node_n:0"


@pytest.mark.asyncio
async def test_extension_granted_once_when_progressing(tmp_path):
    from agent_ecosystem.orchestration.sqlite_store import SQLiteWorkflowStore
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    reg = OneToolRegistry()
    client = ScriptedClient(tool_rounds=30)
    answer, used = await run_tool_loop_with_memory(
        role="coding", prompt="build", registry=reg, client=client, model="fake",
        max_rounds=2, extension_rounds=2, task_id=WF,
        config_path=mem_cfg(tmp_path, orch))
    # 2 base rounds + ONE 2-round extension, then honest budget summary
    assert reg.calls == 4
    assert answer == "final-summary"
    db = MemoryDB(tmp_path / "mem.sqlite")
    types = [e["event_type"] for e in db.events("coding", WF)]
    assert types.count("budget_extended") == 1
    assert "tool_budget_exhausted" in types


@pytest.mark.asyncio
async def test_no_extension_when_stalled(tmp_path):
    from agent_ecosystem.orchestration.sqlite_store import SQLiteWorkflowStore
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    reg = OneToolRegistry(fail_from=2)  # round 2 errors -> no progress
    client = ScriptedClient(tool_rounds=30)
    await run_tool_loop_with_memory(
        role="coding", prompt="build", registry=reg, client=client, model="fake",
        max_rounds=2, extension_rounds=4, task_id=WF,
        config_path=mem_cfg(tmp_path, orch))
    assert reg.calls == 2  # extension refused
    db = MemoryDB(tmp_path / "mem.sqlite")
    types = [e["event_type"] for e in db.events("coding", WF)]
    assert "budget_extended" not in types


@pytest.mark.asyncio
async def test_extension_is_single_and_capped(tmp_path):
    from agent_ecosystem.orchestration.sqlite_store import SQLiteWorkflowStore
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    reg = OneToolRegistry()
    client = ScriptedClient(tool_rounds=50)
    await run_tool_loop_with_memory(
        role="coding", prompt="build", registry=reg, client=client, model="fake",
        max_rounds=1, extension_rounds=8, task_id=WF,
        config_path=mem_cfg(tmp_path, orch))
    assert reg.calls == 9  # 1 base + 8 extension, never a second extension


# ── deliverable check + status marker ────────────────────────────────────────

def test_build_deliverable_check_flags_tamper_missing_and_exhaustion(tmp_path):
    runtime = tmp_path / "runtime"
    ws = runtime / "workspace"
    art = ws / "artifacts"
    art.mkdir(parents=True)
    (ws / "booking.py").write_text("code", encoding="utf-8")
    (art / "good.md").write_text("ok", encoding="utf-8")
    (art / "tampered.md").write_text("original", encoding="utf-8")
    import hashlib
    entries = [
        {"name": "good.md", "sha256": hashlib.sha256(b"ok").hexdigest(), "size": 2},
        {"name": "tampered.md", "sha256": hashlib.sha256(b"original").hexdigest(),
         "size": 8},
        {"name": "gone.md", "sha256": "0" * 64, "size": 1},
    ]
    (art / "manifest.jsonl").write_text(
        "\n".join(json.dumps(e) for e in entries), encoding="utf-8")
    (art / "tampered.md").write_text("CHANGED", encoding="utf-8")

    wf = Workflow(goal="g", status=WorkflowStatus.RUNNING)
    n1 = WorkflowNode(workflow_id=wf.workflow_id, plan_key="impl",
                      description="d", required_capabilities=["coding"],
                      assigned_agent="a", kind="implementation")
    n1.metadata["budget_exhausted"] = True
    n2 = WorkflowNode(workflow_id=wf.workflow_id, plan_key="verify",
                      description="d", required_capabilities=["testing"],
                      assigned_agent="a", kind="verification")
    text = build_deliverable_check(
        [n1, n2], {"memory_database": str(runtime / "agent_memory.sqlite")})
    assert text is not None
    assert "sha256_ok=True" in text and "tampered.md" in text
    assert "sha256_ok=False" in text
    assert "MISSING artifact: gone.md" in text
    assert "booking.py" in text
    assert "nodes ended at tool budget: ['impl']" in text
    assert "verification-kind nodes:" in text


def test_build_deliverable_check_none_without_workspace(tmp_path):
    assert build_deliverable_check(
        [], {"memory_database": str(tmp_path / "nope" / "agent_memory.sqlite")}) is None


def test_synthesis_prompt_carries_check_and_marker_rule():
    wf = Workflow(goal="g", status=WorkflowStatus.RUNNING)
    node = WorkflowNode(workflow_id=wf.workflow_id, plan_key="syn",
                        description="d", required_capabilities=["evidence_synthesis"],
                        assigned_agent="a", kind="synthesis")
    node.metadata["deliverable_check"] = "workspace=/x\n- artifact a.md: 2B sha256_ok=True"
    text = render_node_prompt(wf, node, [], [])
    assert "[DELIVERABLE CHECK]" in text
    assert "DELIVERABLE_STATUS: COMPLETED | PARTIAL | FAILED" in text
    assert "sha256_ok=True" in text


def test_parse_deliverable_status():
    assert parse_deliverable_status("DELIVERABLE_STATUS: PARTIAL\n- MISSING: x") == "PARTIAL"
    assert parse_deliverable_status("noise\nDELIVERABLE_STATUS: FAILED") == "FAILED"
    assert parse_deliverable_status("all good") == "UNSPECIFIED"
    assert parse_deliverable_status(None) == "UNSPECIFIED"
