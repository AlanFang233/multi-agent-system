#!/usr/bin/env python3
"""Mid_Test FINAL (lite acceptance): create a scenario group through the PROMPT-DRIVEN flow
(POST /groups/plan -> POST /groups/provision), embedding the teacher's
ORIGINAL role prompts VERBATIM (parsed at runtime from
artifacts/mid_test_local/teacher_source, verified identical to Mid_Test.zip).

Saves proposal / provision / manifest evidence under
artifacts/mid_test_run2/scenario_N/ and verifies verbatim passthrough of each
teacher role prompt into the activated agents' final role_prompt.

Usage:
  python scripts/run2_create_group.py --scenario 1
"""
import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
COORD = "http://127.0.0.1:8000"
TS = ROOT / "artifacts" / "mid_test_local" / "teacher_source"
RUN2 = ROOT / "artifacts" / "midtest_lightweight_final"

SCENARIOS = {
    "1": {
        "dir": "scenario_1_software_engineering 2",
        "team": "software development team",
        "agents": [
            ("lead", "Technical Lead", "research",
             ["web_search", "documentation_research", "evidence_synthesis"]),
            ("dev", "Software Developer", "coding",
             ["sandbox_execution", "python_debugging", "file_editing"]),
            ("qa", "Test Engineer", "coding",
             ["sandbox_execution", "python_debugging", "statistics"]),
            ("release", "Release Manager", "coding",
             ["git_audit", "file_editing"]),
        ],
    },
    "2": {
        "dir": "scenario_2_newsroom 2",
        "team": "newsroom team",
        "agents": [
            ("chief_editor", "Editor-in-Chief", "research",
             ["web_search", "evidence_synthesis"]),
            ("reporter", "Reporter", "research",
             ["web_search", "documentation_research"]),
            ("fact_checker", "Fact-Checker", "research",
             ["web_search", "documentation_research"]),
            ("editor", "Editor", "coding",
             ["file_editing", "evidence_synthesis"]),
        ],
    },
    "3": {
        "dir": "scenario_3_securities_fund 2",
        "team": "securities investment fund team",
        "agents": [
            ("fund_manager", "Fund Manager", "research",
             ["web_search", "evidence_synthesis"]),
            ("research", "Investment Research Analyst", "research",
             ["web_search", "documentation_research"]),
            ("risk", "Risk Manager", "analysis",
             ["statistics", "numerical_analysis"]),
            ("marketing", "Marketing Specialist", "coding",
             ["file_editing"]),
        ],
    },
}


def parse_role_prompts(md_path: Path) -> dict:
    """Parse {agent_id: verbatim role prompt} from the teacher's
    01_role_initialization.md: '## Role (id)' sections with ```text blocks."""
    text = md_path.read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(
        r"^##\s+[^\n]*\(([a-z_]+)\)\s*\n+```text\n(.*?)```",
        text, re.S | re.M,
    ):
        out[m.group(1)] = m.group(2).strip()
    return out


