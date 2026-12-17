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
        monkeypatch.setenv("MAS_SHARED_ROOT", str(ws))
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
    ra, rb = asyncio.run(asyncio.gather(
        sbx.run_python(a, "pa.py"), sbx.run_python(b, "pb.py")))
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
