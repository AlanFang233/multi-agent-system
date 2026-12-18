"""Tool approval gate: argument-aware pre-authorization + HITL fallback.

Injected into the agent's tool-call path when the agent is executing a
workflow node (x-workflow metadata present).

Lite-execution policy (default for dynamic Group agents): mutating tools are
PRE-AUTHORIZED when their exact arguments stay inside the group's isolated
workspace / Docker sandbox roots — the same confinement the MCP servers
themselves enforce (--confine-roots / MAS_SANDBOX_ROOT). Every auto decision
is written to the approvals table (status='auto_approved', decision='policy',
argument digest bound) so the audit trail is identical in shape to a human
approval. Anything outside those roots (absolute host paths, traversal,
unknown roots) still requires a real human approval via the Phase 3 suspend /
decide / replay flow, which is preserved unchanged.

Fail-closed guarantees:
- no workspace root configured  -> writes/sandbox stay HITL (legacy agents);
- MAS_STRICT_APPROVALS=1         -> every previously-high-risk call is HITL
  (compatibility mode for acceptance scripts and audits);
- read/search/analysis tools were never gated and remain auto.
"""
from __future__ import annotations

import hashlib, json, os, sqlite3, uuid
from pathlib import Path, PurePosixPath, PureWindowsPath

HIGH_RISK_TOOLS = frozenset({
    "filesystem_code:write_file",
    "filesystem_code:edit_file",
    "filesystem_code:create_directory",
    "sandbox:run_python",
    "sandbox:run_pytest",
})

WRITE_TOOLS = frozenset({
    "filesystem_code:write_file",
    "filesystem_code:edit_file",
    "filesystem_code:create_directory",
})

SANDBOX_TOOLS = frozenset({
    "sandbox:create",
    "sandbox:run_python",
    "sandbox:run_pytest",
})

def _digest(args: dict) -> str:
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_high_risk(tool_id: str) -> bool:
    return tool_id in HIGH_RISK_TOOLS


def create_approval(
    db_path: str, *,
    workflow_id: str, node_id: str, agent_id: str,
    tool_id: str, arguments: dict,
) -> str:
    """Persist a PENDING approval and return its id. The agent MUST suspend
    the A2A task (INPUT_REQUIRED) after this call and NOT execute the tool."""
    approval_id = f"approval_{uuid.uuid4().hex}"
    digest = _digest(arguments)
    conn = sqlite3.connect(db_path, timeout=10)
    conn.execute(
        """INSERT INTO approvals(approval_id, workflow_id, node_id, agent_id,
           tool_id, action, summary, arguments_json, argument_digest,
           risk_level, reason, status, created_at, expires_at, comment,
           details_json, metadata_json)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'','{}','{}')""",
        (approval_id, workflow_id, node_id, agent_id, tool_id, tool_id,
         json.dumps(arguments, ensure_ascii=False, default=str)[:2000],
         json.dumps(arguments, ensure_ascii=False, default=str),
         digest, "high", "high-risk tool requires human approval",
         "pending", _now_iso(),
         (__import__("datetime").datetime.now(__import__("datetime").timezone.utc) +
          __import__("datetime").timedelta(seconds=3600)).isoformat(),
        ),
    )
    conn.commit()
    conn.close()
    return approval_id