def build_creation_prompt(scen: dict, prompts: dict) -> str:
    lines = [
        f"Create a team of exactly 4 agents: a {scen['team']} for a multi-task "
        "collaboration engagement with a human requester.",
        "",
        "The client supplied the ORIGINAL role definitions below. For EACH agent, "
        "the `responsibilities` field MUST contain EXACTLY ONE item: the "
        "corresponding ROLE PROMPT text reproduced VERBATIM, character-for-"
        "character, with no paraphrase, splitting, reordering, additions or "
        "omissions. Use the exact agent_id and role_name given for each agent.",
        "",
    ]
    for i, (aid, role, profile, caps) in enumerate(scen["agents"], 1):
        lines += [
            f"{i}. agent_id \"{aid}\", role_name \"{role}\", "
            f"tool_profile \"{profile}\", capabilities {json.dumps(caps)}:",
            f"ROLE PROMPT (verbatim): \"{prompts[aid]}\"",
            "",
        ]
    lines += [
        "The suggested capabilities fit each tool_profile's permissions; adjust "
        "MCP tools with minimum permissions per the catalog. Design 1-4 "
        "instruction-only skills per agent appropriate to that role's duties. "
        "Keep evidence_synthesis assigned as suggested. Do not add or remove "
        "agents; do not modify the verbatim role prompt texts.",
    ]
    return "\n".join(lines)


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", required=True, choices=sorted(SCENARIOS))
    args = ap.parse_args()
    scen = SCENARIOS[args.scenario]
    out = RUN2 / f"scenario_{args.scenario}"
    out.mkdir(parents=True, exist_ok=True)

    prompts = parse_role_prompts(TS / scen["dir"] / "01_role_initialization.md")
    expected_ids = [a[0] for a in scen["agents"]]
    missing = [i for i in expected_ids if i not in prompts]
    if missing:
        print(f"FATAL: teacher role prompts missing for {missing}")
        return 2
    (out / "teacher_role_prompts.json").write_text(
        json.dumps(prompts, ensure_ascii=False, indent=2), encoding="utf-8")
    creation = build_creation_prompt(scen, prompts)
    (out / "group_creation_prompt.txt").write_text(creation, encoding="utf-8")
    print(f"creation prompt: {len(creation)} chars")

    async with httpx.AsyncClient(timeout=300) as c:
        t0 = time.time()
        r = await c.post(f"{COORD}/groups/plan", json={"prompt": creation})
        if r.status_code != 200:
            print(f"PLAN FAILED rc={r.status_code}: {r.text[:500]}")
            (out / "group_plan_error.json").write_text(
                json.dumps({"rc": r.status_code, "body": r.text[:4000]},
                           ensure_ascii=False, indent=2), encoding="utf-8")
            return 3
        plan = r.json()
        gid = plan["group_id"]
        (out / "group_proposal.json").write_text(
            json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"plan ok in {time.time()-t0:.0f}s group_id={gid} "
              f"status={plan.get('status')}")
        spec = plan["spec"]
        for a in spec["agents"]:
            print(f"  agent {a['agent_id']:<14} role={a['role_name']:<28} "
                  f"profile={a['tool_profile']} caps={a['capabilities']}")
            print(f"    responsibilities[0][:120]={a['responsibilities'][0][:120]!r}")

        r = await c.post(f"{COORD}/groups/provision",
                         json={"group_id": gid, "confirmed": True})
        if r.status_code != 200:
            print(f"PROVISION FAILED rc={r.status_code}: {r.text[:500]}")
            (out / "group_provision_error.json").write_text(
                json.dumps({"rc": r.status_code, "body": r.text[:4000]},
                           ensure_ascii=False, indent=2), encoding="utf-8")
            return 4
        prov = r.json()
        (out / "group_provision.json").write_text(
            json.dumps(prov, ensure_ascii=False, indent=2), encoding="utf-8")
        urls = prov.get("agents") or {}
        runtime = Path(prov["runtime_directory"])
        print(f"provisioned: {len(urls)} agents runtime={runtime}")

        # manifest: final role prompts actually injected into A2A servers
        manifest = json.loads((runtime / "manifest.json").read_text(encoding="utf-8"))
        (out / "group_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        # verbatim passthrough check (definitions carry the final role_prompt)
        checks = {}
        for a in manifest.get("definitions", []):
            aid = str(a.get("agent_id", "")).split(":")[-1]
            final = a.get("role_prompt", "")
            verbatim = prompts.get(aid, "")
            ok = bool(verbatim) and verbatim in final
            checks[aid] = {"verbatim_found_in_final_role_prompt": ok,
                           "final_role_prompt_chars": len(final)}
            print(f"  verbatim check {aid}: {'PASS' if ok else 'FAIL'} "
                  f"(final {len(final)} chars)")
        (out / "group_verbatim_checks.json").write_text(
            json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")

        # health check each activated agent
        health = {}
        for aid, url in urls.items():
            if isinstance(url, dict):
                url = url.get("url", "")
            try:
                rr = await c.get(f"{url}/health", timeout=10)
                health[aid.split(":")[-1]] = {"url": url, "rc": rr.status_code,
                                              "body": rr.text[:200]}
            except Exception as exc:
                health[aid.split(":")[-1]] = {"url": url, "error": str(exc)[:200]}
        (out / "group_agent_health.json").write_text(
            json.dumps(health, ensure_ascii=False, indent=2), encoding="utf-8")
        ok_all = all(v.get("rc") == 200 for v in health.values())
        print(f"agent health: {'ALL OK' if ok_all else 'PROBLEM'} {json.dumps({k: v.get('rc', v.get('error')) for k, v in health.items()})}")

        (out / "group_info.json").write_text(
            json.dumps({"group_id": gid, "scenario": args.scenario,
                        "runtime_directory": str(runtime),
                        "agent_urls": urls,
                        "verbatim_all_pass": all(
                            v["verbatim_found_in_final_role_prompt"]
                            for v in checks.values()),
                        "health_all_ok": ok_all,
                        "created_at": time.strftime("%Y-%m-%d %H:%M:%S")},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"GROUP READY: {gid}")
        return 0 if ok_all else 5


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
