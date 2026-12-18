import pytest

from agent_ecosystem.midtest_demo import all_cases, case_file, case_word

pytestmark = pytest.mark.skipif(
    not any(c is not None for c in all_cases()), reason="historical Mid_Test snapshots are not part of this checkout")


def test_retained_midtest_runs_have_honest_status_and_verified_files():
    cases = all_cases()
    assert len(cases) == 6
    assert [case["key"] for case in cases] == ["1-1", "1-2", "2-1", "2-2", "3-1", "3-2"]
    assert [case["status"] for case in cases] == [
        "completed", "partial", "partial", "partial", "partial", "completed"]
    assert [case["delivery_assessment"] for case in cases] == [
        "completed_with_warnings", "partial", "completed_with_warnings",
        "completed_with_warnings", "completed_with_warnings", "completed"]
    assert [case["final_status"] for case in cases] == ["completed"] * 6
    assert cases[1]["repair"] is not None
    assert cases[1]["status"] == "partial"  # historical HKGAI status retained
    assert sum(len(case["word_files"]) for case in cases) == 8
    assert all(any(file["integrity"] == "verified" for file in case["files"])
               for case in cases)


def test_midtest_file_route_only_opens_recorded_unchanged_files():
    target = case_file("2-2", "artifacts/ai_writing_detector_factcheck.md")
    assert target is not None and target.stat().st_size > 9000
    assert case_file("2-2", "artifacts/../ai_writing_detector_factcheck.md") is None
    assert case_file("2-2", "artifacts/manifest.jsonl") is None
    assert case_file("2-2", "../../.env") is None
    assert case_file("missing", "artifacts/ai_writing_detector_factcheck.md") is None
    assert case_word("2-1", "s2t1_hkust_ai_news_report.docx").is_file()
    assert case_word("2-1", "../../.env") is None
