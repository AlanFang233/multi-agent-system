import asyncio

import pytest

from agent_ecosystem import cli


@pytest.mark.parametrize(("state", "exit_code"), [
    ("completed", 0), ("partial", 1), ("failed", 1), ("planning_failed", 1),
])
async def test_demo_status_exit_code_and_current_tool_events(tmp_path, monkeypatch, capsys,
                                                             state, exit_code):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "dev.log").write_text(
        "[工具已调用] g:dev -> previous:old is_error=False task=wf_previous:node_1:0\n"
        "[工具已调用] g:dev -> current:new is_error=False task=wf_current:node_2:0\n"
        "[工具已调用] g:dev -> current:new is_error=False task=wf_current:node_2:0\n"
    )
    async def api(method, path, body=None, timeout=30):
        if path == "/groups/plan":
            if state == "planning_failed":
                return {"error": "profile unavailable"}
            return {"group_id": "team-current", "spec": {}}
        if path == "/groups/provision":
            return {"runtime_directory": str(tmp_path), "agents": {"team-current:dev": "localhost"}}
        if path.endswith("/messages"):
            return {"workflow_id": "wf_current"}
        if path == "/workflows/wf_current":
            return {"workflow": {"status": state, "error": "fixture"}, "nodes": [], "events": []}
        return []
    async def pause(_):
        pass

    monkeypatch.setattr(cli, "_api", api)
    monkeypatch.setattr(asyncio, "sleep", pause)
    code = await cli.cmd_demo(team_prompt="a team", goal="a task", yes=True)
    output = capsys.readouterr().out
    assert code == exit_code
    assert "previous:old" not in output
    if state != "planning_failed":
        assert output.count("current:new") == 1
        assert "已折叠 1 条" in output
