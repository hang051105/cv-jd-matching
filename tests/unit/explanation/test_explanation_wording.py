from decimal import Decimal

import pytest

from app.domain.evidence import Evidence
from app.domain.common import Category
from app.domain.matching import RequirementMatch
from app.domain.requirement import RequirementExpression
from app.services.matching.models import MatchAudit
from app.services.scoring.models import RequirementScoreDraft
from app.services.explanation import templates
from .conftest import frozen, explain


def test_exact_employment_wording_grounding_and_immutable_inputs():
    bundle = frozen()
    before = [part.model_dump() for part in bundle]
    result = explain(bundle)
    item = result.requirement_explanations[0]
    assert item.text == 'Ứng viên có minh chứng sử dụng Python trong kinh nghiệm làm việc.'
    assert item.candidate_fact_ids == ['e1']
    assert item.evidence_ids == [result.evidence[0].evidence_id]
    ev = result.evidence[0].evidence
    assert (ev.start, ev.end, ev.section, ev.page, ev.block_id) == (10, 16, 'experience', 1, 'b1')
    assert [part.model_dump() for part in bundle] == before
    assert explain(bundle) == result


def test_learning_and_factual_question():
    result = explain(frozen(assertion='LEARNING', status='PARTIAL', origin=None))
    assert result.requirement_explanations[0].text == 'Ứng viên đề cập Python ở trạng thái đang học.'
    assert result.interview_questions[0].text == templates.QUESTIONS['LEARNING'].format(concept='Python')


def test_project_used_keeps_metadata_without_employment_claim():
    result = explain(frozen(origin='PROJECT'))
    item = result.requirement_explanations[0]
    assert item.text == 'Ứng viên có minh chứng sử dụng Python trong dự án.'
    assert item.metadata['primary_source_kind'] == 'PROJECT'
    assert item.diagnostics == []
    assert item.evidence_ids and item.candidate_fact_ids == ['p1']


def test_same_group_requires_recorded_group_not_guess():
    bundle = frozen(authority='GROUP', status='PARTIAL')
    audit = bundle[0].audit['atom:a']
    audit.required_concept_label = 'Java'
    audit.candidate_concept_label = 'Python'
    audit.matched_group_label = 'Programming languages'
    assert explain(bundle).requirement_explanations[0].text == (
        'Không tìm thấy minh chứng trực tiếp về Java. Ứng viên có kinh nghiệm Python '
        'xác định thuộc cùng nhóm Programming languages.')
    audit.matched_group_label = None
    item = explain(bundle).requirement_explanations[0]
    assert item.text is None
    assert 'SAME_GROUP_WORDING_METADATA_INSUFFICIENT' in item.diagnostics


def test_semantic_partial_neutral_frozen_wording():
    item = explain(frozen(authority='SEMANTIC', status='PARTIAL')).requirement_explanations[0]
    assert item.text == 'Hệ thống tìm thấy minh chứng có mức tương đồng ngữ nghĩa với yêu cầu.'


@pytest.mark.parametrize('status', ['MISSING', 'UNKNOWN'])
def test_status_wording_keeps_distinction(status):
    item = explain(frozen(status=status)).requirement_explanations[0]
    assert item.text == ('Chưa tìm thấy minh chứng đáp ứng Python trong CV.' if status == 'MISSING' else 'Chưa đủ căn cứ xác định mức đáp ứng Python.')
    assert item.metadata['matching_status'] == status
    assert item.diagnostics == []


def test_approved_summary_uses_grounded_matching_decision():
    result = explain(frozen())
    assert len(result.strengths) == 1 and not result.gaps
    assert result.diagnostics == []
    candidate = result.summary_candidates[0]
    assert (candidate.requirement_id, candidate.score, candidate.requiredness) == ('a', Decimal(1), 'REQUIRED')
    assert candidate.evidence_ids and candidate.reason_metadata
    assert result.persistence_texts()['strengths'] == [result.requirement_explanations[0].text]


@pytest.mark.parametrize('assertion,key', [('STATED', 'STATED_NOT_USED'), ('LEARNING', 'LEARNING')])
def test_questions_rescore_and_confidence_do_not_change_meaning(assertion, key):
    bundle = frozen(assertion=assertion, status='PARTIAL')
    first = explain(bundle)
    bundle[0].requirement_matches[0].confidence = .1
    bundle[1].final_score = Decimal(20)
    bundle[1].active_scoring_config_version = 's2'
    bundle[1].requirement_scores[0].score = Decimal('.2')
    second = explain(bundle)
    assert first.interview_questions == second.interview_questions
    assert second.interview_questions[0].template_key == key
    assert first.requirement_explanations[0].text == second.requirement_explanations[0].text
    assert first.requirement_explanations[0].evidence_ids == second.requirement_explanations[0].evidence_ids
    assert second.summary_candidates[0].score == Decimal('.2')
    assert second.versions['active_scoring_config_version'] == 's2'


def test_uncertain_question_and_negated_assertion():
    assert explain(frozen(status='UNKNOWN')).interview_questions[0].template_key == 'UNCERTAIN_EVIDENCE'
    assert not explain(frozen(assertion='NEGATED', status='MISSING')).interview_questions


