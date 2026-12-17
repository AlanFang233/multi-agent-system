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
    def __init__(self, workspace, fail_from=None):
        self.workspace = workspace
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
        (self.workspace / arguments["path"]).write_text(arguments["content"], encoding="utf-8")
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


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    registry = tmp_path / "mcp.yaml"
    registry.write_text(
        f"servers:\n  filesystem_code:\n    env:\n      MAS_FILESYSTEM_ROOT: {root}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MAS_MCP_REGISTRY", str(registry))
    monkeypatch.delenv("MAS_STRICT_APPROVALS", raising=False)
    return root


WF = "wf_b:node_n:0"


@pytest.mark.asyncio
async def test_extension_granted_once_when_progressing(tmp_path, workspace):
    from agent_ecosystem.orchestration.sqlite_store import SQLiteWorkflowStore
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    reg = OneToolRegistry(workspace)
    client = ScriptedClient(tool_rounds=30)
    answer, used = await run_tool_loop_with_memory(
        role="coding", prompt="build", registry=reg, client=client, model="fake",
        max_rounds=2, extension_rounds=2, task_id=WF,
        config_path=mem_cfg(tmp_path, orch))
    # 2 base rounds + ONE 2-round extension, then honest budget summary
    assert reg.calls == 4
    assert answer == "final-summary"
    assert (workspace / "f4.py").read_text() == "4"
    assert sorted(p.name for p in workspace.iterdir()) == [f"f{i}.py" for i in range(1, 5)]
    db = MemoryDB(tmp_path / "mem.sqlite")
    types = [e["event_type"] for e in db.events("coding", WF)]
    assert types.count("budget_extended") == 1
    assert "tool_budget_exhausted" in types


@pytest.mark.asyncio
async def test_no_extension_when_stalled(tmp_path, workspace):
    from agent_ecosystem.orchestration.sqlite_store import SQLiteWorkflowStore
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    reg = OneToolRegistry(workspace, fail_from=2)  # round 2 errors -> no progress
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
async def test_extension_is_single_and_capped(tmp_path, workspace):
    from agent_ecosystem.orchestration.sqlite_store import SQLiteWorkflowStore
    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    reg = OneToolRegistry(workspace)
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
    assert "verification-kind nodes=[] 仅表示计划中没有独立 QA 节点" in text
    assert "workflow write integrity=verified" in text


def test_summary_only_synthesis_must_return_verdict_without_tools():
    wf = Workflow(goal="Write the verified guide", status=WorkflowStatus.RUNNING)
    node = WorkflowNode(workflow_id=wf.workflow_id, plan_key="syn",
                        description="d", required_capabilities=["evidence_synthesis"],
                        assigned_agent="a", kind="synthesis")
    node.metadata.update(summary_only=True, deliverable_check="- required files: ['artifacts/guide.md']")
    prompt = render_node_prompt(wf, node, [("review", "Verdict: PASS")], [])
    assert "Do not call tools. Respond now" in prompt
    assert "DELIVERABLE_STATUS: COMPLETED" in prompt
    assert "artifacts/guide.md" in prompt
    assert "Verdict: PASS" in prompt
    assert "directly use your own tools" not in prompt


def test_continuation_prompt_includes_existing_file_hash():
    wf = Workflow(goal="Revise the shared guide", status=WorkflowStatus.RUNNING)
    wf.metadata["existing_workspace_refs"] = [{"path": "artifacts/guide.md", "size": 120,
                                                "sha256": "a" * 64}]
    node = WorkflowNode(workflow_id=wf.workflow_id, plan_key="revise",
                        description="Revise", required_capabilities=["writing"],
                        assigned_agent="a", kind="writing")
    prompt = render_node_prompt(wf, node, [], [])
    assert "[EXISTING WORKSPACE FILES]" in prompt
    assert "artifacts/guide.md" in prompt and "a" * 64 in prompt


def test_parse_deliverable_status():
    assert parse_deliverable_status("DELIVERABLE_STATUS: PARTIAL\n- MISSING: x") == "PARTIAL"
    assert parse_deliverable_status("noise\nDELIVERABLE_STATUS: FAILED") == "FAILED"
    assert parse_deliverable_status("all good") == "UNSPECIFIED"
    assert parse_deliverable_status(None) == "UNSPECIFIED"



