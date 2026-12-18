"""Run the original teacher ZIP serially on an isolated, real HKGAI Coordinator."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
TEACHER_SHA = "e104fedbb6db46399936c69251ca2843dfa1e5845441f0a17af6e1af88cf25f2"
TERMINAL = {"completed", "partial", "failed", "cancelled"}
FOLDERS = (
    "scenario_1_software_engineering 2",
    "scenario_2_newsroom 2",
    "scenario_3_securities_fund 2",
)


def save(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def backup_db(source: Path, dest: Path) -> None:
    if source.is_file():
        with sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True) as live, sqlite3.connect(dest) as copy:
            live.backup(copy)


def snapshot(runtime: Path, out: Path, workflow_id: str, before: dict[str, str]) -> dict:
    workspace = runtime / "workspace"
    files = {}
    for path in sorted(workspace.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(workspace)
        if relative.parts[0] == "templates":
            continue
        sha = digest(path)
        files[relative.as_posix()] = sha
        if before.get(relative.as_posix()) != sha:
            target = out / "workspace" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    save(out / "workspace_index.json", {
        "all": files, "new_or_changed": {p: sha for p, sha in files.items() if before.get(p) != sha},
    })
    if (runtime / "logs").is_dir():
        shutil.copytree(runtime / "logs", out / "agent_logs", dirs_exist_ok=True)
    backup_db(runtime / "agent_memory.sqlite", out / "agent_memory.sqlite")
    totals: Counter = Counter()
    db_path = out / "agent_memory.sqlite"
    if db_path.is_file():
        with sqlite3.connect(db_path) as db:
            for kind, raw in db.execute(
                "SELECT event_type,payload_json FROM task_events WHERE task_id LIKE ? ORDER BY id",
                (workflow_id + ":%",),
            ):
                totals[kind] += 1
                if kind == "tool_result" and json.loads(raw).get("is_error"):
                    totals["tool_errors"] += 1
                if kind == "tool_budget_exhausted" and json.loads(raw).get("reason") != "no_progress":
                    totals["actual_budget_exhausted"] += 1
    return {"files": files, "agent_events": dict(totals)}


def run_task(client: httpx.Client, group: str, goal: str, out: Path, before: dict, cap: int) -> dict:
    start = time.monotonic()
    launch = client.post(f"/groups/{group}/messages", json={"goal": goal})
    launch.raise_for_status()
    workflow = launch.json()["workflow_id"]
    print(f"{out.parent.name}/{out.name}: {workflow} started", flush=True)
    seen = set()
    waiting_since = None
    while True:
        current = client.get(f"/workflows/{workflow}").json()
        state = current["workflow"]["status"]
        events = current.get("events", [])
        for i, event in enumerate(events):
            if i not in seen and event["event_type"] in {
                "plan_validated", "node_dispatched", "node_completed", "node_partial", "node_failed",
                "scheduler_waiting_input",
            }:
                print(f"  {out.name} +{time.monotonic()-start:.1f}s {event['event_type']} "
                      f"{event.get('payload', {}).get('plan_key', '')}", flush=True)
            seen.add(i)
        approvals = client.get("/approvals", params={"workflow_id": workflow, "status": "pending"}).json()
        questions = client.get("/clarifications", params={"workflow_id": workflow}).json()
        pending = {
            "approvals": [a for a in approvals if a.get("status") == "pending"],
            "clarifications": [q for q in questions if q.get("status") == "pending"],
        }
        if any(pending.values()):
            if waiting_since is None:
                waiting_since = time.monotonic()
                save(out / "human_input_pending.json", pending)
                print(f"  {out.name} is waiting for actual user input; see {out/'human_input_pending.json'}", flush=True)
        else:
            waiting_since = None
        if state in TERMINAL:
            break
        if time.monotonic() - start > cap or (waiting_since and time.monotonic() - waiting_since > 300):
            client.post(f"/workflows/{workflow}/cancel")
            state = "WAITING_INPUT" if waiting_since else "TIMED_OUT"
            break
        time.sleep(2)
    wall = round(time.monotonic() - start, 2)
    save(out / "workflow.json", current)
    save(out / "approvals.json", client.get("/approvals", params={"workflow_id": workflow}).json())
    save(out / "clarifications.json", client.get("/clarifications", params={"workflow_id": workflow}).json())
    (out / "result.md").write_text(current["workflow"].get("final_result") or "", encoding="utf-8")
    runtime = ROOT / "mcp_workspace/sandboxes" / group
    traces = snapshot(runtime, out, workflow, before)
    result = {"workflow_id": workflow, "status": state, "wall_s": wall,
              "metrics": current["workflow"].get("metrics", {}), **traces}
    save(out / "metrics.json", result)
    print(f"{out.parent.name}/{out.name}: {state.upper()} in {wall:.2f}s", flush=True)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scenarios", nargs="+", type=int, choices=(1, 2, 3), default=[1, 2, 3])
    parser.add_argument("--port", type=int, default=18000)
    parser.add_argument("--task-timeout", type=int, default=1200)
    args = parser.parse_args()
    if digest(args.zip) != TEACHER_SHA:
        raise SystemExit("Teacher ZIP fingerprint differs")
    env = dict(os.environ)
    env.pop("MAS_STRICT_APPROVALS", None)
    for line in (ROOT / ".env.hkgai.bak").read_text().splitlines():
        key, _, value = line.partition("=")
        if key in {"OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL"}:
            env[key] = value.strip()
    if not env.get("OPENAI_API_KEY") or not env.get("OPENAI_BASE_URL", "").startswith("https://api1.hkgai.net/"):
        raise SystemExit("No configured real HKGAI endpoint")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    config = yaml.safe_load((ROOT / "config/orchestration.yaml").read_text())
    config.update(orchestration_database=str(out / "orchestration.sqlite"), events_file=str(out / "events.jsonl"))
    config_path = out / "orchestration.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    save(out / "run.json", {"started": datetime.now().astimezone().isoformat(),
                           "zip_sha256": TEACHER_SHA, "backend": "HKGAI",
                           "model": env["OPENAI_MODEL"],
                           "git": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()})
    code = ("import sys, uvicorn; from agent_ecosystem.coordinator import create_app; "
            "from agent_ecosystem.orchestration.service import build_default_service; "
            "uvicorn.run(create_app(build_default_service(config_path=sys.argv[1])), "
            "host='127.0.0.1', port=int(sys.argv[2]), log_level='info')")
    with (out / "coordinator.log").open("wb") as log:
        process = subprocess.Popen([sys.executable, "-c", code, str(config_path), str(args.port)],
                                   cwd=ROOT, env=env, stdout=log, stderr=log)
        try:
            return run_scenarios(process, args, out)
        finally:
            process.terminate()
            process.wait(timeout=20)


def run_scenarios(process: subprocess.Popen, args: argparse.Namespace, out: Path) -> int:
    progress = {}
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", timeout=30) as client, ZipFile(args.zip) as zipped:
        for _ in range(80):
            if process.poll() is not None:
                raise RuntimeError("Isolated Coordinator stopped during startup")
            try:
                if client.get("/health").status_code == 200:
                    break
            except httpx.ConnectError:
                pass
            time.sleep(.25)
        for number in args.scenarios:
            folder = FOLDERS[number - 1]
            scenario = out / f"scenario_{number}"
            scenario.mkdir()
            team_prompt = zipped.read(f"{folder}/01_role_initialization.md").decode("utf-8-sig")
            (scenario / "team.md").write_text(team_prompt, encoding="utf-8")
            group = None
            try:
                group_start = time.monotonic()
                response = client.post("/groups/plan", json={"prompt": team_prompt}, timeout=300)
                save(scenario / "team_proposal.json", response.json())
                response.raise_for_status()
                proposal = response.json()
                group = proposal["group_id"]
                provision = client.post("/groups/provision", json={"group_id": group, "confirmed": True}, timeout=180)
                provision.raise_for_status()
                save(scenario / "provision.json", provision.json())
                assert len(provision.json()["agents"]) == 4
                print(f"S{number} {group}: 4 agents in {time.monotonic()-group_start:.1f}s", flush=True)
                before = {}
                for task_number, md in ((1, "02_task_1.md"), (2, "03_task_2.md")):
                    task = scenario / f"task{task_number}"
                    task.mkdir()
                    text = zipped.read(f"{folder}/{md}").decode("utf-8-sig")
                    (goal,) = re.findall(r"^\x60{3}text[ \t]*\r?\n(.*?)\r?\n\x60{3}", text, re.M | re.S)
                    (task / "goal.txt").write_text(goal, encoding="utf-8")
                    result = run_task(client, group, goal, task, before, args.task_timeout)
                    before = result["files"]
                    progress[f"S{number}T{task_number}"] = result
                    save(out / "results.json", progress)
                    if result["status"] in {"WAITING_INPUT", "TIMED_OUT"}:
                        break
            except (httpx.HTTPError, AssertionError, ValueError, KeyError) as exc:
                save(scenario / "failure.json", {"type": type(exc).__name__, "error": str(exc)})
                print(f"S{number} blocked: {type(exc).__name__}: {exc}", flush=True)
            finally:
                if group:
                    client.delete(f"/groups/{group}", timeout=30)
    return 0 if len(progress) == 2 * len(args.scenarios) and all(
        item["status"] == "completed" for item in progress.values()
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
