"""Group-scoped Artifact Handoff MCP server (trusted, single-user).

Solves the long-text / cross-agent handoff problem without widening any
filesystem permission: every agent role (including read-only research
profiles) may publish deliverables into the group's shared
``<group workspace>/artifacts/`` directory through this server, and every
agent may read them back in segments with SHA-256 integrity verification.

Security model:
- the artifacts root comes from MAS_ARTIFACTS_ROOT (set per group by
  team_builder.write_bundle) and must be a real directory; names are
  sanitized to a flat, traversal-free filename space;
- content size is capped; nothing outside the artifacts root is ever written;
- the manifest is append-only JSONL (O_APPEND atomicity), so concurrently
  running agent processes cannot lose each other's entries;
- ``check`` re-hashes every published file so silent corruption or truncation
  is detected instead of passed downstream.

Tools: save, save_from_sandbox, list, info, read, check.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from mcp.server import MCPServer

mcp = MCPServer("Group Artifact Handoff")

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
MAX_BYTES = 2 * 1024 * 1024          # per artifact
MAX_READ_CHUNK = 200_000             # per read() call (segmented reads allowed)
SANDBOX_ID_RE = re.compile(r"^[0-9a-f]{32}\Z")


def _root() -> Path:
    configured = os.environ.get("MAS_ARTIFACTS_ROOT")
    if not configured:
        raise ValueError("MAS_ARTIFACTS_ROOT is not configured for this agent")
    root = Path(configured)
    if not root.is_absolute() or root.resolve() != root:
        raise ValueError("Artifacts root must be absolute and not symlinked")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _manifest_path(root: Path) -> Path:
    return root / "manifest.jsonl"


def _producer() -> str:
    return os.environ.get("MAS_AGENT_ID", "unknown-agent")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _validate_name(name: str) -> str:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ValueError(
            "Invalid artifact name: use a flat filename of letters, digits, "
            "dot, dash or underscore (no paths, no '..')")
    if name == "manifest.jsonl":
        raise ValueError("manifest.jsonl is reserved")
    return name


def _append_manifest(root: Path, entry: dict) -> None:
    line = json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
    with open(_manifest_path(root), "a", encoding="utf-8") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())


def _read_manifest(root: Path) -> dict[str, dict]:
    """Last entry per name wins (append-only log)."""
    out: dict[str, dict] = {}
    path = _manifest_path(root)
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        name = entry.get("name")
        if isinstance(name, str):
            out[name] = entry
    return out


def _record(root: Path, name: str, kind: str, source: str) -> dict:
    path = root / name
    entry = {
        "name": name,
        "kind": kind,
        "size": path.stat().st_size,
        "sha256": _sha256_file(path),
        "produced_by": _producer(),
        "source": source,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "id": uuid.uuid4().hex,
    }
    _append_manifest(root, entry)
    return entry


@mcp.tool()
def save(name: str, content: str, kind: str = "report") -> dict:
    """Publish a text deliverable (report, guide, analysis) into the group's
    shared artifacts directory. Returns path, size and SHA-256."""
    root = _root()
    name = _validate_name(name)
    data = content.encode("utf-8")
    if len(data) > MAX_BYTES:
        raise ValueError(f"Artifact exceeds {MAX_BYTES} bytes; split it or save from a sandbox file")
    target = root / name
    tmp = root / f".{name}.part-{uuid.uuid4().hex}"
    tmp.write_bytes(data)
    os.replace(tmp, target)
    entry = _record(root, name, kind, "save")
    return {"name": name, "path": str(target), "size": entry["size"],
            "sha256": entry["sha256"], "manifest": "appended"}


@mcp.tool()
def save_from_sandbox(sandbox_id: str, path: str, name: str, kind: str = "code") -> dict:
    """Publish an existing file from one Docker sandbox workspace into the
    shared artifacts directory (byte-exact copy, hashed)."""
    root = _root()
    name = _validate_name(name)
    if not SANDBOX_ID_RE.fullmatch(sandbox_id or ""):
        raise ValueError("sandbox_id must be a 32-hex id from sandbox:create")
    base = root.parent  # group workspace root (artifacts live in <ws>/artifacts)
    src = base / sandbox_id / path
    if not isinstance(path, str) or not path or path.startswith(("/", "\\")) \
            or ".." in Path(path).parts:
        raise ValueError("path must be relative without traversal")
    if not src.is_file():
        raise ValueError(f"Source file does not exist in sandbox: {path}")
    if src.stat().st_size > MAX_BYTES:
        raise ValueError(f"Source exceeds {MAX_BYTES} bytes")
    shutil.copyfile(src, root / name)
    entry = _record(root, name, kind, f"sandbox:{sandbox_id}/{path}")
    return {"name": name, "path": str(root / name), "size": entry["size"],
            "sha256": entry["sha256"], "source_sandbox": sandbox_id}


@mcp.tool()
def list() -> dict:
    """List published artifacts with manifest metadata and presence flags."""
    root = _root()
    entries = _read_manifest(root)
    out = []
    for name, e in sorted(entries.items()):
        present = (root / name).is_file()
        out.append({**e, "present": present})
    return {"artifacts_root": str(root), "count": len(out), "artifacts": out}


@mcp.tool()
def info(name: str) -> dict:
    """Metadata + live SHA-256/size and integrity verdict for one artifact."""
    root = _root()
    name = _validate_name(name)
    entry = _read_manifest(root).get(name)
    path = root / name
    if not path.is_file():
        raise ValueError(f"Artifact missing from disk: {name}")
    live = {"size": path.stat().st_size, "sha256": _sha256_file(path)}
    verdict = entry is None
    return {
        "name": name, "path": str(path), "live": live,
        "manifest": entry,
        "integrity_ok": (entry is not None and entry.get("sha256") == live["sha256"]
                         and entry.get("size") == live["size"]),
        "in_manifest": not verdict,
    }


@mcp.tool()
def read(name: str, start: int = 0, length: int = 20000) -> dict:
    """Read an artifact in segments (text). Returns chunk + next_start so
    long deliverables can be paged without truncation."""
    root = _root()
    name = _validate_name(name)
    path = root / name
    if not path.is_file():
        raise ValueError(f"Artifact missing from disk: {name}")
    if not isinstance(start, int) or start < 0:
        raise ValueError("start must be a non-negative integer")
    length = min(length if isinstance(length, int) and length > 0 else 20000,
                 MAX_READ_CHUNK)
    data = path.read_bytes()
    chunk = data[start:start + length].decode("utf-8", errors="replace")
    next_start = start + len(data[start:start + length])
    return {
        "name": name, "size": len(data), "start": start, "length": len(chunk),
        "complete": next_start >= len(data), "next_start": next_start,
        "sha256": _sha256_file(path), "content": chunk,
    }


@mcp.tool()
def check() -> dict:
    """Verify every manifest entry still exists on disk with matching size and
    SHA-256. Used by synthesis/verification nodes before declaring success."""
    root = _root()
    entries = _read_manifest(root)
    ok, bad, missing = [], [], []
    for name, e in entries.items():
        path = root / name
        if not path.is_file():
            missing.append({"name": name, "manifest": e})
            continue
        live_size = path.stat().st_size
        live_sha = _sha256_file(path)
        if live_size == e.get("size") and live_sha == e.get("sha256"):
            ok.append({"name": name, "sha256": live_sha, "size": live_size})
        else:
            bad.append({"name": name, "manifest_sha": e.get("sha256"),
                        "live_sha": live_sha, "manifest_size": e.get("size"),
                        "live_size": live_size})
    return {"verified": len(ok), "corrupted": bad, "missing": missing,
            "integrity_ok": not bad and not missing}


if __name__ == "__main__":
    mcp.run(transport="stdio")