@pytest.mark.parametrize('corruption', ['fact', 'mention', 'span', 'document', 'assertion', 'version', 'score_path', 'score_status', 'score_category'])
def test_corrupt_or_unrelated_snapshots_fail_closed(corruption):
    bundle = frozen()
    matching, scores, _, _ = bundle
    matched = matching.requirement_matches[0]
    if corruption == 'fact':
        matched.candidate_fact_ids = ['unknown']
    elif corruption == 'mention':
        matched.candidate_mention_ids = ['unknown']
    elif corruption in ('span', 'document'):
        matched.evidence = [Evidence(document_id='other' if corruption == 'document' else 'cv', text='Other!', start=10, end=16)]
    elif corruption == 'assertion':
        matching.audit['atom:a'].assertions['cm'] = 'LEARNING'
    elif corruption == 'version':
        scores.taxonomy_version = 'other'
    elif corruption == 'score_path':
        scores.requirement_scores[0].path = 'atom:unknown'
    elif corruption == 'score_category':
        scores.requirement_scores[0].category = Category.EDUCATION
    else:
        scores.requirement_scores[0].inputs['matching_status'] = 'MISSING'
    with pytest.raises(ValueError):
        explain(bundle)


def test_wrong_fact_boundary_is_not_employment_evidence():
    bundle = frozen()
    bundle[3].employments[0].evidence = [Evidence(document_id='cv', text='Else', start=100, end=104)]
    with pytest.raises(ValueError, match='boundary'):
        explain(bundle)


def test_display_confidence_does_not_change_evidence_identity():
    bundle = frozen()
    first = explain(bundle)
    bundle[0].requirement_matches[0].evidence[0].extraction_confidence = .01
    assert explain(bundle).requirement_explanations[0].evidence_ids == first.requirement_explanations[0].evidence_ids


def test_pii_is_not_in_explanation_or_questions():
    bundle = frozen(assertion='STATED')
    bundle[3].profile.full_name = 'PRIVATE NAME'
    bundle[3].profile.email = 'private@example.com'
    bundle[3].profile.gender = 'PRIVATE GENDER'
    result = explain(bundle)
    assert 'PRIVATE' not in result.model_dump_json()
    assert 'private@example.com' not in result.model_dump_json()


def test_expression_children_remain_auditable_without_inventing_parent_status():
    bundle = frozen()
    matching, scores, jd, _ = bundle
    child, child_score = matching.requirement_matches[0], scores.requirement_scores[0]
    child_score.path, child_score.requiredness = 'tree/0', None
    expression = RequirementExpression(type='ALL_OF', children=[RequirementExpression(type='ATOM', atom_id='a')])
    jd.requirement_tree = matching.requirement_tree = expression
    matching.requirement_matches = [RequirementMatch(requirement_id='parent', status='UNKNOWN',
        candidate_mention_ids=child.candidate_mention_ids, candidate_fact_ids=child.candidate_fact_ids,
        evidence=child.evidence, children=[child])]
    matching.audit = {'tree': MatchAudit(expression_type='ALL_OF'), 'tree/0': matching.audit['atom:a']}
    scores.requirement_scores = [RequirementScoreDraft(requirement_id='parent', path='tree',
        requiredness='REQUIRED', score=1, children=[child_score])]
    result = explain(bundle)
    assert result.requirement_explanations[0].text is None
    assert result.requirement_explanations[0].metadata['matching_status'] == 'UNKNOWN'
    assert result.requirement_explanations[1].template_key == 'EXACT_USED_EMPLOYMENT'
    assert len(result.evidence) == 1
    assert [(c.path, c.requiredness) for c in result.summary_candidates] == [('tree', 'REQUIRED'), ('tree/0', 'REQUIRED')]


def test_learning_question_names_candidate_concept_not_requirement_substitute():
    bundle = frozen(assertion='LEARNING', authority='GROUP', status='PARTIAL')
    bundle[0].audit['atom:a'].required_concept_label = 'Java'
    question = explain(bundle).interview_questions[0]
    assert question.text == templates.QUESTIONS['LEARNING'].format(concept='Python')


def test_unknown_does_not_generate_negative_summary():
    result = explain(frozen(status='UNKNOWN'))
    assert not result.strengths and not result.gaps

def test_satisfied_or_does_not_report_other_alternative_as_missing():
    from app.services.explanation.strength_gap_builder import build_strengths_gaps
    from app.services.explanation.models import RequirementExplanation
    bundle = frozen()
    scores = bundle[1]
    good = scores.requirement_scores[0].model_copy(update={'path':'tree/0'})
    bad = good.model_copy(update={'path':'tree/1', 'requirement_id':'b', 'score':Decimal(0)})
    scores.requirement_scores = [RequirementScoreDraft(requirement_id='parent',path='tree',requiredness='REQUIRED',score=1,children=[good,bad])]
    explanations = [
        RequirementExplanation(requirement_id='parent',path='tree',metadata={'expression_type':'ANY_OF','matching_status':'SATISFIED'}),
        RequirementExplanation(requirement_id='a',path='tree/0',evidence_ids=['e'],metadata={'required_concept':'Python','matching_status':'SATISFIED'}),
        RequirementExplanation(requirement_id='b',path='tree/1',metadata={'required_concept':'Java','matching_status':'MISSING'}),
    ]
    strengths, gaps, _, _ = build_strengths_gaps(explanations, scores)
    assert len(strengths) == 1 and not gaps
