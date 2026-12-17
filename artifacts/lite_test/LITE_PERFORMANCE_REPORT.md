# Lite Execution — Performance Report (2026-11-24)

Branch: `feature/lightweight-execution` (local only, not pushed)
Model: real HKGAI `t2_hkgai-v3_fp8_1m_e10` (reasoning) for all "lite" runs; baseline numbers
taken from preserved Mid_Test RUN2 logs (no baseline re-run).

## 1. Why the old architecture was slow (with measured evidence)

Baseline = RUN2 Scenario 1 Task 1, workflow `wf_8af9128d` (2026-11-23 20:02→20:55, real HKGAI):

| Symptom | Measured evidence (RUN2 logs/audit) |
|---|---|
| 53 min then FAILED | package_release died with A2A `-32603 "Request timed out."` — actually the in-agent OpenAI client `APITimeoutError` (240 s × 2 retries) bubbling through A2A; cascade-failed the remaining nodes |
| Giant LLM contexts | `config/memory.yaml` allowed **128 000 chars** per request, 8 000-char tool previews, 10 recent groups kept → single HKGAI calls exceeded 240 s; the earlier "fix" (60 s→240 s + retry) only lengthened the wait |
| Approval storm | **27 HITL approvals**; every `write_file` / `run_python` suspended the A2A task → WAITING_INPUT → decide → re-dispatch → `batch_replay` (event counts: 7+9+11 suspend/replay cycles) |
| Per-call MCP churn | ToolRegistry was rebuilt on **every A2A request** and re-spawned **every stdio MCP server per tool call** (npx/uvx cold starts) — 36 dispatches × ~6 servers + 108 calls × spawn |
| Duplicate work | dev rewrote `booktool.py` 3×, `e2e_cli.py` 3×, re-wrote `schema.sql`/`booking_engine.py` in a second node; `write_usage_guide` exhausted its tool budget |
| Serial long chain | 8-node DAG, effectively serial (clarify→design→implement×2→verify→guide→package→synthesis) |
| Non-critical clarification pauses | 1 clarification, ~7.5 min human wait (room count / cancel policy — non-critical defaults existed) |
| A2A dispatch budget burn | 36 A2A calls for 8 nodes — resume dispatches dominated |

Same-day attempt `wf_f9a5c100` failed identically after 33 min (design node, same `-32603`).

## 2. What was removed / bypassed (default path)

1. **Approval storm removed**: argument-bound `ToolPolicy` pre-authorizes writes inside the
   group workspace and Docker-sandbox runs (the same roots the MCP servers confine themselves
   to), writing `auto_approved` audit rows with the exact argument digest. Outside-root writes,
   traversal, unknown roots → still full HITL (suspend/decide/replay untouched).
   `MAS_STRICT_APPROVALS=1` restores legacy gating (verified: PD e2e 15/15 in strict mode,
   including reject→FAILED with zero executions).
2. **MCP churn removed**: per-process ToolRegistry cache + cached discovery; per-call
   connections kept (persistent sessions were tried and reverted — they deadlock loop teardown).
3. **Context bloat removed**: 128K→56K chars, previews 8K→4K, 4 recent groups, 6K summary.
4. **Duplicate/no-progress waste removed**: identical call #2 (writes/reads) or #3
   (sandbox/a2a) returns the cached result with a corrective note; 2 consecutive all-fail /
   all-blocked rounds end the loop with an honest best-effort summary. Workflow-node mode only.
5. **Serial long chains removed**: PLAN LEAN planner rules (fewest subtasks, real deps only,
   skip unneeded stages) + `max_subtasks 6`, `max_depth 5`.
6. **Clarification pauses reduced**: role prompts + node constraints instruct defaults for
   non-critical parameters (assumptions must be recorded); [[CLARIFY]] only for blocking /
   safety / rights questions, ≤1 per task. The real human clarification channel is unchanged.
7. **Timeout redesign**: LLM 120 s × 1 retry (was 240 s × 2); node 900 s; deadline 3600 s;
   A2A budget 64; per-node tool budget 12 rounds. On budget/timeout the loop saves results and
   reports gaps — never fakes success.

Memory: `reflect()` is rule-based (no LLM) and runs only at task completion — it never blocked
the main chain and was kept. Group identity / role prompts / workspace / task checkpoints /
verified memories all persist per group, so Task 1→Task 2 reuse the same context.

## 3. New default execution flow

```
user prompt ──► Coordinator /groups/plan (1 LLM call: roles+capabilities+tools+skills at once)
            ──► /groups/provision (spawn 1 A2A process per role, group registries)
            ──► /groups/{id}/messages (goal)
                    └─ planner: 1 LLM call → lean DAG (2–4 subtasks + synthesis)
                       scheduler: parallel where independent
                       each node: 1 A2A dispatch → agent tool loop
                          (auto-approved safe tools, duplicate blocking, 12-round budget)
                       synthesis node: evidence-grounded final report
            ──► result + artifacts in group workspace (persist for the next task)
```

## 4. Files changed (branch `feature/lightweight-execution`)

