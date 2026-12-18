"""Artifact Handoff server tests (offline, tmp group workspaces)."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from agent_ecosystem import artifact_mcp_server as art


@pytest.fixture
def group_ws(tmp_path, monkeypatch):
    """Mimic a group runtime: <ws>/workspace + <ws>/workspace/artifacts."""
    ws = tmp_path / "workspace"
    (ws / "artifacts").mkdir(parents=True)
    monkeypatch.setenv("MAS_ARTIFACTS_ROOT", str(ws / "artifacts"))
    monkeypatch.setenv("MAS_AGENT_ID", "team-x:dev")
    return ws


def test_save_read_info_roundtrip(group_ws):
    out = art.save("report.md", "# hello\n" * 50, kind="report")
    assert out["size"] == len(("# hello\n" * 50).encode())
    assert out["sha256"] == hashlib.sha256(("# hello\n" * 50).encode()).hexdigest()
    r = art.read("report.md", 0, 20)
    assert r["content"] == ("# hello\n" * 50)[:20]
    assert r["complete"] is False and r["next_start"] == 20
    r2 = art.read("report.md", r["next_start"], 100000)
    assert r2["complete"] is True
    assert (r["content"] + r2["content"]) == "# hello\n" * 50
    info = art.info("report.md")
    assert info["integrity_ok"] is True and info["in_manifest"] is True


def test_complete_artifact_cannot_be_replaced_by_stub(group_ws):
    complete = "Evidence and analysis. " * 80
    original = art.save("risk.md", complete)
    with pytest.raises(ValueError, match="short fragment"):
        art.save("risk.md", "# Risk\n\nDraft in progress.")
    assert art.info("risk.md")["manifest"]["sha256"] == original["sha256"]
    assert (group_ws / "artifacts/risk.md").read_text() == complete
    revised = complete + "\nReviewed assumptions."
    assert art.save("risk.md", revised)["sha256"] == hashlib.sha256(revised.encode()).hexdigest()


def test_artifact_update_rejects_changed_disk_version(group_ws):
    art.save("brief.md", "Original source notes. " * 40)
    (group_ws / "artifacts/brief.md").write_text("changed outside publisher")
    with pytest.raises(ValueError, match="version changed"):
        art.save("brief.md", "Revised source notes. " * 40)


def test_segmented_read_covers_large_artifact(group_ws):
    body = "x" * 500_000
    art.save("big.txt", body)
    got = []
    start = 0
    while True:
        r = art.read("big.txt", start, 200_000)
        got.append(r["content"])
        if r["complete"]:
            break
        start = r["next_start"]
    assert "".join(got) == body  # no silent truncation across segments


def test_traversal_and_reserved_names_rejected(group_ws):
    for bad in ("../evil.md", "a/../../b.md", "/abs.md", "..hidden", "manifest.jsonl", ""):
        with pytest.raises(ValueError):
            art.save(bad, "x")
    with pytest.raises(ValueError):
        art.read("../etc/passwd")


def test_oversize_rejected(group_ws):
    with pytest.raises(ValueError):
        art.save("huge.txt", "y" * (2 * 1024 * 1024 + 1))


def test_missing_artifact_errors(group_ws):
    with pytest.raises(ValueError):
        art.read("nope.md")
    with pytest.raises(ValueError):
        art.info("nope.md")


def test_check_detects_tamper_and_missing(group_ws):
    art.save("a.md", "alpha")
    art.save("b.md", "beta")
    assert art.check()["integrity_ok"] is True
    (group_ws / "artifacts" / "a.md").write_text("TAMPERED", encoding="utf-8")
    (group_ws / "artifacts" / "b.md").unlink()
    res = art.check()
    assert res["integrity_ok"] is False
    assert [c["name"] for c in res["corrupted"]] == ["a.md"]
    assert [m["name"] for m in res["missing"]] == ["b.md"]


def test_save_from_sandbox_copies_bytes(group_ws, tmp_path):
    sb = group_ws / ("a" * 32)
    sb.mkdir()
    (sb / "mod.py").write_text("print('dev code')\n", encoding="utf-8")
    out = art.save_from_sandbox("a" * 32, "mod.py", "mod.py")
    assert out["sha256"] == hashlib.sha256(b"print('dev code')\n").hexdigest()
    assert (group_ws / "artifacts" / "mod.py").read_text() == "print('dev code')\n"
    with pytest.raises(ValueError):
        art.save_from_sandbox("a" * 32, "../other.py", "x.py")
    with pytest.raises(ValueError):
        art.save_from_sandbox("not-a-hex-id", "mod.py", "x.py")
    with pytest.raises(ValueError):
        art.save_from_sandbox("a" * 32, "missing.py", "x.py")


def test_manifest_is_append_only_and_concurrent_safe(group_ws):
    async def many():
        await asyncio.gather(*[
            asyncio.to_thread(art.save, f"f{i}.md", f"body {i}" * 10)
            for i in range(8)
        ])
    asyncio.run(many())
    entries = art.list()["artifacts"]
    assert len(entries) == 8 and all(e["present"] for e in entries)
    lines = (group_ws / "artifacts" / "manifest.jsonl").read_text().splitlines()
    assert len(lines) == 8  # append-only, nothing lost


def test_producer_recorded(group_ws):
    art.save("p.md", "x")
    e = art.list()["artifacts"][0]
    assert e["produced_by"] == "team-x:dev"



def test_multibyte_handoff_reassembles_original_and_refuses_replaced_version(group_ws):
    content = "这是长文😀\n" * 6000 + "最后一行"
    published = art.save("brief.md", content)
    offset, chunks = 0, []
    while offset < published["size"]:
        segment = art.read_workspace("artifacts/brief.md", published["sha256"], offset, 2499)
        assert segment["start"] == offset
        assert segment["size"] == len(content.encode("utf-8"))
        offset = segment["next_start"]
        chunks.append(segment["content"])
    assert segment["complete"] and "".join(chunks) == content
    assert hashlib.sha256("".join(chunks).encode()).hexdigest() == published["sha256"]
    art.save("brief.md", "new revision")
    with pytest.raises(ValueError):
        art.read("brief.md", expected_sha256=published["sha256"])
    with pytest.raises(ValueError):
        art.read_workspace("artifacts/brief.md", published["sha256"])


def test_handoff_refuses_truncated_and_symlinked_files(group_ws, tmp_path):
    target = tmp_path / "outside.md"
    target.write_text("private")
    published = art.save("brief.md", "complete report")
    artifact = group_ws / "artifacts" / "brief.md"
    artifact.write_text("complete")
    with pytest.raises(ValueError):
        art.read("brief.md", expected_sha256=published["sha256"])
    artifact.unlink()
    artifact.symlink_to(target)
    with pytest.raises(ValueError):
        art.read("brief.md")
    with pytest.raises(ValueError):
        art.save("brief.md", "overwrite")
    sid = "a" * 32
    sandbox = group_ws / sid
    sandbox.mkdir()
    (sandbox / "link").symlink_to(tmp_path)
    with pytest.raises(ValueError):
        art.save_from_sandbox(sid, "link/outside.md", "copy.md")
    with pytest.raises(ValueError):
        art.read_workspace(str(target), published["sha256"])
    assert target.read_text() == "private"



def test_nested_research_handoff_reassembles_long_utf8(group_ws):
    body = ("可验证证据🙂\n" * 7000) + "尾部来源"
    saved = art.save("evidence/field/notes.md", body)
    assert Path(saved["path"]) == group_ws / "artifacts/evidence/field/notes.md"
    assert art.info("artifacts/evidence/field/notes.md")["integrity_ok"]
    offset, parts = 0, []
    while offset < saved["size"]:
        segment = art.read_workspace("/workspace/artifacts/evidence/field/notes.md",
                                     saved["sha256"], start=offset, length=2100)
        parts.append(segment["content"])
        offset = segment["next_start"]
    assert "".join(parts) == body and segment["complete"]


def test_real_log_digest_prefix_and_receipt_name_round_trip(group_ws):
    saved = art.save("research/report.md", "Verified draft.")
    for result in (
        art.read("research/report.md", expected_sha256=saved["sha256"][:15]),
        art.read_workspace("research/report.md", saved["sha256"]),
    ):
        assert result["sha256"] == saved["sha256"] and result["content"] == "Verified draft."
    art.save("research/report.md", "New version.")
    with pytest.raises(ValueError, match="version changed"):
        art.read("research/report.md", expected_sha256=saved["sha256"][:15])


async def test_artifact_only_mcp_write_has_current_workflow_receipt(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import sys
    import yaml
    from agent_ecosystem.memory.runner import run_tool_loop_with_memory
    from agent_ecosystem.orchestration.service import collect_evidence
    from agent_ecosystem.tool_registry import ToolRegistry

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    db = tmp_path / "agent_memory.sqlite"
    memory = tmp_path / "memory.yaml"
    memory.write_text(yaml.safe_dump({"database": str(db)}))
    cfg = tmp_path / "mcp_registry.yaml"
    cfg.write_text(yaml.safe_dump({
        "servers": {"artifacts": {"transport": "stdio", "command": sys.executable,
                                 "args": ["-m", "agent_ecosystem.artifact_mcp_server"],
                                 "env": {"MAS_ARTIFACTS_ROOT": str(workspace / "artifacts")}}},
        "permissions": {"research": ["artifacts:save"]},
    }))
    monkeypatch.setenv("MAS_MCP_REGISTRY", str(cfg))
    registry = ToolRegistry(cfg)
    assert not await registry.refresh()
    from agent_ecosystem.memory.store import MemoryDB
    task = "wf_fixture:node_fixture:0"
    existing, _ = MemoryDB(db).save_result("research", task, "fixture", "Prior evidence source.")
    rounds = 0

    async def model(**args):
        nonlocal rounds
        rounds += 1
        calls = []
        if rounds <= 2:
            name = next(t["function"]["name"] for t in args["tools"] if "memory" in t["function"]["name"])
            calls = [SimpleNamespace(id=f"recall{rounds}", function=SimpleNamespace(
                name=name, arguments=json.dumps({"result_id": existing, "start": rounds}),
            ))]
        elif rounds == 3:
            assert args["tools"][0]["function"]["parameters"]["properties"]["name"]["enum"] == [
                "research/deck.html"
            ]
            name = next(t["function"]["name"] for t in args["tools"] if "artifacts" in t["function"]["name"])
            calls = [SimpleNamespace(id="save1", function=SimpleNamespace(name=name,
                     arguments=json.dumps({"name": "_dashboard_scan.txt", "content": "<h1>Evidence</h1>"})))]
        elif rounds in {4, 5}:
            name = next(t["function"]["name"] for t in args["tools"] if "memory" in t["function"]["name"])
            calls = [SimpleNamespace(id=f"recall{rounds}", function=SimpleNamespace(
                name=name, arguments=json.dumps({"result_id": existing, "start": rounds}),
            ))]
        else:
            assert "tools" not in args
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=calls, content="Saved."))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=model)))
    await run_tool_loop_with_memory(
        role="research", prompt="Persist a verified HTML handoff.", registry=registry,
        client=client, model="fake", task_id=task, parent_task_id="wf_fixture", config_path=memory,
        required_files=("artifacts/research/deck.html",), node_kind="writing", max_rounds=6,
    )
    evidence = collect_evidence("research", task, db)
    reference = next(e["workspace_file"] for e in evidence["tool_events"] if "workspace_file" in e)
    assert rounds == 6 and not evidence["budget_exhausted"]
    assert reference["path"] == "artifacts/research/deck.html"
    assert not (workspace / "artifacts/_dashboard_scan.txt").exists()
    assert reference["sha256"] == hashlib.sha256((workspace / reference["path"]).read_bytes()).hexdigest()


def test_planned_python_output_rejects_probe_and_non_code():
    from agent_ecosystem.memory.runner import _planned_write
    for text in ("scan v2 placeholder", '"""schema analysis only"""', "def miss("):
        with pytest.raises(ValueError):
            _planned_write(json.dumps({"path": "_scan.txt", "content": text}), "path", "dashboard.py")
    bound = json.loads(_planned_write(json.dumps({
        "path": "_scan.txt", "content": "def main():\n    return 1\n",
    }), "path", "dashboard.py"))
    assert bound["path"] == "dashboard.py" and "return 1" in bound["content"]


def test_planned_markdown_rejects_heading_plus_pending_verification_only():
    from agent_ecosystem.memory.runner import _planned_write
    for body in ("x", "initial", "# Reporting notes\n\n(initial draft in progress)",
                 "# Fact Check\n\n_Pending full source verification._",
                 "# Dossier\n\nScope: AI detector reliability. Status: draft, being extended.",
                 "draft-v0: being finalized; see next save.\n\n# Risk Assessment (draft)\n(skeleton)",
                 "PLACEHOLDER — reading in progress, do not use.\n\n# Fact-check article\n\n*Status: draft in progress.*",
                 "# Fact-Check Brief (draft — in progress)\n\nStatus: retrieval in progress.",
                 "# Claim check\n\nStatus: DRAFT — pending source fetches. Placeholder note only."):
        with pytest.raises(ValueError, match="actual initial draft"):
            _planned_write(json.dumps({"content": body}), "name", "research.md")
    longer_stub = ("# Fact-Check Report\n\n**Fact-checker:** review node\n"
                   "**Source brief:** research.md (SHA-256 verified)\n"
                   "**Status:** DRAFT — verification in progress. Do not publish until this status line is removed.\n"
                   "**Note:** This is an initial working draft; final verdicts will follow.\n"
                   "(Draft placeholder — will be completed in the same file after source verification.)")
    with pytest.raises(ValueError, match="actual initial draft"):
        _planned_write(json.dumps({"content": longer_stub}), "name", "factcheck.md")
    actual = "# Findings\n\n" + "The source confirms the date and scope. " * 5
    assert json.loads(_planned_write(json.dumps({"content": actual}), "name", "factcheck.md"))["content"] == actual


def test_python_test_placeholder_is_not_executable_delivery():
    from agent_ecosystem.memory.runner import _planned_write
    with pytest.raises(ValueError, match="executable code"):
        _planned_write(json.dumps({"content": "placeholder-to-be-replaced"}),
                       "path", "tests/test_dashboard.py")
    with pytest.raises(ValueError, match="real test"):
        _planned_write(json.dumps({"content": "import pytest\n"}),
                       "path", "tests/test_dashboard.py")


async def test_empty_summary_has_one_bounded_retry_without_tools(tmp_path):
    from types import SimpleNamespace
    from agent_ecosystem.memory.runner import run_tool_loop_with_memory

    config = tmp_path / "memory.yaml"
    config.write_text(f"database: {tmp_path / 'memory.sqlite'}")
    calls = []

    async def model(**args):
        assert "tools" not in args
        calls.append(args)
        content = None if len(calls) == 1 else "DELIVERABLE_STATUS: PARTIAL"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            tool_calls=[], content=content,
        ))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=model)))
    result, tools = await run_tool_loop_with_memory(
        role="research", prompt="Summarize from the recorded evidence.", registry=None,
        client=client, model="fake", task_id="wf_fixture:node_summary:0",
        config_path=config, summary_only=True, max_rounds=1,
    )
    assert len(calls) == 2 and tools == []
    assert result == "DELIVERABLE_STATUS: PARTIAL"
