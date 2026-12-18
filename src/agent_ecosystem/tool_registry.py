"""MCP Tool Registry MVP: discovery, agent-specific allowlists and dispatch.

Uses the high-level MCP Python SDK v2 Client. Each call opens and closes its
own connection — deliberately: abandoned persistent sessions deadlock event
loop teardown (async generator shutdown waits on orphaned stdio children), so
session lifetime stays bound to a single request. The expensive part (tool
DISCOVERY, which spawns every server once) is cached instead: refresh() is a
no-op while a successfully discovered catalog is held, and the registry
instance itself is cached per agent process (tool_agent._shared_mcp_registry),
so a workflow no longer re-spawns all MCP servers on every A2A dispatch.

This is a trusted-process library, NOT a secure network Gateway or an
authenticated identity provider.
"""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jsonschema import validate
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from agent_ecosystem.workspace import confined_path, group_path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _expand(value: Any) -> str:
    """Expand ``$VAR``/``${VAR}`` and ``~`` in stdio command/args so the registry
    config stays portable across machines instead of hardcoding one user's home."""
    s = str(value)
    root = str(_repo_root())
    for placeholder in ("$HOME/projects/multi-agent-system", "/home/alan/projects/multi-agent-system"):
        s = s.replace(placeholder, root)
    if s == "~":
        s = str(Path.home())
    elif s.startswith("~/") or s.startswith("~\\"):
        s = str(Path.home() / s[2:])
    if "$HOME" in s:
        s = s.replace("$HOME", str(Path.home()))
    s = os.path.expandvars(s)
    # A registry copied from another checkout may point at its virtualenv
    # interpreter; fall back to the interpreter running this process.
    norm = s.replace("\\", "/")
    if "/.venv/" in norm and norm.rsplit("/", 1)[-1] in {"python", "python.exe"} and not Path(s).exists():
        return sys.executable
    return s


@dataclass(frozen=True)
class ToolRecord:
    tool_id: str
    server_id: str
    name: str
    description: str
    input_schema: dict[str, Any]


class ToolRegistry:
    def __init__(self, config_path: str | Path = "config/mcp_registry.yaml"):
        config = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
        self.servers: dict[str, dict[str, Any]] = config.get("servers", {})
        if "artifacts" in self.servers and not self.servers["artifacts"].get("env", {}).get("MAS_ARTIFACTS_ROOT"):
            del self.servers["artifacts"]
        self.permissions: dict[str, list[str]] = config.get("permissions", {})
        self.tools: dict[str, ToolRecord] = {}
        self.server_errors: dict[str, str] = {}

    def _client(self, server_id: str) -> Client:
        cfg = self.servers[server_id]
        if cfg.get("transport") == "http":
            return Client(cfg["url"])
        if cfg.get("transport") == "stdio":
            env = cfg.get("env")
            if server_id == "artifacts" and "MAS_AGENT_ID" in os.environ:
                env = {**(env or {}), "MAS_AGENT_ID": os.environ["MAS_AGENT_ID"]}
            command = _expand(cfg["command"])
            args = [_expand(a) for a in cfg.get("args", [])]
            if os.name == "nt" and command in {"/bin/bash", "bash", "sh"}:
                # Scripts are POSIX bash; on Windows run them through Git Bash.
                command = shutil.which("bash") or r"C:\Program Files\Git\bin\bash.exe"
                args = [Path(a).as_posix() if str(a).lower().endswith(".sh") else a for a in args]
                if env:
                    env = {k: (Path(v).as_posix() if isinstance(v, str) and len(v) > 2 and v[1] == ":" else v)
                           for k, v in env.items()}
            return Client(
                StdioServerParameters(
                    command=command,
                    args=args,
                    env=env,
                )
            )
        raise ValueError(f"Invalid transport for {server_id}: {cfg.get('transport')!r}")

    async def refresh(self, force: bool = False) -> dict[str, str]:
        """Discover all tools. Offline servers produce errors, never stale grants.

        Cached: once a discovery pass succeeded, later refresh() calls return
        the stored errors without re-spawning any server (lite execution —
        every A2A request used to pay full discovery cost). Pass force=True
        to re-discover explicitly."""
        if self.tools and not force:
            return self.server_errors
        catalog: dict[str, ToolRecord] = {}
        errors: dict[str, str] = {}
        for server_id in self.servers:
            try:
                async with self._client(server_id) as client:
                    cursor: str | None = None
                    seen_cursors: set[str] = set()
                    while True:
                        page = await client.list_tools(cursor=cursor)
                        for t in page.tools:
                            tool_id = f"{server_id}:{t.name}"
                            catalog[tool_id] = ToolRecord(
                                tool_id=tool_id,
                                server_id=server_id,
                                name=t.name,
                                description=t.description or "",
                                input_schema=t.input_schema,
                            )
                        cursor = page.next_cursor
                        if cursor is None:
                            break
                        if cursor in seen_cursors:
                            raise RuntimeError("Repeated tool-list cursor from MCP server")
                        seen_cursors.add(cursor)
            except Exception as exc:
                errors[server_id] = f"{type(exc).__name__}: {exc}"
                # Do not expose partially discovered tools from an unhealthy server.
                catalog = {k: v for k, v in catalog.items() if v.server_id != server_id}
        self.tools = catalog
        self.server_errors = errors
        return errors

    def list_for_agent(self, agent_id: str) -> list[dict[str, Any]]:
        allowed = set(self.permissions.get(agent_id, []))
        return [
            {
                "tool_id": t.tool_id,
                "description": t.description,
                "input_schema": t.input_schema,
            }
            for t in sorted(self.tools.values(), key=lambda x: x.tool_id)
            if t.tool_id in allowed
        ]

    async def call(
        self, agent_id: str, tool_id: str, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        """In-process enforcement for trusted callers; agent_id isn't authentication."""
        if tool_id not in set(self.permissions.get(agent_id, [])):
            raise PermissionError(f"{agent_id!r} is not allowed to call {tool_id!r}")
        record = self.tools.get(tool_id)
        if record is None:
            raise KeyError(f"Tool not discovered: {tool_id} (call refresh first)")
        validate(instance=arguments, schema=record.input_schema)
        if record.server_id in {"filesystem", "filesystem_code"}:
            root = self.servers[record.server_id].get("env", {}).get("MAS_FILESYSTEM_ROOT")
            if root:
                workspace = Path(root)
                if "path" in arguments:
                    target = group_path(workspace, arguments["path"])
                    arguments = {**arguments, "path": str(target)}
                    if tool_id == "filesystem_code:write_file":
                        target.parent.mkdir(parents=True, exist_ok=True)
                elif "paths" in arguments:
                    arguments = {**arguments, "paths": [
                        str(group_path(workspace, path)) for path in arguments["paths"]
                    ]}
        if record.server_id == "git":
            root = self.servers["git"].get("env", {}).get("MAS_GROUP_GIT_ROOT")
            if root and "repo_path" in arguments:
                repo = confined_path(Path(root), arguments["repo_path"])
                arguments = {**arguments, "repo_path": str(repo)}
        async with self._client(record.server_id) as client:
            result = await client.call_tool(record.name, arguments)
        return {
            "tool_id": tool_id,
            "is_error": bool(result.is_error),
            "structured_content": result.structured_content,
            "content": [block.model_dump(mode="json", exclude_none=True) for block in result.content],
        }

    async def aclose(self) -> None:
        """Compatibility hook: nothing persistent to release (per-call sessions)."""
        return None
