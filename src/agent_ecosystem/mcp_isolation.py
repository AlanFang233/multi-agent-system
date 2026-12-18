"""Path confinement and Git repository isolation for filesystem/git MCP servers.

Ensures agents cannot access the host project's source code (``src/``,
``tests/``, ``config/``, ``scripts/``, ``.git/``, ``.env``) or other groups'
control-plane artifacts under ``mcp_workspace/sandboxes/<group_id>/``.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

_CONTROL_PLANE_MARKERS = (
    "agent_memory.sqlite",
    "manifest.json",
    "proposal.json",
    "mcp_registry.yaml",
)


def validate_workspace_root(
    target: str | Path,
    *,
    project_root: Path = PROJECT_ROOT,
    allow_workspace_root: bool = False,
    must_exist: bool = False,
) -> Path:
    """Validate that ``target`` is an isolated workspace path inside ``mcp_workspace``.

    Rejects relative paths, ``..`` segments, symlinks anywhere along the path,
    escapes outside ``mcp_workspace``, and (by default) ``mcp_workspace`` itself,
    ``mcp_workspace/sandboxes``, or a group's control-plane root directory.
    """
    project = project_root.resolve()
    workspace_raw = project / "mcp_workspace"
    if workspace_raw.is_symlink():
        raise ValueError("mcp_workspace must not be a symlink")
    workspace = workspace_raw.resolve()
    sandboxes = workspace / "sandboxes"

    candidate = Path(target)
    if not candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError(f"Workspace path must be absolute without '..': {target!r}")

    if candidate.is_relative_to(workspace):
        rel_parts = candidate.relative_to(workspace).parts
    elif candidate.is_relative_to(workspace_raw):
        rel_parts = candidate.relative_to(workspace_raw).parts
    else:
        raise ValueError(f"Workspace path escapes mcp_workspace: {target!r}")

    current = workspace_raw
    if current.is_symlink():
        raise ValueError("Workspace path must not contain symlinks")
    for part in rel_parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Workspace path must not contain symlinks")

    resolved = candidate.resolve()
    if not resolved.is_relative_to(workspace) or resolved == project:
        raise ValueError(f"Workspace path escapes mcp_workspace: {target!r}")

    if not allow_workspace_root:
        if resolved == workspace or resolved == sandboxes:
            raise ValueError(
                f"Workspace path must be a dedicated subdirectory, not {resolved}"
            )
        if resolved.parent == sandboxes and any(
            (resolved / marker).exists() for marker in _CONTROL_PLANE_MARKERS
        ):
            raise ValueError(
                f"Workspace path cannot target group control-plane root {resolved}"
            )

    if must_exist and not resolved.is_dir():
        raise ValueError(f"Workspace directory does not exist: {resolved}")

    return resolved


def prepare_isolated_git_repo(
    target: str | Path | None = None,
    *,
    project_root: Path = PROJECT_ROOT,
) -> Path:
    """Ensure an isolated Git repository exists inside ``mcp_workspace``.

    Initializes a standalone ``.git`` inside the validated target directory and
    verifies via ``git rev-parse`` (with ``GIT_CEILING_DIRECTORIES``) that Git
    never walks up into the host project repository.
    """
    project = project_root.resolve()
    workspace = project / "mcp_workspace"
    raw_target = (workspace / "git_workspace") if target is None else Path(target)
    repo = validate_workspace_root(
        raw_target,
        project_root=project,
        allow_workspace_root=False,
        must_exist=False,
    )
    repo.mkdir(parents=True, exist_ok=True)

    dot_git = repo / ".git"
    if dot_git.is_symlink():
        raise ValueError(".git must not be a symlink")
    if dot_git.exists() and not dot_git.is_dir():
        raise ValueError(".git must be a directory, not a gitdir pointer file")

    ceiling = os.pathsep.join([str(workspace), str(project)])
    git_env = {**os.environ, "GIT_CEILING_DIRECTORIES": ceiling}

    if not dot_git.exists():
        subprocess.run(
            ["git", "init", "-q"],
            cwd=str(repo),
            env=git_env,
            check=True,
            capture_output=True,
            text=True,
        )

    toplevel = Path(
        subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--show-toplevel"],
            env=git_env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    ).resolve()
    git_dir = Path(
        subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--absolute-git-dir"],
            env=git_env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    ).resolve()

    if toplevel != repo or not git_dir.is_relative_to(repo) or toplevel == project:
        raise ValueError(
            f"Git repository confinement failed: toplevel={toplevel}, git_dir={git_dir}"
        )
    return repo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MCP workspace/git isolation helper")
    sub = parser.add_subparsers(dest="command", required=True)

    fs_cmd = sub.add_parser("validate-fs", help="Validate MAS_FILESYSTEM_ROOT")
    fs_cmd.add_argument("path")

    git_cmd = sub.add_parser(
        "run-git", help="Launch mcp_server_git confined to isolated repo"
    )
    git_cmd.add_argument("--repository", default=None)

    args = parser.parse_args(argv)
    if args.command == "validate-fs":
        resolved = validate_workspace_root(args.path, must_exist=True)
        print(str(resolved))
        return 0

    if args.command == "run-git":
        raw_target = (
            args.repository
            or os.environ.get("MAS_GROUP_GIT_ROOT")
            or os.environ.get("MAS_GIT_REPO_ROOT")
            or None
        )
        repo = prepare_isolated_git_repo(raw_target)
        project = PROJECT_ROOT.resolve()
        workspace = project / "mcp_workspace"
        os.environ["GIT_CEILING_DIRECTORIES"] = os.pathsep.join(
            [str(workspace), str(project)]
        )
        os.chdir(repo)
        logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
        from mcp_server_git.server import serve

        asyncio.run(serve(repo, "stdio"))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