| Commit | Files |
|---|---|
| `9839e6f` | `orchestration/tool_policy.py` (ToolPolicy + log_auto_approval), `memory/runner.py` (policy gate, duplicate cache, no-progress breaker), `tool_registry.py` (cached discovery), `tool_agent.py` (registry cache, 120 s), `orchestration/{planner,service,team_builder}.py` (lean rules/constraints/clarification discipline), `config/{memory,orchestration}.yaml`, `cli.py` (demo), `scripts/demo_{start,stop}.sh`, `tests/test_lite_execution.py` (+24 tests) |
| `d5b032d` | `cli.py` (workflow-scoped HITL polling, DELETE), `orchestration/sqlite_store.py` (**pre-existing bug**: metrics_json never read back → all persisted workflows showed zero metrics) |
| `e8d5d12` | `service.py` (dep cap 4000, no-wander + write-early rules), `memory.yaml` (preview 4000), `orchestration.yaml` (budget 12) — after S2 Task 1 attempt 1 showed writer starvation |

Untouched: A2A runtime, MCP registry/servers, Agent Skills, Docker sandbox, group/team
builder mechanics, HITL suspend/replay machinery, scheduler, SQLite persistence.

## 5. Measured results (real HKGAI, 2026-11-24)

| Metric | Baseline S1T1 (old) | Test A (lite) | S2 Task1 att.1 | S2 Task1 att.2 | S2 Task2 (same group) |
|---|---|---|---|---|---|
| Wall time | 53 min → **FAILED** | **4.2 min → COMPLETED** | 9.9 min → completed (quality gap) | **6 min 51 s → COMPLETED** | **6 min 56 s → COMPLETED** |
| Nodes (completed/total) | 6/8 | 3/3 | 5/5 | 4/4 | 5/5 |
| LLM calls (est.) | 77 | ~22 (19 tool rounds) | — | 36 | 52 |
| Tool executions | 108 | 45 | — | 45 | 97 events |
| A2A calls / retries | 36 / 1 | 3 / 0 | — | 4 / 0 | 5 / 0 |
| HITL approvals (human) | **27** | **0** | 0 | **0** (5 auto audit rows) | **0** (1 auto audit row) |
| Clarifications | 1 (~7.5 min wait) | 0 | 0 | 0 | 0 |
| Timeouts / cascades | 2× A2A -32603, cascade fail | 0 | 0 | 0 | 0 |
| Parallelism | ~none (serial chain) | n/a | serial | serial (true deps) | **2 parallel research branches** (522 s exec in 414 s wall) |
| Outcome quality | failed before release | real sandbox-verified CLI tool | honest GAP flagged | publishable article, source URL live-verified | rigorous fact-check, citations verified |

Test B detail (teacher Scenario 2 verbatim, group `team-3318c1b2132742c8adf1f22cb85f4511`):
- Team: 4 agents (chief-editor / reporter / fact-checker / editor), teacher role prompts
  verbatim in all 4 final role prompts (content-verified), plan call 34 s.
- Task 1 (`wf_e2d14612`): HKUST mandatory AI Common Core story. Deliverables:
  `final-report-web-article.md`, `adaptations-short-form.md`, `pull-quotes-and-key-facts.md`,
  `README-ai-common-core-package.md`. **Independent check PASS**: source
  `hkustprovost.hkust.edu.hk/haic-horizon` live; quoted sentence matches verbatim;
  single-sourced claims explicitly flagged in the article.
- Task 2 (`wf_62f38257`, same group → context/workspace/memory inherited): fact-check of
  AI-detector reliability claim → `factcheck-ai-writing-detectors.md`. Verdict "Mostly False"
  with confidence split; **independent check PASS**: arXiv:2304.02819 / 2306.15666 real,
  figures (61.22 % FPR, 91 TOEFL essays, 18/91 unanimous) match the published study;
  unverified items explicitly marked "not endorsed".
- 3 of 5 Task-2 nodes ended via the 12-round budget with best-effort summaries
  (`tool_budget_exhausted` is a clean, honest termination — output quality unaffected).

Evidence: `artifacts/lite_test/` (Test A), `artifacts/mid_test_run2/scenario_2/`
(Task 1 attempt1 under `attempt1_budget_gap/`, attempt2 + Task 2 at top level, incl.
driver logs, events jsonl, audit json, approvals, copied workspaces).

## 6. Commands (PowerShell → WSL)

```powershell
# 1. start coordinator (real model; add nothing for mock)
wsl.exe -d Ubuntu -- bash -lc "cd ~/projects/multi-agent-system && bash scripts/demo_start.sh --real"
# 2+3+4+5. one terminal: plan team -> provision -> submit task -> live view -> result
wsl.exe -d Ubuntu -- bash -lc "cd ~/projects/multi-agent-system && ./.venv/bin/python -m agent_ecosystem.cli demo --team-file <team.txt> --task-file <task.txt>"
#    (flags: --yes skip confirm, --auto-approve unattended, --group <id> reuse team, --stop-group cleanup)
# separate helpers
wsl.exe -d Ubuntu -- bash -lc "cd ~/projects/multi-agent-system && ./.venv/bin/python -m agent_ecosystem.cli status <wf_id>"
wsl.exe -d Ubuntu -- bash -lc "cd ~/projects/multi-agent-system && ./.venv/bin/python -m agent_ecosystem.cli approvals"
# 6. stop everything
wsl.exe -d Ubuntu -- bash -lc "cd ~/projects/multi-agent-system && bash scripts/demo_stop.sh"
```
Tip: run inside Windows Terminal with UTF-8 (`chcp 65001`) or the WSL shell to avoid
GBK mojibake of CJK output (data on disk is correct UTF-8).
