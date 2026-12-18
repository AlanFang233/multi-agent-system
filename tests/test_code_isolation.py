from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import yaml

from agent_ecosystem import mcp_isolation
from agent_ecosystem.orchestration import team_builder as teams
from agent_ecosystem.orchestration.group_service import GroupAgent
from agent_ecosystem.tool_registry import ToolRegistry

ROOT = Path(__file__).resolve().parents[1]


def test_static_configs_and_scripts_prevent_source_exposure():
    mcp_cfg = yaml.safe_load((ROOT / "config/mcp_registry.yaml").read_text(encoding="utf-8"))
    git_cfg = mcp_cfg["servers"]["git"]
    assert git_cfg["args"] == ["-m", "agent_ecosystem.mcp_isolation", "run-git"]
    assert "--repository" not in " ".join(git_cfg["args"])
    assert "artifacts" in mcp_cfg["servers"]

    code_fs_script = (ROOT / "scripts/start_code_filesystem_mcp.sh").read_text(encoding="utf-8")
    assert "$ROOT/src" not in code_fs_script
    assert "$ROOT/tests" not in code_fs_script
    assert "--confine-roots" in code_fs_script
    assert "mcp_isolation validate-fs" in code_fs_script

    fs_script = (ROOT / "scripts/start_filesystem_mcp.sh").read_text(encoding="utf-8")
    assert fs_script.startswith("#!/usr/bin/env bash")
    assert "--read-only" in fs_script
    assert "--confine-roots" in fs_script
    assert "mcp_isolation validate-fs" in fs_script
    assert "mcp_workspace/shared" in fs_script

    git_audit_skill = (ROOT / "skills/coding/git-audit/SKILL.md").read_text(encoding="utf-8")
    assert "/home/alan_fang" not in git_audit_skill

    for script_name in ("start_filesystem_mcp.sh", "start_code_filesystem_mcp.sh"):
        res = subprocess.run(
            ["bash", "-n", str(ROOT / "scripts" / script_name)],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr


def test_validate_workspace_root_boundaries(tmp_path):
    project = tmp_path / "proj"
    (project / "src").mkdir(parents=True)
    (project / "tests").mkdir()
    (project / ".env").write_text("SECRET=1\n", encoding="utf-8")
    workspace = project / "mcp_workspace"
    sandboxes = workspace / "sandboxes"
    demo_group = sandboxes / "demo"
    demo_ws = demo_group / "workspace"
    demo_ws.mkdir(parents=True)
    (demo_group / "manifest.json").write_text("{}", encoding="utf-8")
    git_ws = workspace / "git_workspace"
    git_ws.mkdir()

    assert mcp_isolation.validate_workspace_root(demo_ws, project_root=project) == demo_ws.resolve()
    assert mcp_isolation.validate_workspace_root(git_ws, project_root=project) == git_ws.resolve()

    symlink_escape = workspace / "leak_src"
    symlink_escape.symlink_to(project / "src")

    for bad in (
        project,
        project / "src",
        project / "tests",
        project / ".env",
        workspace,
        sandboxes,
        demo_group,
        Path("../src"),
        demo_ws / ".." / ".." / ".." / "src",
        symlink_escape,
    ):
        with pytest.raises(ValueError):
            mcp_isolation.validate_workspace_root(bad, project_root=project)


def test_prepare_isolated_git_repo_rejects_host_git_escape(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=str(project), check=True)
    demo_ws = project / "mcp_workspace" / "sandboxes" / "demo" / "workspace"
    demo_ws.mkdir(parents=True)

    repo = mcp_isolation.prepare_isolated_git_repo(demo_ws, project_root=project)
    assert repo == demo_ws.resolve()
    assert (repo / ".git").is_dir()

    toplevel = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert Path(toplevel).resolve() == repo

    # Symlink .git pointing to host .git must be rejected.
    sym_ws = project / "mcp_workspace" / "sandboxes" / "sym" / "workspace"
    sym_ws.mkdir(parents=True)
    (sym_ws / ".git").symlink_to(project / ".git")
    with pytest.raises(ValueError, match="symlink"):
        mcp_isolation.prepare_isolated_git_repo(sym_ws, project_root=project)

    # File .git (gitdir pointer) pointing to host .git must be rejected.
    ptr_ws = project / "mcp_workspace" / "sandboxes" / "ptr" / "workspace"
    ptr_ws.mkdir(parents=True)
    (ptr_ws / ".git").write_text(f"gitdir: {project / '.git'}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="gitdir"):
        mcp_isolation.prepare_isolated_git_repo(ptr_ws, project_root=project)


def test_team_bundle_isolates_git_mcp_server(tmp_path):
    (tmp_path / "config").mkdir()
    for name in (
        "mcp_registry.yaml",
        "agent_registry.yaml",
        "capability_catalog.yaml",
        "coordinator_skills.yaml",
    ):
        shutil.copyfile(ROOT / "config" / name, tmp_path / "config" / name)
    shutil.copytree(ROOT / ".trae/skills", tmp_path / ".trae/skills")

    agent = GroupAgent(
        agent_id="auditor",
        role_name="Code Auditor",
        role_prompt="Audit isolated workspace git state.",
        capabilities=["git_audit", "evidence_synthesis"],
        tool_profile="coding",
        mcp_tools=["git:git_status", "git:git_show", "git:git_log", "artifacts:save"],
        skills=[{
            "name": "audit-flow",
            "description": "Audit workspace repo",
            "instructions": "Inspect isolated workspace only.",
        }],
    )
    bundle_dir = teams.write_bundle("git-iso", [agent], 8100, tmp_path)
    mcp = yaml.safe_load((bundle_dir / "mcp_registry.yaml").read_text(encoding="utf-8"))
    assert "git" in mcp["servers"]
    assert mcp["servers"]["git"]["args"] == ["-m", "agent_ecosystem.mcp_isolation", "run-git"]
    assert mcp["servers"]["git"]["env"]["MAS_GROUP_GIT_ROOT"] == str(bundle_dir / "workspace")
    assert mcp["servers"]["artifacts"]["env"]["MAS_ARTIFACTS_ROOT"] == str(bundle_dir / "workspace" / "artifacts")


async def test_live_git_mcp_cannot_read_host_project_source(tmp_path):
    sandboxes = ROOT / "mcp_workspace" / "sandboxes"
    sandboxes.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pytest-git-iso-", dir=sandboxes) as temp_group:
        isolated_ws = Path(temp_group) / "workspace"
        isolated_ws.mkdir()
        (isolated_ws / "note.txt").write_text("isolated\n", encoding="utf-8")

        # 1. Group mode: MAS_GROUP_GIT_ROOT set (ToolRegistry confined_path + isolated server)
        group_reg_path = tmp_path / "group_mcp_registry.yaml"
        group_reg_path.write_text(
            yaml.safe_dump({
                "servers": {
                    "git": {
                        "transport": "stdio",
                        "command": sys.executable,
                        "args": ["-m", "agent_ecosystem.mcp_isolation", "run-git"],
                        "env": {"MAS_GROUP_GIT_ROOT": str(isolated_ws)},
                    }
                },
                "permissions": {
                    "coding": ["git:git_status", "git:git_show", "git:git_log"],
                },
            }),
            encoding="utf-8",
        )

        group_registry = ToolRegistry(group_reg_path)
        assert await group_registry.refresh() == {}

        with pytest.raises(ValueError):
            await group_registry.call("coding", "git:git_status", {"repo_path": str(ROOT)})

        iso_show_host_path = await group_registry.call(
            "coding",
            "git:git_show",
            {"repo_path": ".", "revision": "HEAD:src/agent_ecosystem/coordinator.py"},
        )
        assert iso_show_host_path["is_error"] is True

        iso_status = await group_registry.call(
            "coding",
            "git:git_status",
            {"repo_path": "."},
        )
        assert iso_status["is_error"] is False
        text = " ".join(c.get("text", "") for c in iso_status["content"])
        assert "coordinator.py" not in text
        assert "src/" not in text

        # 2. Server-level confinement without MAS_GROUP_GIT_ROOT (MAS_GIT_REPO_ROOT only)
        server_reg_path = tmp_path / "server_mcp_registry.yaml"
        server_reg_path.write_text(
            yaml.safe_dump({
                "servers": {
                    "git": {
                        "transport": "stdio",
                        "command": sys.executable,
                        "args": ["-m", "agent_ecosystem.mcp_isolation", "run-git"],
                        "env": {"MAS_GIT_REPO_ROOT": str(isolated_ws)},
                    }
                },
                "permissions": {
                    "coding": ["git:git_status", "git:git_show", "git:git_log"],
                },
            }),
            encoding="utf-8",
        )

        server_registry = ToolRegistry(server_reg_path)
        assert await server_registry.refresh() == {}

        host_show = await server_registry.call(
            "coding",
            "git:git_show",
            {"repo_path": str(ROOT), "revision": "HEAD:src/agent_ecosystem/coordinator.py"},
        )
        assert host_show["is_error"] is True
