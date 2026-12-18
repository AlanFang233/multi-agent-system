"""Filesystem primitives for evidence and handoff in one group workspace."""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError


class WorkspaceInputError(ToolError, ValueError):
    """An expected file/argument error safe to give to the caller."""


def confined_path(root: Path, value: str) -> Path:
    """Accept workspace-relative paths or host paths rooted at this workspace."""
    if not isinstance(value, str) or not value or "\\" in value or "\0" in value:
        raise WorkspaceInputError("Invalid workspace path")
    path = Path(value)
    if ".." in path.parts or (len(value) > 1 and value[1] == ":"):
        raise WorkspaceInputError("Traversal is forbidden")
    if not path.is_absolute():
        path = root / path
    if not path.is_relative_to(root) or path.resolve() != path:
        raise WorkspaceInputError("Path leaves the workspace or contains a symlink")
    return path


def group_path(root: Path, value: str) -> Path:
    """Resolve the same Group file from an MCP path or its Docker mount name."""
    if value == "/workspace":
        value = "."
    elif isinstance(value, str) and value.startswith("/workspace/"):
        value = value.removeprefix("/workspace/")
        if not value or value.startswith("/"):
            raise WorkspaceInputError("Expected /workspace/<group-relative path>")
    return confined_path(root, value)


def read_bytes(path: Path, limit: int) -> bytes:
    """Read only a regular file, bounded even if it grows while open."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                  | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise WorkspaceInputError(f"Expected a regular file of at most {limit} bytes")
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise WorkspaceInputError(f"File exceeds {limit} bytes")
        return data


MAX_ARTIFACT_BYTES = 2 * 1024 * 1024


def file_reference(root: Path, value: str) -> dict:
    path = group_path(root, value)
    data = read_bytes(path, MAX_ARTIFACT_BYTES)
    return {"path": path.relative_to(root).as_posix(), "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}
