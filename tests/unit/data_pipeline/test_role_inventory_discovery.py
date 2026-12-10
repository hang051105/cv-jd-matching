import json
from pathlib import Path

import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.role_discovery import discover, load_rules
from data_pipeline.role_titles import normalize_title

CONFIG = Path(__file__).resolve().parents[3] / "data/config/role_title_discovery.json"


@pytest.fixture
def discovery_rules():
    return load_rules(CONFIG)[1]


@pytest.mark.parametrize("title,group", [("Backend Developer", "BACKEND"), ("Frontend Developer", "FRONTEND"),
                                       ("Full Stack Developer", "FULLSTACK"), ("Business Analyst", "BUSINESS_ANALYST"),
                                       ("Data Analyst", "DATA_ANALYST"), ("Software Tester", "QA_QC_TEST"),
                                       ("Lập trình viên Backend — Senior", "BACKEND")])
def test_obvious_title_signals_are_candidates(title, group, discovery_rules):
    result = discover(normalize_title(title), discovery_rules)
    assert result["candidate_status"] == "STRONG"
    assert result["candidate_groups"] == [group]
    assert result["candidate_signals"]
    assert not {"final_role", "decision", "keep", "outside"}.intersection(result)


@pytest.mark.parametrize("title", ["Java Developer", ".NET Developer", "Web Developer", "Software Engineer", "System Analyst", "QC Engineer", "Test Engineer", "QA/QC"])
def test_generic_titles_never_become_strong_automatic_roles(title, discovery_rules):
    result = discover(normalize_title(title), discovery_rules)
    assert result["candidate_status"] in {"POSSIBLE", "AMBIGUOUS"}
    if title not in {"QC Engineer", "Test Engineer", "QA/QC"}:
        assert result["candidate_groups"] == []


@pytest.mark.parametrize("title", ["Financial Analyst", "Risk Analyst", "Marketing Analyst", "Investment Analyst",
                                  "Data Scientist", "Data Engineer", "Machine Learning Engineer", "AI Engineer",
                                  "UI/UX Designer", "UX Designer", "Graphic Designer"])
def test_nonmatching_titles_do_not_gain_incorrect_groups(title, discovery_rules):
    assert discover(normalize_title(title), discovery_rules)["candidate_groups"] == []


@pytest.mark.parametrize("title", ["bank", "database", "global", "bicycle", "qatar"])
def test_acronyms_do_not_match_substrings(title, discovery_rules):
    assert discover(title, discovery_rules)["candidate_status"] == "NONE"


@pytest.mark.parametrize("title,group", [("BA", "BUSINESS_ANALYST"), ("QA", "QA_QC_TEST"), ("BI", "DATA_ANALYST")])
def test_token_acronyms_are_possible_only(title, group, discovery_rules):
    result = discover(normalize_title(title), discovery_rules)
    assert result["candidate_groups"] == [group]
    assert result["candidate_status"] == "POSSIBLE"


@pytest.mark.parametrize("title,groups", [("Frontend / Backend Developer", {"FRONTEND", "BACKEND"}),
                                        ("Business / Data Analyst", {"BUSINESS_ANALYST", "DATA_ANALYST"}),
                                        ("QA Automation & Backend Engineer", {"QA_QC_TEST", "BACKEND"})])
def test_multiple_groups_remain_unresolved(title, groups, discovery_rules):
    result = discover(normalize_title(title), discovery_rules)
    assert result["candidate_status"] == "AMBIGUOUS"
    assert set(result["candidate_groups"]) == groups


def test_explicit_fullstack_exception_preserves_signals(discovery_rules):
    result = discover(normalize_title("Full Stack Frontend / Backend Developer"), discovery_rules)
    assert result["candidate_groups"] == ["FULLSTACK"]
    assert result["candidate_status"] == "STRONG"
    assert {"frontend_phrase", "backend_phrase", "fullstack_phrase"} <= {s["rule_id"] for s in result["candidate_signals"]}
    conflict = discover(normalize_title("Full Stack / Data Analyst"), discovery_rules)
    assert conflict["candidate_status"] == "AMBIGUOUS"


def test_industrial_qa_is_not_strong(discovery_rules):
    result = discover(normalize_title("Manufacturing QA Engineer"), discovery_rules)
    assert result["candidate_status"] == "AMBIGUOUS"
    assert result["candidate_groups"] == ["QA_QC_TEST"]


def test_invalid_rule_config_rejected(tmp_path):
    data = json.loads(CONFIG.read_text(encoding="utf-8"))
    data["rules"].append(data["rules"][0])
    path = tmp_path / "rules.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(PipelineError, match="unique"):
        load_rules(path)
