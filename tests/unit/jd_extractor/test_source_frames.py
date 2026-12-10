"""Source grammar conformance; these are not full-JD gold labels."""
from types import SimpleNamespace
import pytest
from app.services.jd_extractor.source_frames import build_source_frame
from app.services.jd_extractor.admission import proposal_explanation


def mention(text, name, offset=0):
    start=text.index(name)+offset
    return SimpleNamespace(id=name,concept_id=name,
        evidence=SimpleNamespace(start=start,end=start+len(name)))


@pytest.mark.parametrize('text,name',[
    ('Thành thạo các phần mềm thiết kế: Figma','Figma'),
    ('Proficient with the following tools: Python','Python'),
])
def test_source_head_explains_only_head(text,name):
    offset=17
    proposal=dict(surface=text,start=offset,end=offset+len(text))
    mentions=[mention(text,name,offset)]
    # Reproduce the old contract failure, with identical discovery output.
    assert not proposal_explanation(proposal,mentions)[2]
    frame=build_source_frame(text,offset,'requirements')
    assert proposal_explanation(proposal,mentions,frame)[2]
    assert frame.regions[0].text==text[:frame.regions[0].end-offset]


def test_head_does_not_explain_unknown_member():
    text='Thành thạo các phần mềm thiết kế: Figma và công cụ chưa biết'
    frame=build_source_frame(text,0,'requirements')
    p=dict(surface=text,start=0,end=len(text))
    assert not proposal_explanation(p,[mention(text,'Figma')],frame)[2]


@pytest.mark.parametrize('text',[
    'Leadership: Python', 'Có khả năng thiết kế: Python',
    'Công ty cung cấp các công cụ: Python',
])
def test_other_predicates_are_not_list_head_proofs(text):
    assert not build_source_frame(text,0,'requirements').regions


def test_head_without_recognized_member_is_not_coverage():
    text='Thành thạo các phần mềm thiết kế: công cụ chưa biết'
    p=dict(surface=text,start=0,end=len(text))
    assert not proposal_explanation(p,[],build_source_frame(text,0,'requirements'))[2]


def test_independent_skill_bindings_do_not_need_source_scope_review(extract):
    result=extract('Requirements:\n2 years Python and 3 years SQL')
    reviews=[r for r in result.review_items if r.message.startswith('SKILL_DURATION_BOUND:')]
    assert len(reviews)==1
    assert not reviews[0].mandatory
    assert reviews[0].details['binding_proof']['cv_evidence_verified'] is False
    assert len(reviews[0].details['binding_proof']['bindings'])==2


@pytest.mark.parametrize('text',[
    '3 years Python and SQL',
    '2 years Python or 3 years SQL',
])
def test_closed_shared_or_alternative_skill_bindings_have_graph_proof(extract,text):
    result=extract('Requirements:\n'+text)
    reviews=[r for r in result.review_items if r.message.startswith('SKILL_DURATION_BOUND:')]
    assert reviews and all(not r.mandatory for r in reviews)
    assert reviews[0].details['binding_proof']['policy']=='HOMOGENEOUS_SKILL_DURATION_GRAPH_V1'


@pytest.mark.parametrize('text',[
    'Có khả năng sử dụng Python là một lợi thế.',
    'Khả năng giao tiếp là điểm cộng.',
    'Ability to use Python is a plus.',
    'Thành thạo Python và SQL là một lợi thế.',
])
def test_ability_is_not_a_mandatory_modal_when_predicate_is_preferred(text):
    from app.services.jd_extractor.structure import requiredness
    assert requiredness(text,'requirements')=='PREFERRED'


@pytest.mark.parametrize('text',[
    'Có khả năng sử dụng Python bắt buộc, SQL là lợi thế.',
    'Có khả năng sử dụng Python 3 năm, SQL là lợi thế.',
    'Có khả năng sử dụng Python; thành thạo SQL là lợi thế.',
    'Có khả năng sử dụng Python và có kinh nghiệm SQL là lợi thế.',
])
def test_preference_does_not_swallow_independent_requirement(text):
    from app.services.jd_extractor.structure import requiredness
    assert requiredness(text,'requirements')=='REQUIRED'


def test_preference_never_promotes_employer_benefits():
    from app.services.jd_extractor.structure import requiredness
    assert requiredness('Ability to use Python is a plus.','benefits')=='INFORMATIONAL'
