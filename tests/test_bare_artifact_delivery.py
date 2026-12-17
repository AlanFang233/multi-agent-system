"""The real web failure wrote artifacts but declared their bare filenames."""
import hashlib

from agent_ecosystem.orchestration.models import WorkflowNode
from agent_ecosystem.orchestration.service import (
    _delivery_facts, assess_core_delivery, build_deliverable_check,
)


def test_bare_declared_name_matches_verified_artifact_write(tmp_path):
    root = tmp_path / "workspace"
    (root / "artifacts").mkdir(parents=True)
    body = b"# Five Tips\n\n" + b"Practical guidance. " * 80
    (root / "artifacts" / "guide.md").write_bytes(body)
    ref = {"path": "artifacts/guide.md", "size": len(body),
           "sha256": hashlib.sha256(body).hexdigest()}
    node = WorkflowNode(workflow_id="wf_test", description="Write guide",
        metadata={"required_files": ["guide.md"], "evidence": {
            "tool_events": [{"event_id": 1, "tool_id": "artifacts:save",
                             "is_error": False, "workspace_file": ref}]}})
    facts = _delivery_facts([node], root)
    assert facts["required_files"] == ["artifacts/guide.md"]
    assert not facts["issues"]
    (root / "artifacts" / "guide.md").write_text("tampered")
    changed = _delivery_facts([node], root)
    assert changed["issues"]


