"""Artifact Handoff server tests (offline, tmp group workspaces)."""
from __future__ import annotations

import asyncio
import hashlib
import json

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
    for bad in ("../evil.md", "a/b.md", "/abs.md", "..hidden", "manifest.jsonl", ""):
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
    sb = group_ws / "sb1234"
    sb.mkdir()
    (sb / "mod.py").write_text("print('dev code')\n", encoding="utf-8")
    out = art.save_from_sandbox("sb1234", "mod.py", "mod.py")
    assert out["sha256"] == hashlib.sha256(b"print('dev code')\n").hexdigest()
    assert (group_ws / "artifacts" / "mod.py").read_text() == "print('dev code')\n"
    with pytest.raises(ValueError):
        art.save_from_sandbox("sb1234", "../other.py", "x.py")
    with pytest.raises(ValueError):
        art.save_from_sandbox("not-a-hex-id", "mod.py", "x.py")
    with pytest.raises(ValueError):
        art.save_from_sandbox("sb1234", "missing.py", "x.py")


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