def check_and_consume_approval(
    db_path: str, *,
    approval_id: str, tool_id: str, arguments: dict,
    workflow_id: str, node_id: str, agent_id: str,
) -> str:
    """Validate an approval and atomically consume it if valid.
    Returns: 'approved' | 'rejected' (human said no / invalid state)
           | 'mismatch' (binding or arguments differ from what was approved)
           | 'expired' | 'pending' | 'consumed' | 'not_found'"""
    digest = _digest(arguments)
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row

    row = conn.execute(
        "SELECT * FROM approvals WHERE approval_id=?", (approval_id,)
    ).fetchone()
    if row is None:
        conn.close(); return "not_found"

    status = row["status"]
    if status == "expired":
        conn.close(); return "expired"
    if status in ("rejected", "cancelled"):
        conn.close(); return "rejected"
    if status == "pending":
        conn.close(); return "pending"
    if status != "approved":
        conn.close(); return "rejected"

    # Validate bindings — a mismatch means this call is NOT what the human
    # approved (e.g. a non-deterministic LLM regenerated different arguments):
    # fail closed and let the caller request a fresh approval.
    if row["argument_digest"] and row["argument_digest"] != digest:
        conn.close(); return "mismatch"
    if row["tool_id"] and row["tool_id"] != tool_id:
        conn.close(); return "mismatch"
    if row["workflow_id"] and row["workflow_id"] != workflow_id:
        conn.close(); return "mismatch"
    if row["node_id"] and row["node_id"] != node_id:
        conn.close(); return "mismatch"
    if row["agent_id"] and row["agent_id"] != agent_id:
        conn.close(); return "mismatch"

    # Check consumed_at (single-use)
    if row["consumed_at"] is not None:
        conn.close(); return "consumed"

    # CAS consume
    cur = conn.execute(
        "UPDATE approvals SET consumed_at=? WHERE approval_id=? AND consumed_at IS NULL",
        (_now_iso(), approval_id),
    )
    conn.commit()
    conn.close()
    return "approved" if cur.rowcount == 1 else "consumed"


def find_reusable_approval(
    db_path: str, *,
    workflow_id: str, node_id: str, agent_id: str,
    tool_id: str, arguments: dict,
) -> tuple[str, str] | None:
    """Find an unconsumed approval whose 5-way binding matches this exact call.

    Returns ``(approval_id, status)`` or ``None``. Lets a re-blocked node reuse
    the approval a human already decided on instead of accumulating duplicates
    (approved rows are preferred over pending ones)."""
    digest = _digest(arguments)
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """SELECT approval_id, status FROM approvals
           WHERE workflow_id=? AND node_id=? AND agent_id=? AND tool_id=?
             AND argument_digest=? AND consumed_at IS NULL
             AND status IN ('approved','pending')
           ORDER BY CASE status WHEN 'approved' THEN 0 ELSE 1 END,
                    created_at DESC LIMIT 1""",
        (workflow_id, node_id, agent_id, tool_id, digest),
    ).fetchone()
    conn.close()
    return (row["approval_id"], row["status"]) if row else None


# ------------------------------------------------------- lite-mode policy --


def _is_unsafe_path(value: str) -> bool:
    """True for absolute paths or any '..' traversal — those can escape the
    MCP-confined workspace, so they must never be pre-authorized."""
    if not isinstance(value, str) or not value:
        return False
    if value.startswith(("/", "\\")) or value.startswith("~"):
        return True
    if len(value) > 1 and value[1] == ":" and value[0].isalpha():
        return True  # Windows-style absolute
    try:
        parts = PurePosixPath(value.replace("\\", "/")).parts
    except (ValueError, TypeError):
        return True
    return ".." in parts