@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("complete", WorkflowStatus.COMPLETED),
        ("qa_skipped", WorkflowStatus.PARTIAL),
        ("qa_failed", WorkflowStatus.PARTIAL),
        ("tampered", WorkflowStatus.PARTIAL),
        ("stub", WorkflowStatus.PARTIAL),
        ("all_missing", WorkflowStatus.FAILED),
        ("budget", WorkflowStatus.PARTIAL),
        ("budget_validated", WorkflowStatus.COMPLETED),
        ("blocking", WorkflowStatus.PARTIAL),
        ("fact_check", WorkflowStatus.COMPLETED),
        ("none_markers", WorkflowStatus.COMPLETED),
    ],
)
async def test_workflow_verdict_follows_real_delivery_facts(tmp_path, mode, expected):
    from agent_ecosystem.orchestration.scheduler import DispatchOutcome
    from agent_ecosystem.orchestration.service import WorkflowService
    from agent_ecosystem.workspace import file_reference
    from orchestration_support import FakePlanner, TEST_CARDS

    ws = tmp_path / "workspace"
    ws.mkdir()
    # A file from an earlier workflow cannot satisfy a current requirement.
    (ws / "stale.md").write_text("old content")
    plan = [
        {"key": "build", "description": "write files", "kind": "implementation",
         "required_capabilities": ["file_editing"], "required_files": ["app.py", "usage.md"]},
        {"key": "qa", "description": "run tests", "kind": "verification",
         "required_capabilities": ["sandbox_execution"], "depends_on": ["build"]},
    ]
    if mode == "fact_check":
        plan[1]["required_capabilities"] = ["web_search"]
    if mode == "all_missing":
        plan[0]["required_files"] = ["app.py", "stale.md"]

    async def dispatch(node, workflow, agent_id, task_id):
        evidence = {"tool_events": []}
        if node.plan_key == "build" and mode != "all_missing":
            for idx, name in enumerate(("app.py", "usage.md"), start=1):
                (ws / name).write_text(
                    "# Usage\n\nStatus: DRAFT — content to follow.\n"
                    if mode == "stub" and name == "usage.md" else
                    ("def availability():\n    return ['Aurora']\n" if name == "app.py" else
                     "# Usage\n\nRun the program to list available rooms.\n"))
                evidence["tool_events"].append({
                    "event_id": idx, "workspace_file": file_reference(ws, name), "is_error": False,
                })
            if mode in {"budget", "budget_validated"}:
                evidence["budget_exhausted"] = True
        if node.plan_key == "qa" and mode not in {"qa_skipped", "fact_check", "budget"}:
            assert node.metadata["workspace_handoffs"] or mode == "all_missing"
            evidence["tool_events"].append({
                "event_id": 10, "tool_id": "sandbox:run_pytest",
                "verification": {"sandbox_id": "qa", "target": "test_app.py", "passed": mode != "qa_failed"},
            })
        result = "Node returned."
        if node.kind == "synthesis":
            if mode == "tampered":
                (ws / "usage.md").write_text("truncated")
            result = "DELIVERABLE_STATUS: COMPLETED\nCandidate delivery."
            if mode == "blocking":
                result += "\n- BLOCKING: Input validation is unfinished."
            if mode == "none_markers":
                result += "\n- MISSING: none\n- BLOCKING: none"
        return DispatchOutcome(node_id=node.node_id, ok=True, agent_id=agent_id,
                               result=result, evidence=evidence)

    service = WorkflowService(
        planner=FakePlanner(plan), config={"memory_database": str(tmp_path / "mem.sqlite")},
        dispatcher_factory=lambda _: dispatch, agent_cards=TEST_CARDS, provider_kind="mock",
    )
    workflow = await service.submit("Deliver working and tested code.")
    assert workflow.status == expected, workflow.model_dump()
    assert workflow.final_result.startswith(f"DELIVERABLE_STATUS: {expected.value.upper()}")
    if mode == "budget":
        assert (ws / "app.py").is_file()
    if mode == "budget_validated":
        assert "later sandbox verification passed" in workflow.final_result
        assert workflow.metadata["budget_exhausted_nodes"] == ["build"]
        build = next(n for n in service.store.list_nodes(workflow.workflow_id) if n.plan_key == "build")
        assert build.status.value == "partial"


def test_configured_budget_aliases_and_quick_research():
    from agent_ecosystem.orchestration.service import load_orchestration_config
    cfg = load_orchestration_config()
    assert budget_for_kind("coding", cfg) == (16, 4)
    assert budget_for_kind("QA", cfg) == (14, 2)
    assert budget_for_kind("writing", cfg) == (14, 4)
    assert budget_for_kind("research", cfg) == (8, 0)
    assert budget_for_kind("deep_research", cfg) == (12, 2)


@pytest.mark.parametrize("path", ["../escape.py", "/abs.py", "a/../../outside.py", "C:\\elsewhere"])
def test_plan_rejects_outside_required_files(path):
    from agent_ecosystem.orchestration.models import SubtaskSpec
    with pytest.raises(ValueError):
        SubtaskSpec(key="n", description="produce file", required_capabilities=["coding"],
                    required_files=[path])



async def test_length_finish_cannot_execute_truncated_tool_arguments(tmp_path, workspace):
    from agent_ecosystem.orchestration.service import collect_evidence
    from agent_ecosystem.orchestration.sqlite_store import SQLiteWorkflowStore

    orch = tmp_path / "orch.sqlite"
    SQLiteWorkflowStore(orch)
    registry = OneToolRegistry(workspace)
    client = ScriptedClient(tool_rounds=1)
    scripted = client.chat.completions.create

    async def finish_at_limit(**kwargs):
        response = await scripted(**kwargs)
        if kwargs.get("tool_choice") != "none":
            response.choices[0].finish_reason = "length"
        return response

    client.chat.completions.create = finish_at_limit
    await run_tool_loop_with_memory(
        role="coding", prompt="write a careful deliverable", registry=registry, client=client,
        model="fake", task_id=WF, max_rounds=4, config_path=mem_cfg(tmp_path, orch),
    )
    evidence = collect_evidence("coding", WF, tmp_path / "mem.sqlite")
    assert registry.calls == 0
    assert not list(workspace.iterdir())
    assert evidence["model_output_truncated"]
    assert not evidence["budget_exhausted"]