def test_verified_write_with_unfinished_content_is_not_delivered(tmp_path):
    root = tmp_path / "workspace"
    (root / "artifacts").mkdir(parents=True)
    body = b"# Fact check\n\nStatus: DRAFT\n\nVerification will be completed later.\n"
    (root / "artifacts" / "factcheck.md").write_bytes(body)
    node = WorkflowNode(workflow_id="wf_test", description="Fact check",
        metadata={"required_files": ["factcheck.md"], "evidence": {
            "tool_events": [{"event_id": 1, "is_error": False,
                             "workspace_file": {"path": "artifacts/factcheck.md",
                                "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}}]}})
    facts = _delivery_facts([node], root)
    assert any("unfinished placeholder" in issue for issue in facts["issues"])


def test_synthesis_check_lists_current_workflow_artifact_not_only_prior_manifest(tmp_path):
    root = tmp_path / "workspace"
    (root / "artifacts").mkdir(parents=True)
    body = b"# Article\n\n" + b"Verified evidence and uncertainty. " * 50
    (root / "artifacts" / "article.md").write_bytes(body)
    (root / "artifacts" / "manifest.jsonl").write_text(
        '{"name":"old.md","size":3,"sha256":"unused"}\n')
    node = WorkflowNode(workflow_id="wf_test", description="Article",
        metadata={"required_files": ["artifacts/article.md"], "evidence": {
            "tool_events": [{"event_id": 1, "is_error": False,
                             "workspace_file": {"path": "artifacts/article.md",
                                "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}}]}})
    check = build_deliverable_check([node], {
        "memory_database": str(tmp_path / "agent_memory.sqlite")})
    assert "workflow write artifacts/article.md" in check
    assert f"sha256={hashlib.sha256(body).hexdigest()} integrity=verified" in check


def test_internal_handoff_gap_warns_when_core_article_is_verified(tmp_path):
    root = tmp_path / "workspace"
    (root / "artifacts").mkdir(parents=True)
    body = b"# News article\n\n" + b"Verified fact and its context. " * 30
    (root / "artifacts/article.md").write_bytes(body)
    node = WorkflowNode(workflow_id="wf_test", description="Publish article",
        metadata={"required_files": ["artifacts/article.md"],
                  "handoff_files": ["artifacts/research_notes.md"],
                  "evidence": {"tool_events": [{"event_id": 1, "is_error": False,
                      "workspace_file": {"path": "artifacts/article.md", "size": len(body),
                          "sha256": hashlib.sha256(body).hexdigest()}}]}})
    facts = assess_core_delivery([node], root,
        "DELIVERABLE_STATUS: PARTIAL\n- MISSING: artifacts/research_notes.md is an internal handoff.")
    assert facts["assessment_label"] == "completed_with_warnings"
    assert not facts["issues"] and facts["warnings"]
    blocked = assess_core_delivery([node], root,
        "DELIVERABLE_STATUS: PARTIAL\n- BLOCKING: Article states a false critical fact.")
    assert blocked["assessment"] == "partial"
    (root / "artifacts/article.md").unlink()
    absent = assess_core_delivery([node], root, "DELIVERABLE_STATUS: COMPLETED")
    assert absent["assessment"] == "failed"


def test_empty_synthesis_does_not_erase_verified_core_file(tmp_path):
    root = tmp_path / "workspace"
    (root / "artifacts").mkdir(parents=True)
    body = b"# Guide\n\n" + b"The complete instructions are here. " * 20
    (root / "artifacts/guide.md").write_bytes(body)
    node = WorkflowNode(workflow_id="wf_test", description="Write guide",
        metadata={"required_files": ["artifacts/guide.md"], "evidence": {
            "tool_events": [{"event_id": 1, "is_error": False,
                             "workspace_file": {"path": "artifacts/guide.md",
                                "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}}]}})
    facts = assess_core_delivery([node], root, None)
    assert facts["assessment_label"] == "completed_with_warnings"


def test_user_validated_web_result_survives_internal_qa_budget_gap(tmp_path):
    root = tmp_path / "workspace"
    (root / "artifacts").mkdir(parents=True)
    app = b"<!doctype html><html><button>Register</button><script>function register() {}</script></html>" * 30
    report = b"# QA report\n\nStatus: DRAFT\n\nExecution checks pending.\n"
    (root / "artifacts/app.html").write_bytes(app)
    (root / "artifacts/qa.md").write_bytes(report)
    digest = hashlib.sha256(app).hexdigest()
    dev = WorkflowNode(workflow_id="wf_test", description="Build app", kind="implementation",
        plan_key="build", metadata={"required_files": ["artifacts/app.html"], "evidence": {
            "tool_events": [{"event_id": 1, "is_error": False, "workspace_file": {
                "path": "artifacts/app.html", "size": len(app), "sha256": digest}}]}})
    qa = WorkflowNode(workflow_id="wf_test", description="Check app", kind="verification",
        plan_key="qa", required_capabilities=["testing"], dependencies=[dev.node_id],
        metadata={"required_files": ["artifacts/qa.md"], "budget_exhausted": True,
                  "evidence": {"tool_events": [{"event_id": 2, "is_error": False,
                      "workspace_file": {"path": "artifacts/qa.md", "size": len(report),
                                         "sha256": hashlib.sha256(report).hexdigest()}}]}})
    target = {"kind": "web_app"}
    attest = {"method": "user_browser_validation", "path": "artifacts/app.html",
              "sha256": digest, "checks": ["Registration worked", "Duplicate blocked"]}
    no_proof = assess_core_delivery([dev, qa], root, "DELIVERABLE_STATUS: PARTIAL", target)
    assert no_proof["assessment"] == "partial"
    proven = assess_core_delivery([dev, qa], root, "DELIVERABLE_STATUS: PARTIAL", target,
                                  manual_attestation=attest)
    assert proven["assessment_label"] == "completed_with_warnings"
    assert proven["required_files"] == ["artifacts/app.html"]
    assert proven["internal_files"] == ["artifacts/qa.md"]
    assert not proven["issues"]
    assert any("budget exhausted" in warning for warning in proven["warnings"])
    stale = assess_core_delivery([dev, qa], root, "DELIVERABLE_STATUS: PARTIAL", target,
                                 manual_attestation={**attest, "sha256": "0" * 64})
    assert stale["assessment"] == "partial"


def test_executed_qa_failure_still_blocks_user_attestation(tmp_path):
    root = tmp_path / "workspace"
    (root / "artifacts").mkdir(parents=True)
    body = b"<!doctype html><html><button>Register</button><script>function register() {}</script></html>" * 30
    (root / "artifacts/app.html").write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    dev = WorkflowNode(workflow_id="wf_test", description="Build app", kind="implementation",
        metadata={"required_files": ["artifacts/app.html"], "evidence": {"tool_events": [
            {"event_id": 1, "is_error": False, "workspace_file": {
                "path": "artifacts/app.html", "size": len(body), "sha256": digest}}]}})
    qa = WorkflowNode(workflow_id="wf_test", description="Check app", kind="verification",
        required_capabilities=["testing"], dependencies=[dev.node_id],
        metadata={"evidence": {"tool_events": [{"event_id": 2, "is_error": False,
            "verification": {"sandbox_id": "qa-box", "target": "core_rules",
                             "passed": False, "executed": True}}]}})
    attest = {"method": "user_browser_validation", "path": "artifacts/app.html",
              "sha256": digest, "checks": ["Registration worked"]}
    facts = assess_core_delivery([dev, qa], root, "DELIVERABLE_STATUS: COMPLETED",
                                 {"kind": "web_app"}, manual_attestation=attest)
    assert facts["assessment"] == "partial"
    assert any("executed check failed" in issue for issue in facts["issues"])