class ToolPolicy:
    """Argument-aware classifier: ('auto'|'hitl', reason) for one tool call.

    Roots come from the agent's generated MCP registry (the same values the
    filesystem/sandbox servers confine themselves to), so a call the policy
    pre-authorizes is exactly a call the MCP server would accept inside the
    group's isolated workspace.
    """

    def __init__(self, workspace_root: str | None = None,
                 sandbox_root: str | None = None, *, strict: bool = False):
        self.workspace_root = self._real(workspace_root)
        self.sandbox_root = self._real(sandbox_root)
        self.strict = strict or os.environ.get(
            "MAS_STRICT_APPROVALS", "").lower() in {"1", "true", "yes"}

    @staticmethod
    def _real(path: str | None) -> str | None:
        if not path:
            return None
        try:
            return str(Path(path).expanduser().resolve())
        except OSError:
            return None

    @classmethod
    def from_registry_config(cls, registry_path: str | Path | None) -> "ToolPolicy":
        """Read filesystem_code/sandbox confinement roots from the MCP registry
        YAML this agent process actually uses (MAS_MCP_REGISTRY for groups)."""
        path = Path(registry_path or os.environ.get(
            "MAS_MCP_REGISTRY", "config/mcp_registry.yaml"))
        workspace_root = sandbox_root = None
        try:
            import yaml
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            servers = data.get("servers", {}) if isinstance(data, dict) else {}
            fs = (servers.get("filesystem_code") or {}).get("env") or {}
            workspace_root = fs.get("MAS_FILESYSTEM_ROOT")
            sb = (servers.get("sandbox") or {}).get("env") or {}
            sandbox_root = sb.get("MAS_SANDBOX_ROOT") or workspace_root
        except (OSError, ValueError):
            pass  # unreadable config -> no roots -> fail closed to HITL
        return cls(workspace_root, sandbox_root)

    def _inside(self, root: str | None, value: str) -> bool:
        if root is None:
            return False
        candidate = self._real(value)
        return candidate is not None and (
            candidate == root or candidate.startswith(root + os.sep))

    def classify(self, tool_id: str, arguments: dict) -> tuple[str, str]:
        """Return ('auto'|'hitl', reason) for one exact tool call."""
        if self.strict:
            if tool_id in HIGH_RISK_TOOLS:
                return "hitl", "strict approval mode (MAS_STRICT_APPROVALS)"
            return "auto", "not a gated tool"
        if tool_id in WRITE_TOOLS:
            path = arguments.get("path")
            if not isinstance(path, str) or not path:
                return "hitl", "write without a valid path argument"
            if ".." in PurePosixPath(path.replace("\\", "/")).parts:
                return "hitl", "workspace path contains traversal"
            if self.workspace_root and path.startswith("/workspace/"):
                path = path.removeprefix("/workspace/")
            if _is_unsafe_path(path):
                if self._inside(self.workspace_root, path):
                    return "auto", "absolute path inside group workspace"
                return "hitl", "write outside the group workspace"
            if self.workspace_root is None:
                return "hitl", "no configured workspace root (fail closed)"
            return "auto", "relative path confined to group workspace"
        if tool_id in SANDBOX_TOOLS:
            if self.sandbox_root is None and self.workspace_root is None:
                return "hitl", "no configured sandbox root (fail closed)"
            for key, value in arguments.items():
                if (key in {"script", "target"} and isinstance(value, str)
                        and value.startswith("/workspace/") and self.sandbox_root):
                    value = value.removeprefix("/workspace/")
                elif (key in {"script", "target"} and isinstance(value, str) and
                      ".." not in PurePosixPath(value).parts and self._inside(self.sandbox_root, value)):
                    value = Path(value).resolve().relative_to(self.sandbox_root).as_posix()
                if (key in {"script", "target"} and isinstance(value, str)
                        and value.startswith("/workspace/") and self.sandbox_root):
                    value = value.removeprefix("/workspace/")
                elif (key in {"script", "target"} and isinstance(value, str) and
                      ".." not in PurePosixPath(value).parts and self._inside(self.sandbox_root, value)):
                    value = Path(value).resolve().relative_to(self.sandbox_root).as_posix()
                if isinstance(value, str) and _is_unsafe_path(value) and key != "sandbox_id":
                    return "hitl", f"sandbox argument {key!r} escapes the sandbox root"
            return "auto", "Docker-isolated sandbox confined to group workspace"
        return "auto", "read/search/analysis tool (never gated)"


def log_auto_approval(
    db_path: str, *,
    workflow_id: str, node_id: str, agent_id: str,
    tool_id: str, arguments: dict, reason: str,
) -> str:
    """Audit row for a policy-pre-authorized call: same table, same digest
    binding as a human approval, but decided by policy without suspension."""
    approval_id = f"approval_{uuid.uuid4().hex}"
    now = _now_iso()
    conn = sqlite3.connect(db_path, timeout=10)
    conn.execute(
        """INSERT INTO approvals(approval_id, workflow_id, node_id, agent_id,
           tool_id, action, summary, arguments_json, argument_digest,
           risk_level, reason, status, created_at, expires_at, decision,
           decided_at, decided_by, consumed_at, comment, details_json, metadata_json)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'','{}','{}')""",
        (approval_id, workflow_id, node_id, agent_id, tool_id, tool_id,
         json.dumps(arguments, ensure_ascii=False, default=str)[:2000],
         json.dumps(arguments, ensure_ascii=False, default=str),
         _digest(arguments), "low", reason,
         "auto_approved", now, None, "policy", now, "policy", now,
        ),
    )
    conn.commit()
    conn.close()
    return approval_id