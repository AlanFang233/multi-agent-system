"""Read-only, hash-checked curation of the six retained Mid_Test runs.

Historical acceptance snapshots live outside the active demo database. The
index lists only files recorded for that exact run, and every open rechecks
the snapshot SHA-256 against its byte-exact saved Workspace.
"""

from __future__ import annotations

import json
import re
import sqlite3
import hashlib
from pathlib import Path

from agent_ecosystem.orchestration.models import WorkflowNode
from agent_ecosystem.orchestration.service import assess_core_delivery
from agent_ecosystem.workspace import confined_path, file_reference

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config" / "midtest_demo.json"
SNAPSHOTS = ROOT / "artifacts" / "final_real_acceptance"
WORDS = ROOT / "demo_results" / "word"


def _word_files(key: str, recorded: dict) -> list[dict]:
    manifest = WORDS / "manifest.json"
    if not manifest.is_file():
        return []
    result = []
    for entry in json.loads(manifest.read_text(encoding="utf-8")):
        if entry.get("case") != key:
            continue
        if recorded.get("new_or_changed", {}).get(entry.get("source")) != entry.get("source_sha256"):
            continue
        name = entry.get("word", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]+\.docx", name):
            continue
        target = WORDS / name
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == entry.get("word_sha256"):
            result.append({"source": entry["source"], "name": name,
                           "title": entry["title"], "sha256": entry["word_sha256"]})
    return result


def case_details(key: str) -> dict | None:
    catalog = json.loads(CONFIG.read_text(encoding="utf-8"))
    entry = catalog.get(key)
    if entry is None or not re.fullmatch(r"[1-3]-[12]", key):
        return None
    snapshot = (SNAPSHOTS / entry["snapshot"]).resolve()
    if not snapshot.is_relative_to(SNAPSHOTS.resolve()):
        return None
    if not (snapshot / "workflow.json").is_file():
        return None
    run = json.loads((snapshot / "workflow.json").read_text(encoding="utf-8"))
    workflow = run["workflow"]
    group_id = workflow["metadata"].get("group_id", "")
    if not re.fullmatch(r"team-[0-9a-f]{32}", group_id):
        return None
    # Each run's byte-exact snapshot stays stable when Task 2 later revises a
    # file in the live Group Workspace. The original workflow status is never
    # rewritten; the current delivery assessment is a separate field.
    workspace = snapshot / "workspace"
    recorded = json.loads((snapshot / "workspace_index.json").read_text(encoding="utf-8"))
    files = []
    for path, expected_hash in sorted(recorded.get("new_or_changed", {}).items()):
        if path == "artifacts/manifest.jsonl":
            continue
        try:
            ref = file_reference(workspace, path)
            integrity = "verified" if ref["sha256"] == expected_hash else "changed"
            files.append({**ref, "integrity": integrity})
        except (OSError, ValueError, RuntimeError):
            files.append({"path": path, "integrity": "missing_or_unreadable"})
    nodes = [WorkflowNode.model_validate(node) for node in run.get("nodes", [])]
    synthesis = next((node.result for node in nodes if node.kind == "synthesis"), None)
    assessment = assess_core_delivery(nodes, workspace, synthesis)
    metrics = json.loads((snapshot / "metrics.json").read_text(encoding="utf-8"))
    proposal = json.loads((snapshot.parent / "team_proposal.json").read_text(encoding="utf-8"))
    team = [{"id": agent.get("agent_id"), "role": agent.get("role_name")}
            for agent in proposal.get("spec", {}).get("agents", [])]
    timeline = [{"time": event.get("created_at"), "agent": "Coordinator",
                 "type": event.get("event_type"),
                 "node": event.get("payload", {}).get("plan_key")}
                for event in run.get("events", [])
                if event.get("event_type") in {"workflow_started", "plan_validated",
                    "node_dispatched", "node_completed", "node_partial", "node_failed",
                    "workflow_completed", "workflow_partial", "workflow_failed"}]
    memory_db = snapshot / "agent_memory.sqlite"
    if memory_db.is_file():
        with sqlite3.connect(f"{memory_db.as_uri()}?mode=ro", uri=True) as conn:
            for agent, kind, payload, when in conn.execute(
                "SELECT agent_id,event_type,payload_json,created_at FROM task_events "
                "WHERE task_id LIKE ? ORDER BY id LIMIT 500", (workflow["workflow_id"] + ":%",)
            ):
                if kind not in {"tool_result", "tool_budget_exhausted", "no_progress_stop"}:
                    continue
                data = json.loads(payload)
                ref = data.get("workspace_file") or {}
                timeline.append({"time": when, "agent": agent.rsplit(":", 1)[-1],
                                 "type": data.get("tool_id", kind) if kind == "tool_result" else kind,
                                 "ok": not data.get("is_error", False),
                                 "file": ref.get("path")})
    timeline.sort(key=lambda item: item.get("time") or "")
    repair = entry.get("repair")
    repair_ready = bool(repair and all(
        (ROOT / "demo_results" / "scenario_1" / name).is_file()
        for name in ("booking_system.py", "dashboard.py", "meeting_room_app.html", "web.py")
    ))
    final_status = ("completed" if assessment["assessment"] == "completed" or repair_ready
                    else assessment["assessment"])
    return {"key": key, "title": entry["title"], "snapshot": entry["snapshot"],
            "repair": repair if repair_ready else None, "app": entry.get("app"),
            "final_status": final_status,
            "workflow_id": workflow["workflow_id"], "goal": workflow["goal"],
            "status": workflow["status"], "final_result": workflow.get("final_result"),
            "delivery_assessment": assessment["assessment_label"],
            "delivery_issues": assessment["issues"],
            "delivery_warnings": assessment["warnings"],
            "core_files": assessment["required_files"],
            "wall_s": metrics.get("wall_s"), "team": team, "timeline": timeline,
            "created_at": workflow.get("created_at"), "finished_at": workflow.get("finished_at"),
            "group_id": group_id, "nodes": run.get("nodes", []),
            "events": run.get("events", []), "files": files,
            "word_files": _word_files(key, recorded)}


def case_file(key: str, path: str) -> Path | None:
    details = case_details(key)
    if details is None:
        return None
    if not any(f["path"] == path and f["integrity"] == "verified"
               for f in details["files"]):
        return None
    return confined_path(SNAPSHOTS / details["snapshot"] / "workspace", path)


def case_word(key: str, name: str) -> Path | None:
    details = case_details(key)
    if details is None or not any(w["name"] == name for w in details["word_files"]):
        return None
    return WORDS / name


def all_cases() -> list[dict]:
    return [case_details(key) for key in ("1-1", "1-2", "2-1", "2-2", "3-1", "3-2")]
