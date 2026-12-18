"""Thin Group Workspace MCP tools for publishing and reading text handoffs."""
from __future__ import annotations

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:  # POSIX
    msvcrt = None
import hashlib
import json
import os
import re
import stat
import time
import uuid
from contextlib import contextmanager
from typing import Any
from pathlib import Path

from mcp.server import MCPServer

from agent_ecosystem.workspace import (
    MAX_ARTIFACT_BYTES as MAX_BYTES, WorkspaceInputError, confined_path, group_path, read_bytes,
)

mcp = MCPServer("Group Workspace Handoff")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}\Z")
SANDBOX_ID_RE = re.compile(r"[0-9a-f]{32}\Z")
MAX_READ_CHUNK = 200_000


def _root() -> Path:
    root = Path(os.environ.get("MAS_ARTIFACTS_ROOT", ""))
    if not root.is_absolute() or root.resolve() != root or root.name != "artifacts":
        raise WorkspaceInputError("Invalid group artifacts root")
    root.mkdir(exist_ok=True)
    return root


def _validate_name(name: str) -> str:
    parts = name.split("/")
    if len(name) > 240 or any(not NAME_RE.fullmatch(part) or part == "manifest.jsonl"
                             for part in parts):
        raise WorkspaceInputError("Use a filename or nested path relative to artifacts/, without traversal")
    return name


