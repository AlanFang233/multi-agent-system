"""REAL cross-sandbox integration tests for the Group shared workspace
(Final Fix P0). Each test drives the actual sandbox MCP server functions,
which launch real Docker containers with the group layout:

    mcp_workspace/sandboxes/<gid>/workspace/            <- shared root (RO mount /workspace)
    mcp_workspace/sandboxes/<gid>/workspace/<hex>/      <- per-agent sandbox (RO mount /work)
    mcp_workspace/sandboxes/<gid>/workspace/artifacts/  <- artifact handoff dir

Host-side file writes simulate what filesystem_code does for an agent
(filesystem_code is confined to the same workspace root); the assertions are
about what a DIFFERENT agent's container can see and do.

Skipped automatically when Docker is unavailable.
"""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from agent_ecosystem import sandbox_mcp_server as sbx

PROJECT_ROOT = Path(sbx.__file__).resolve().parents[2]
SANDBOX_BASE = PROJECT_ROOT / "mcp_workspace" / "sandboxes"


def _docker_ok() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        r = subprocess.run(["docker", "info"], capture_output=True, timeout=20)
        return r.returncode == 0
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _docker_ok(), reason="Docker unavailable")


@pytest.fixture
def group_env(tmp_path, monkeypatch):
    made = []

    def _make(tag: str):
        gid = f"test-finalfix-{tag}-{uuid.uuid4().hex[:8]}"
        ws = SANDBOX_BASE / gid / "workspace"
        (ws / "artifacts").mkdir(parents=True)
        made.append(SANDBOX_BASE / gid)
        return gid, ws

    state = {"g1": _make("g1"), "g2": _make("g2")}

    def use(which: str):
        gid, ws = state[which]
        monkeypatch.setenv("MAS_SANDBOX_ROOT", str(ws))
        return gid, ws

    use("g1")
    yield state, use
    for d in made:
        shutil.rmtree(d, ignore_errors=True)


def _host_write(ws: Path, sandbox_id: str, name: str, content: str) -> None:
    """Simulate an agent's filesystem_code write into its sandbox dir."""
    (ws / sandbox_id / name).write_text(content, encoding="utf-8")


def test_cross_sandbox_read_and_exec(group_env):
    """Dev's file (sandbox A) is readable AND executable from QA's container (B)."""
    state, use = group_env
    gid, ws = use("g1")
    a = sbx.create()["sandbox_id"]
    b = sbx.create()["sandbox_id"]
    _host_write(ws, a, "devlib.py", "VALUE = 41 + 1\n")
    _host_write(ws, a, "data.txt", "shared-payload-123\n")
    _host_write(ws, b, "runner.py", (
        "import sys, pathlib\n"
        f"sys.path.insert(0, '/workspace/{a}')\n"
        "import devlib\n"
        "print('VALUE', devlib.VALUE)\n"
        f"print('DATA', pathlib.Path('/workspace/{a}/data.txt').read_text().strip())\n"
    ))
    out = asyncio.run(sbx.run_python(b, "runner.py"))
    assert out["success"] is True, out["stderr"]
    assert "VALUE 42" in out["stdout"]
    assert "DATA shared-payload-123" in out["stdout"]


def test_shared_mount_is_read_only(group_env):
    state, use = group_env
    gid, ws = use("g1")
    b = sbx.create()["sandbox_id"]
    _host_write(ws, b, "writer.py", (
        "try:\n"
        "    open('/workspace/evil.txt', 'w').write('x')\n"
        "    print('WRITE_OK')\n"
        "except OSError as e:\n"
        "    print('WRITE_BLOCKED', e.__class__.__name__)\n"
    ))
    out = asyncio.run(sbx.run_python(b, "writer.py"))
    assert out["success"] is True
    assert "WRITE_BLOCKED" in out["stdout"] and "WRITE_OK" not in out["stdout"]
    assert not (ws / "evil.txt").exists()


