from pathlib import Path

import pytest

from data_pipeline.role_rule_proposals import load_proposed_rules, propose_title
from data_pipeline.role_titles import normalize_title

CONFIG = Path(__file__).resolve().parents[3] / 'data/config/role_title_rules_v2.json'


@pytest.fixture(scope='module')
def rules():
    return load_proposed_rules(CONFIG)[1]


def proposal(title, rules):
    return propose_title(normalize_title(title), rules)


@pytest.mark.parametrize('title', ['ba đình', 'ba vì', 'ba tri', 'thanh ba', 'mlb ba cu', 'database administrator'])
def test_ba_geography_is_not_role_evidence(title, rules):
    assert 'BUSINESS_ANALYST' not in proposal(title, rules)['proposed_groups']


@pytest.mark.parametrize('title', ['BA', 'IT BA', 'BA Intern', 'Business Analyst (BA)', 'Chuyên viên phân tích nghiệp vụ (BA)'])
def test_ba_structural_context(title, rules):
    assert proposal(title, rules)['proposed_groups'] == ['BUSINESS_ANALYST']


@pytest.mark.parametrize('title', ['vòng bi', 'Cát Bi', 'bi-da', 'Bi Luxury', 'thiết bị'])
def test_bi_common_words_are_not_role_evidence(title, rules):
    assert 'DATA_ANALYST' not in proposal(title, rules)['proposed_groups']


@pytest.mark.parametrize('title', ['BI Analyst', 'Power BI Developer', 'Business Intelligence Analyst', 'BI Engineer', 'BI & Reporting'])
def test_bi_context(title, rules):
    assert proposal(title, rules)['proposed_groups'] == ['DATA_ANALYST']


@pytest.mark.parametrize('title', ['QC cơ khí', 'QC thực phẩm', 'QA may mặc', 'QA pharma', 'QC manufacturing'])
def test_industrial_qa_blocks_software_inference(title, rules):
    result = proposal(title, rules)
    assert result['qa_context'] == 'INDUSTRIAL_NON_SOFTWARE'
    assert result['proposed_strength'] != 'STRONG'
    assert result['proposed_groups'] == []


@pytest.mark.parametrize('title', ['Software Tester', 'Manual Tester', 'Automation Tester', 'Kiểm thử phần mềm'])
def test_explicit_software_qa(title, rules):
    result = proposal(title, rules)
    assert result['qa_context'] == 'SOFTWARE_STRONG'
    assert result['proposed_strength'] == 'STRONG'


@pytest.mark.parametrize('title', ['QA', 'QC', 'QA Engineer', 'QC Manager', 'QA/QC', 'Test Engineer'])
def test_generic_qa_unresolved(title, rules):
    assert proposal(title, rules)['qa_context'] == 'UNRESOLVED_QA_QC'
    assert proposal(title, rules)['proposed_strength'] == 'UNRESOLVED'


@pytest.mark.parametrize('title', ['không phải data analyst', 'not a data analyst', 'Giáo viên Data Analyst', 'Giảng viên Data Analyst', 'phát triển khóa học data analyst'])
def test_negation_and_teaching_block_practitioner_proposal(title, rules):
    result = proposal(title, rules)
    assert result['proposed_groups'] == []
    assert result['proposed_strength'] == 'REVIEW'
    assert any(signal.get('blocked_by') for signal in result['proposed_signals'])


@pytest.mark.parametrize('title', ['Java Developer', '.NET Developer', 'Python Developer', 'Web Developer', 'Software Engineer', 'System Analyst'])
def test_generic_developer_remains_unresolved(title, rules):
    result = proposal(title, rules)
    assert result['proposed_groups'] == []
    assert result['proposed_strength'] == 'UNRESOLVED'


@pytest.mark.parametrize('title', ['Frontend / Backend Developer', 'Business Analyst & Data Analyst', 'BA kiêm Tester'])
def test_multiple_roles_are_not_silently_reduced(title, rules):
    result = proposal(title, rules)
    assert result['proposed_title_shape'] == 'MULTI_ROLE'
    assert len(result['proposed_groups']) == 2
    assert result['proposed_strength'] == 'REVIEW'


def test_recruitment_headline(rules):
    assert proposal('Công ty ABC tuyển dụng Frontend / Backend Developer', rules)['proposed_title_shape'] == 'RECRUITMENT_HEADLINE'


@pytest.mark.parametrize('title', ['C++ Developer', 'C#/.NET Developer', 'Node.js/TypeScript Developer', 'QA/QC'])
def test_technical_punctuation_does_not_imply_multiple_roles(title, rules):
    normalized = normalize_title(title)
    assert normalized == title.casefold()
    assert proposal(title, rules)['proposed_title_shape'] != 'MULTI_ROLE'


@pytest.mark.parametrize('title', ['Mobile Developer', 'Data Engineer', 'Data Scientist', 'ML Engineer', 'AI Engineer', 'DevOps', 'Financial Analyst', 'Risk Analyst', 'Marketing Analyst', 'UI/UX Designer'])
def test_other_roles_are_not_remapped(title, rules):
    assert proposal(title, rules)['proposed_groups'] == []


def test_explicit_fullstack_and_software_industry_conflict(rules):
    assert proposal('Full Stack Frontend / Backend Developer', rules)['proposed_groups'] == ['FULLSTACK']
    result = proposal('Software Tester manufacturing', rules)
    assert result['qa_context'] == 'CONFLICTING_CONTEXT'
    assert result['proposed_strength'] == 'REVIEW'


def test_signal_offsets_refer_to_normalized_title(rules):
    title = normalize_title('Chuyên viên phân tích nghiệp vụ (BA)')
    for signal in propose_title(title, rules)['proposed_signals']:
        assert title[signal['start']:signal['end']] == signal['matched_text']