@contextmanager
def _manifest(root: Path, *, write: bool = False):
    path = confined_path(root, "manifest.jsonl")
    flags = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags | (os.O_RDWR | os.O_CREAT | os.O_APPEND if write else os.O_RDONLY),
                     0o644)
    except FileNotFoundError:
        if write:
            raise
        yield None
        return
    with os.fdopen(fd, "a+" if write else "r", encoding="utf-8") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise WorkspaceInputError("Expected a regular artifact manifest")
        locked = None
        if fcntl is not None:
            fcntl.flock(stream, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            locked = "fcntl"
        elif msvcrt is not None:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            locked = "msvcrt"
        try:
            stream.seek(0)
            yield stream
        finally:
            if locked == "fcntl":
                fcntl.flock(stream, fcntl.LOCK_UN)
            elif locked == "msvcrt":
                try:
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass


def _entries(stream) -> dict[str, dict]:
    entries = {}
    for line in stream or ():
        entry = json.loads(line)
        entries[_validate_name(entry["name"])] = entry
    return entries


def _publish(name: str, data: bytes, kind: str, source: str) -> dict[str, Any]:
    if len(data) > MAX_BYTES:
        raise WorkspaceInputError(f"Artifact exceeds {MAX_BYTES} bytes")
    root = _root()
    name = _validate_name(name.removeprefix("artifacts/"))
    target = confined_path(root, name)
    entry = {"name": name, "path": str(target), "size": len(data),
             "sha256": hashlib.sha256(data).hexdigest(), "kind": kind, "source": source,
             "produced_by": os.environ.get("MAS_AGENT_ID", "unknown-agent"),
             "created_at": time.time(), "id": uuid.uuid4().hex}
    temporary = root / f".{entry['id']}.part"
    with _manifest(root, write=True) as stream:
        try:
            previous = _entries(stream).get(name)
            if previous and target.exists():
                current = read_bytes(target, MAX_BYTES)
                if hashlib.sha256(current).hexdigest() != previous["sha256"]:
                    raise WorkspaceInputError("Published artifact version changed before update")
                fragment = data.decode("utf-8", errors="replace").strip()
                unfinished = bool(re.search(
                    r"(?i)\b(?:placeholder|todo|draft\s+in\s+progress|"
                    r"reading\s+in\s+progress|retrieval\s+in\s+progress|"
                    r"being\s+finalized|pending\s+verification|skeleton|"
                    r"save\s+(?:later|deferred))\b", fragment
                )) or bool(re.fullmatch(r"(?s)\s*#{1,6}\s+[^\n]+\s*", fragment))
                if (target.suffix.lower() in {".md", ".html"} and len(current) >= 512
                        and len(data) < min(320, len(current) // 5) and unfinished):
                    raise WorkspaceInputError(
                        "Refusing to replace a complete artifact with a short fragment; "
                        "write a complete revised document"
                    )
            target.parent.mkdir(parents=True, exist_ok=True)
            with temporary.open("xb") as output:
                output.write(data)
            os.replace(temporary, target)
            stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        except OSError as exc:
            raise WorkspaceInputError(f"Cannot save {name!r}: {exc.strerror}") from exc
        finally:
            temporary.unlink(missing_ok=True)
    return entry


@mcp.tool(structured_output=True)
def save(name: str, content: str, kind: str = "report") -> dict[str, Any]:
    """Write a complete UTF-8 document. name is relative to artifacts/ (e.g. evidence/sources.md).
    Parent directories are created; returns the saved path, size and SHA-256."""
    return _publish(name, content.encode("utf-8"), kind, "save")


@mcp.tool(structured_output=True)
def save_from_sandbox(sandbox_id: str, path: str, name: str, kind: str = "code") -> dict[str, Any]:
    """Publish a byte-exact copy when a named deliverable requires a separate copy."""
    if not SANDBOX_ID_RE.fullmatch(sandbox_id):
        raise WorkspaceInputError("sandbox_id must be a 32-hex id from sandbox:create")
    if Path(path).is_absolute():
        raise WorkspaceInputError("Expected a sandbox-relative path")
    source = confined_path(_root().parent / sandbox_id, path)
    try:
        data = read_bytes(source, MAX_BYTES)
    except OSError as exc:
        raise WorkspaceInputError(f"Unable to read sandbox file: {path}") from exc
    return _publish(name, data, kind, f"{sandbox_id}/{path}")


@mcp.tool(structured_output=True)
def list() -> dict[str, Any]:
    """List published artifacts and whether their files exist."""
    root = _root()
    with _manifest(root) as stream:
        entries = [{**entry, "present": confined_path(root, name).is_file()}
                   for name, entry in sorted(_entries(stream).items())]
    return {"artifacts_root": str(root), "count": len(entries), "artifacts": entries}


def _read(root: Path, name: str) -> bytes:
    try:
        return read_bytes(confined_path(root, name), MAX_BYTES)
    except OSError as exc:
        raise WorkspaceInputError(f"Unable to read workspace file: {name}") from exc


@mcp.tool(structured_output=True)
def info(name: str) -> dict[str, Any]:
    """Check one published artifact's live size and SHA-256 against its manifest."""
    root = _root()
    name = _validate_name(name.removeprefix("artifacts/"))
    with _manifest(root) as stream:
        entry = _entries(stream).get(name)
        data = _read(root, name)
    live = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    return {"name": name, "path": str(root / name), "live": live, "manifest": entry,
            "integrity_ok": entry is not None and all(entry.get(k) == v for k, v in live.items()),
            "in_manifest": entry is not None}


def _matches_hash(expected: str, actual: str) -> bool:
    # Full hashes are always emitted in machine handoffs; accept an explicit
    # stable prefix copied from a human-readable receipt without dropping the pin.
    return bool(re.fullmatch(r"[0-9a-fA-F]{12,64}", expected)) and actual.startswith(expected.lower())


def _segment(data: bytes, start: int, length: int, expected_sha256: str) -> dict[str, Any]:
    digest = hashlib.sha256(data).hexdigest()
    if not _matches_hash(expected_sha256, digest):
        raise WorkspaceInputError("Workspace file changed or is truncated (SHA-256 mismatch)")
    if not 0 <= start <= len(data) or length < 1:
        raise WorkspaceInputError("Invalid byte offset or length")
    if start < len(data) and data[start] & 0xC0 == 0x80:
        raise WorkspaceInputError("Start must be a UTF-8 character boundary; use next_start")
    end = min(start + min(length, MAX_READ_CHUNK), len(data))
    while end < len(data) and data[end] & 0xC0 == 0x80:
        end += 1
    return {"size": len(data), "start": start, "length": end - start,
            "next_start": end, "complete": end == len(data), "sha256": digest,
            "content": data[start:end].decode("utf-8")}


@mcp.tool(structured_output=True)
def read(name: str, start: int = 0, length: int = 2500,
         expected_sha256: str | None = None) -> dict[str, Any]:
    """Read a verified UTF-8 segment. Pass next_start and the original SHA-256 for subsequent reads."""
    root = _root()
    name = _validate_name(name.removeprefix("artifacts/"))
    with _manifest(root) as stream:
        entry = _entries(stream).get(name)
        if entry is None:
            raise WorkspaceInputError(f"No published artifact: {name}")
        data = _read(root, name)
    if len(data) != entry["size"]:
        raise WorkspaceInputError("Artifact size differs from manifest")
    if expected_sha256 is not None and not _matches_hash(expected_sha256, entry["sha256"]):
        raise WorkspaceInputError(
            f"Published artifact version changed since the handoff; current SHA-256 is {entry['sha256']}. "
            "Use artifacts:info to confirm the revision before reading."
        )
    return {"name": name, **_segment(data, start, length, entry["sha256"])}


@mcp.tool(structured_output=True)
def read_workspace(path: str, expected_sha256: str, start: int = 0, length: int = 2500) -> dict[str, Any]:
    """Read a UTF-8 segment of a group workspace file using its handoff SHA-256 and next_start."""
    root = _root().parent
    relative = group_path(root, path).relative_to(root).as_posix()
    try:
        data = _read(root, relative)
    except WorkspaceInputError as original:
        # An Artifact receipt's name omits artifacts/. Resolve that spelling
        # only when the workspace spelling has no file, and verify the same hash.
        if (root / relative).exists() or relative.startswith("artifacts/"):
            raise
        relative = f"artifacts/{relative}"
        try:
            data = _read(root, relative)
        except WorkspaceInputError:
            raise original
    return {"path": relative, **_segment(data, start, length, expected_sha256)}


@mcp.tool(structured_output=True)
def check() -> dict[str, Any]:
    """Check the live integrity of every current manifest entry."""
    root = _root()
    ok, bad, missing = [], [], []
    with _manifest(root) as stream:
        for name, entry in _entries(stream).items():
            try:
                data = _read(root, name)
            except ValueError:
                missing.append({"name": name, "manifest": entry})
                continue
            digest = hashlib.sha256(data).hexdigest()
            if digest == entry["sha256"] and len(data) == entry["size"]:
                ok.append(name)
            else:
                bad.append({"name": name, "live_sha": digest, "live_size": len(data)})
    return {"verified": len(ok), "corrupted": bad, "missing": missing,
            "integrity_ok": not bad and not missing}


if __name__ == "__main__":
    mcp.run(transport="stdio")