def test_run_python_keeps_cli_args_separate_from_shared_script(group_env):
    _, use = group_env
    _, ws = use("g1")
    sandbox_id = sbx.create()["sandbox_id"]
    _host_write(ws, sandbox_id, "cli.py", (
        "import pathlib,sys\n"
        "assert sys.argv[1:] == ['--data-file', '/tmp/report.json']\n"
        "pathlib.Path('/tmp/report.json').write_text('ok')\n"
        "print(pathlib.Path('/tmp/report.json').read_text())\n"
    ))
    out = asyncio.run(sbx.run_python(sandbox_id, "/workspace/" + sandbox_id + "/cli.py",
                                     arguments=["--data-file", "/tmp/report.json"]))
    assert out["success"] and out["stdout"].strip() == "ok"
    assert not (ws / "report.json").exists()
    with pytest.raises(ValueError):
        asyncio.run(sbx.run_python(sandbox_id, "cli.py --data-file /tmp/report.json"))


def test_group_isolation_between_groups(group_env):
    """A container of group2 must not see group1's sandbox files."""
    state, use = group_env
    gid1, ws1 = use("g1")
    a = sbx.create()["sandbox_id"]
    _host_write(ws1, a, "secret.txt", "group1-only\n")
    gid2, ws2 = use("g2")
    c = sbx.create()["sandbox_id"]
    _host_write(ws2, c, "spy.py", (
        "import pathlib\n"
        f"p = pathlib.Path('/workspace/{a}/secret.txt')\n"
        "print('FOUND' if p.exists() else 'ABSENT')\n"
    ))
    out = asyncio.run(sbx.run_python(c, "spy.py"))
    assert out["success"] is True
    assert "ABSENT" in out["stdout"]


def test_traversal_and_bad_ids_rejected(group_env):
    state, use = group_env
    gid, ws = use("g1")
    b = sbx.create()["sandbox_id"]
    _host_write(ws, b, "ok.py", "print('fine')\n")
    with pytest.raises(ValueError):
        asyncio.run(sbx.run_python(b, "../ok.py"))
    with pytest.raises(ValueError):
        asyncio.run(sbx.run_python(b, "/etc/passwd"))
    with pytest.raises(ValueError):
        asyncio.run(sbx.run_python("deadbeef", "ok.py"))


def test_files_persist_across_containers(group_env):
    state, use = group_env
    gid, ws = use("g1")
    b = sbx.create()["sandbox_id"]
    _host_write(ws, b, "step1.py", "print('run-one')\n")
    r1 = asyncio.run(sbx.run_python(b, "step1.py"))
    _host_write(ws, b, "step2.py", "print('run-two')\n")  # written between runs
    r2 = asyncio.run(sbx.run_python(b, "step2.py"))
    assert r1["success"] and r2["success"]
    assert "run-one" in r1["stdout"] and "run-two" in r2["stdout"]


def test_concurrent_agents_do_not_clobber(group_env):
    state, use = group_env
    gid, ws = use("g1")
    a = sbx.create()["sandbox_id"]
    b = sbx.create()["sandbox_id"]
    _host_write(ws, a, "pa.py", "print('agent-a')\n")
    _host_write(ws, b, "pb.py", "print('agent-b')\n")
    async def run_both():
        return await asyncio.gather(sbx.run_python(a, "pa.py"), sbx.run_python(b, "pb.py"))

    ra, rb = asyncio.run(run_both())
    assert ra["success"] and rb["success"]
    assert "agent-a" in ra["stdout"] and "agent-b" in rb["stdout"]


def test_artifacts_visible_inside_containers(group_env, monkeypatch):
    """Published artifacts (host artifacts dir) are readable in any container
    of the same group."""
    from agent_ecosystem import artifact_mcp_server as art
    state, use = group_env
    gid, ws = use("g1")
    monkeypatch.setenv("MAS_ARTIFACTS_ROOT", str(ws / "artifacts"))
    monkeypatch.setenv("MAS_AGENT_ID", f"{gid}:research")
    art.save("research-brief.md", "# brief\nlong " * 100)
    b = sbx.create()["sandbox_id"]
    _host_write(ws, b, "reader.py", (
        "import pathlib\n"
        "t = pathlib.Path('/workspace/artifacts/research-brief.md').read_text()\n"
        "print('LEN', len(t))\n"
    ))
    out = asyncio.run(sbx.run_python(b, "reader.py"))
    assert out["success"] is True, out["stderr"]
    assert f"LEN {len('# brief\nlong ' * 100)}" in out["stdout"]

# This exercises A2A JSON-RPC and role-specific MCP calls; only model replies
# and the HTTP transport between the in-process apps are substituted.
async def test_dev_to_qa_a2a_mcp_docker_workflow(group_env, tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    import httpx

    from agent_ecosystem import a2a_delegate, a2a_server
    from agent_ecosystem.memory.runner import run_tool_loop_with_memory
    from agent_ecosystem.orchestration.assignment import AgentCapabilityCard
    from agent_ecosystem.orchestration.group_service import GroupAgent
    from agent_ecosystem.orchestration.service import WorkflowService
    from agent_ecosystem.orchestration.sqlite_store import SQLiteWorkflowStore
    from agent_ecosystem.orchestration.team_builder import write_bundle
    from agent_ecosystem.tool_registry import ToolRegistry
    from orchestration_support import FakePlanner

    _, use = group_env
    gid, workspace = use("g1")
    dev, qa, lead = (f"{gid}:{name}" for name in ("dev", "qa", "lead"))
    agents = [
        GroupAgent(dev, "Developer", "Implement.", ["file_editing"], "coding",
                   mcp_tools=["sandbox:create", "sandbox:run_python",
                              "filesystem_code:write_file", "git:git_status"]),
        GroupAgent(qa, "QA", "Verify.", ["sandbox_execution"], "coding",
                   mcp_tools=["sandbox:create", "sandbox:run_pytest", "artifacts:read_workspace"]),
        GroupAgent(lead, "Lead", "Summarize.", ["evidence_synthesis"], "research",
                   mcp_tools=["filesystem:read_text_file"]),
    ]
    runtime = write_bundle(gid, agents, 8100)
    monkeypatch.setenv("MAS_MCP_REGISTRY", str(runtime / "mcp_registry.yaml"))
    monkeypatch.delenv("MAS_STRICT_APPROVALS", raising=False)
    orch = SQLiteWorkflowStore(tmp_path / "workflows.sqlite")
    monkeypatch.setenv("MAS_ORCHESTRATION_DATABASE", str(orch.path))
    monkeypatch.setenv("MAS_AGENT_ID", qa)
    registry = ToolRegistry(runtime / "mcp_registry.yaml")
    assert not await registry.refresh()
    with pytest.raises(PermissionError):
        await registry.call(lead, "sandbox:create", {})
    with pytest.raises(PermissionError):
        await registry.call(qa, "filesystem_code:write_file", {"path": "forged.py", "content": "x"})

    # An independent group registry is denied both absolute paths and symlink escapes.
    other_gid, other_ws = use("g2")
    other_rt = write_bundle(other_gid, [agents[-1]], 8100)
    other = ToolRegistry(other_rt / "mcp_registry.yaml")
    assert not await other.refresh()
    (other_ws / "outside.txt").write_text("group two")
    (workspace / "escape.txt").symlink_to(other_ws / "outside.txt")
    for path in (str(other_ws / "outside.txt"), "../memory.yaml", "escape.txt"):
        with pytest.raises(ValueError):
            await registry.call(lead, "filesystem:read_text_file", {"path": path})
    with pytest.raises(ValueError):
        await registry.call(dev, "git:git_status", {"repo_path": str(other_ws)})
    with pytest.raises(ValueError):
        await other.call(f"{other_gid}:lead", "filesystem:read_text_file",
                         {"path": str(workspace / "booking.py")})

    created = {}

    def scripted_client(role, prompt):
        async def model(**kwargs):
            tools = [json.loads(m["content"]) for m in kwargs["messages"] if m["role"] == "tool"]
            calls = []

            def call(tool, **args):
                fn = next(spec["function"]["name"] for spec in kwargs["tools"]
                          if spec["function"]["name"].endswith(tool))
                calls.append(SimpleNamespace(id=f"c{len(tools)}-{len(calls)}",
                                             function=SimpleNamespace(name=fn,
                                                                      arguments=json.dumps(args))))

            text = "DELIVERABLE_STATUS: COMPLETED\nBooking tool and QA results are in the workspace."
            if role == lead:
                assert "tools" not in kwargs
            if role in (dev, qa) and not tools:
                if role == qa:
                    assert "[WORKSPACE HANDOFFS]" in prompt and '"integrity": "verified"' in prompt
                call("sandbox_create")
                text = None
            elif role == dev and len(tools) == 1:
                created[dev] = tools[0]["result"]["sandbox_id"]
                call("filesystem_code_write_file", path="booking.py", content="def available(): return True\n")
                call("filesystem_code_write_file", path="/workspace/tests/test_booking.py",
                     content="from booking import available\n\ndef test_available():\n    assert available()\n")
                text = None
            elif role == qa and len(tools) == 1:
                created[qa] = tools[0]["result"]["sandbox_id"]
                assert created[dev] != created[qa]
                handoffs = json.loads(prompt.split("[WORKSPACE HANDOFFS]\n", 1)[1].split("\n\n", 1)[0])
                booking = next(x for x in handoffs if x["path"] == "booking.py")
                call("artifacts_read_workspace", path=booking["path"], expected_sha256=booking["sha256"])
                text = None
            elif role == qa and len(tools) == 2:
                assert tools[-1]["result"]["content"] == "def available(): return True\n"
                call("sandbox_run_pytest", sandbox_id=created[qa], target="/workspace/tests/test_booking.py -v")
                text = None
            elif role == qa:
                outcome = tools[-1]["result"]
                assert outcome["success"] and "1 passed" in outcome["stdout"]
                text = "QA ran the developer's test in an independent Docker container: 1 passed."
            elif role == dev:
                assert all(not t["is_error"] for t in tools)
                text = "Developed booking.py and test_booking.py."
            msg = SimpleNamespace(content=text, tool_calls=calls)
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=model)))

    async def fake_model_agent(role, prompt, **kw):
        return await run_tool_loop_with_memory(
            role=role, prompt=prompt, registry=registry, client=scripted_client(role, prompt),
            model="fake", task_id=kw["task_id"], parent_task_id=kw["parent_task_id"],
            max_rounds=kw["max_tool_calls"], extension_rounds=kw["extension_rounds"],
            summary_only=kw["summary_only"],
            system_prompt_override=kw["system_prompt_override"], config_path=runtime / "memory.yaml",
        )

    monkeypatch.setattr(a2a_server, "ask_with_tools", fake_model_agent)
    monkeypatch.setattr(a2a_server, "get_settings", lambda: SimpleNamespace(
        openai_api_key="mock", openai_base_url="http://127.0.0.1:1/v1",
    ))
    cards = [AgentCapabilityCard(a.agent_id, a.role_name, tuple(a.capabilities),
                                 f"http://{a.agent_id.split(':')[-1]}.test") for a in agents]
    apps = {c.url: a2a_server.create_app(c.agent_id, c.url, role_prompt_override="Test role")
            for c in cards}

    class LocalA2A(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            async with httpx.ASGITransport(app=apps[str(request.url).rstrip("/")]) as transport:
                return await transport.handle_async_request(request)

    monkeypatch.setattr(a2a_delegate, "httpx", SimpleNamespace(
        AsyncClient=lambda **kwargs: httpx.AsyncClient(transport=LocalA2A(), **kwargs),
    ))
    config = {"memory_database": str(runtime / "agent_memory.sqlite")}
    plan = [
        {"key": "build", "description": "Write code and tests", "kind": "coding",
         "required_capabilities": ["file_editing"], "required_files": ["booking.py", "tests/test_booking.py"]},
        {"key": "qa", "description": "Execute the developer's tests", "kind": "qa",
         "required_capabilities": ["sandbox_execution"], "depends_on": ["build"]},
    ]
    workflow = await WorkflowService(
        planner=FakePlanner(plan), config=config, store=orch, agent_cards=cards,
        provider_kind="mock",
    ).submit("Deliver tested booking code")
    assert workflow.status.value == "completed", workflow.model_dump()
    facts = workflow.metadata["deliverable_validation"]
    assert facts["issues"] == []
    assert facts["verification"][0]["checks"][0]["passed"]
    assert {f["path"] for f in facts["files"]} == {"booking.py", "tests/test_booking.py"}

    # Recreate the sandbox MCP process via the ordinary registry call and read
    # the same code/test pair again without any host copy.
    fresh = await registry.call(qa, "sandbox:create", {})
    outcome = await registry.call(qa, "sandbox:run_pytest", {
        "sandbox_id": fresh["structured_content"]["sandbox_id"],
        "target": "/workspace/tests/test_booking.py",
    })
    assert outcome["structured_content"]["success"]
    rejected = await registry.call(qa, "sandbox:run_pytest", {
        "sandbox_id": fresh["structured_content"]["sandbox_id"],
        "target": "/workspace/tests/test_booking.py --unrecognized",
    })
    assert rejected["is_error"] and "without pytest flags" in str(rejected["content"])
