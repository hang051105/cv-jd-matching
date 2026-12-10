"""General grammar boundaries found by the paired corpus audit."""
import pytest

from app.services.source_actions import action_frame
from app.services.jd_extractor.structure import section_name, segment
from scripts.evaluation_integrity import text_document
from tests.unit.jd_extractor.test_predicate_identifier_boundaries import engine


@pytest.mark.parametrize('label,section', [
    ('_Yêu cầu:_', 'requirements'), ('Minimum requirements**', 'requirements'),
    ('What You Will Gain', 'benefits'), ('WHY JOIN US', 'benefits'),
    ('WHAT YOU WILL BUILD', 'responsibilities'), ('APPLY HERE', 'application_instructions'),
    ('Quyền lợi công việc', 'benefits'),
])
def test_editorial_labels_are_context(label, section):
    assert section_name(label) == section


@pytest.mark.parametrize('text,action,modality', [
    ('Experienced in developing services.', 'DEVELOP', 'EXPERIENCE'),
    ('Proven experience in configuring servers.', 'CONFIGURE', 'EXPERIENCE'),
    ('Hands-on experience with integrating APIs.', 'INTEGRATE', 'EXPERIENCE'),
    ('Experience working with maintaining services.', 'MAINTAIN', 'EXPERIENCE'),
    ('Có kinh nghiệm thực tế phát triển phần mềm.', 'DEVELOP', 'EXPERIENCE'),
    ('Có khả năng chủ động vận hành hệ thống.', 'OPERATE', 'ABILITY'),
])
def test_applicant_action_grammar(text, action, modality):
    frame = action_frame(text)
    assert frame and frame.actions == (action,) and frame.modality == modality
    assert text[frame.object_start:frame.object_end] == frame.object_text
    if modality == 'EXPERIENCE':
        assert not frame.provable


@pytest.mark.parametrize('verb', ['phát triển', 'developing', 'Configuring', 'sử dụng'])
def test_verbs_never_become_unknown_technologies(engine, verb):
    value = engine.extract(text_document('Experience with ' + verb), document_id='verb', input_context='REQUIREMENTS')
    assert not any(m.surface.casefold() == verb.casefold() and m.entity_type == 'TECHNICAL_SKILL' for m in value.mentions)


def test_additional_skills_is_not_a_duration_scope(engine):
    value = engine.extract(text_document('Additional skills: Python and Java.'), document_id='additional', input_context='REQUIREMENTS')
    assert not any(r.message.startswith('UNSUPPORTED_QUANTITY_SCOPE') for r in value.review_items)
    assert not any('QUANTITY_SCOPE_REQUIRES_REVIEW' in a.qualifier for a in value.requirement_atoms)


def test_marketing_section_stops_candidate_requirements():
    text = 'Job Requirements\nExperience with Python.\nWHY JOIN US\nTraining with Java and Docker.\nAPPLY HERE\nSend your CV.'
    spans = segment(text_document(text), input_context='AUTO')
    assert any(text[s.start:s.end] == 'Experience with Python.' and s.section == 'requirements' for s in spans)
    assert all(s.section in ('benefits', 'application_instructions') for s in spans if 'Training' in text[s.start:s.end] or 'Send' in text[s.start:s.end])


@pytest.mark.parametrize('text', ['No experience in developing services.', 'Không có khả năng vận hành hệ thống.'])
def test_negation_remains_outside_positive_frames(text):
    assert action_frame(text) is None


@pytest.mark.parametrize('text,unit,value', [('At least 2 yrs experience with Python.', 'years', 2),
    ('6 mos experience with Java.', 'months', 6), ('2 years experience with Python.', 'years', 2)])
def test_abbreviated_duration_keeps_unit_and_owner(engine, text, unit, value):
    result = engine.extract(text_document(text), document_id='abbreviation', input_context='REQUIREMENTS')
    assert any(a.skill_duration and a.skill_duration.unit == unit and a.skill_duration.value == value
               for a in result.requirement_atoms)


def test_independent_agency_is_not_lost():
    frame = action_frame('Có khả năng chủ động vận hành hệ thống.')
    assert frame.context == 'chủ động'


@pytest.mark.parametrize('text', [
    'Thành thạo Python. Thành thạo Python, triển khai.',
    'Experience with Python. Experience with Python, developing.',
    'Thành thạo Python. Thành thạo Python và khả năng đang chưa xác định.',
])
def test_dedup_cannot_discard_the_owner_of_unexplained_source(engine, text):
    value = engine.extract(text_document(text), document_id='review-owner', input_context='REQUIREMENTS')
    reviews = [r for r in value.review_items if r.mandatory and not r.resolved and r.message.startswith('UNCLASSIFIED_SOURCE_PROPOSALS')]
    assert reviews
    clauses = {c.id: c for c in value.requirement_clauses}
    assert all(r.source_id in clauses for r in reviews)
    assert all(r.details['evidence']['text'] in [e.text for e in clauses[r.source_id].evidence] for r in reviews)


@pytest.mark.parametrize('text', [
    'Tốt nghiệp Đại học ngành Công nghệ thông tin hoặc Khoa học máy tính.',
    'Tốt nghiệp ngành CNTT (hoặc các ngành liên quan) từ Trung cấp.',
    'Tốt nghiệp chuyên ngành Công nghệ thông tin từ Cao đẳng hoặc Đại học.',
])
def test_degree_and_major_are_separate_obligations(engine, text):
    value = engine.extract(text_document(text), document_id='education', input_context='REQUIREMENTS')
    atoms = {a.id: a for a in value.requirement_atoms}
    mentions = {m.id: m for m in value.mentions}
    def kinds(node):
        if node.type == 'ATOM':
            return {mentions[mid].entity_type.value for mid in atoms[node.atom_id].mention_ids}
        return set().union(*(kinds(c) for c in node.children))
    assert value.requirement_tree.type == 'ALL_OF'
    assert all(not {'MAJOR', 'DEGREE'} <= kinds(n) for n in value.requirement_tree.children)


def test_education_or_work_experience_does_not_become_and(engine):
    text = 'Tốt nghiệp Đại học hoặc có 3 năm kinh nghiệm làm việc.'
    value = engine.extract(text_document(text), document_id='education-or-work', input_context='REQUIREMENTS')
    assert value.requirement_tree.type in ('ANY_OF', 'AMBIGUOUS')


@pytest.mark.parametrize('text', ['Developed services.', 'Configured servers.', 'Integrated APIs.',
                                'Maintained services.', 'Operated systems.'])
def test_new_action_grammar_accepts_actual_past_cv_evidence(text):
    from app.services.source_criteria import explicit_past_predicate
    assert explicit_past_predicate(text)


@pytest.mark.parametrize('text', ['Develop services.', 'Learning to develop services.',
                                'No experience developing services.', 'Development services.'])
def test_action_grammar_does_not_invent_completed_cv_work(text):
    from app.services.source_criteria import explicit_past_predicate
    assert not explicit_past_predicate(text)


@pytest.mark.parametrize('line', ['Developed services.', 'Configured servers.', 'Integrated APIs.',
                                'Maintained services.', 'Operated systems.'])
def test_short_completed_cv_actions_keep_work_evidence(taxonomy, line):
    from app.services.cv_extractor import CVExtractor
    text = 'Work Experience\nAcme | Engineer | Jan 2020 - Dec 2024\n' + line
    value = CVExtractor(taxonomy).extract(text_document(text), document_id='past-action-cv')
    assert any(n.evidence.text == line and n.assertion == 'USED' for n in value.narrative_evidence)


def test_named_development_object_keeps_its_existing_duration(engine):
    text = 'Có kinh nghiệm phát triển sản phẩm android từ 1 năm trở lên'
    value = engine.extract(text_document(text), document_id='development-object', input_context='REQUIREMENTS')
    assert any(a.skill_duration and a.skill_duration.value == 1 for a in value.requirement_atoms)
    assert not any(r.mandatory and not r.resolved and r.message.startswith('UNCLASSIFIED_SOURCE_PROPOSALS') for r in value.review_items)


def test_explicit_english_role_choice_shares_duration_on_every_member(engine):
    text = 'At least 2 years of experience as Backend Developer, Data Scientist, or DevOps Engineer.'
    value = engine.extract(text_document(text), document_id='shared-roles', input_context='REQUIREMENTS')
    roles = [a for a in value.requirement_atoms if a.category == 'experience']
    assert len(roles) == 3
    assert all(a.experience_constraint and a.experience_constraint.duration.value == 2 for a in roles)
    assert value.requirement_tree.type == 'ANY_OF'
    assert not any(r.mandatory and r.message.startswith('ROLE_LIST_RELATION_REQUIRES_REVIEW') for r in value.review_items)


@pytest.mark.parametrize('surface,explained', [('developing services Python', True),
    ('developing services AlienProtocol Python', False),
    ('developing services and configuring Python', False)])
def test_named_argument_does_not_explain_an_unknown_sibling_or_extra_action(surface, explained):
    from types import SimpleNamespace
    from app.services.jd_extractor.admission import proposal_explanation
    start = surface.index('Python')
    mention = SimpleNamespace(id='python', entity_type='TECHNICAL_SKILL', concept_id='known-python',
                              evidence=SimpleNamespace(start=start, end=start+6))
    proposal = {'surface':surface, 'start':0, 'end':len(surface)}
    assert proposal_explanation(proposal, [mention])[2] == explained


def test_unowned_action_object_cannot_explain_itself():
    from app.services.jd_extractor.admission import proposal_explanation
    surface = 'developing services'
    assert not proposal_explanation({'surface':surface,'start':0,'end':len(surface)}, [])[2]


def test_comma_roles_do_not_invent_a_choice(engine):
    text = '2 years of experience as Backend Developer, Data Scientist, DevOps Engineer.'
    value = engine.extract(text_document(text), document_id='unclear-role-list', input_context='REQUIREMENTS')
    assert any(r.mandatory and r.message.startswith('ROLE_LIST_RELATION_REQUIRES_REVIEW') for r in value.review_items)


@pytest.mark.parametrize('qualification', ['At least 2 years of experience in NLP.',
    'Tối thiểu 2 năm kinh nghiệm với Python.', 'Có ít nhất 2 năm kinh nghiệm triển khai dịch vụ.'])
def test_explicit_minimum_experience_is_a_local_qualification(qualification):
    from app.services.jd_extractor.structure import requiredness
    text = 'Responsibilities\nBuild services.\n'+qualification+'\nMaintain services.'
    spans = segment(text_document(text), input_context='AUTO')
    modes = {text[s.start:s.end]:requiredness(text[s.start:s.end], s.section).value for s in spans}
    assert modes[qualification] == 'REQUIRED'
    assert modes['Build services.'] == modes['Maintain services.'] == 'RESPONSIBILITY'


@pytest.mark.parametrize('heading', ['Benefits', 'Application Instructions'])
def test_explicit_experience_threshold_does_not_reopen_excluded_sections(heading):
    text = heading+'\nAt least 2 years of experience in NLP.'
    spans = segment(text_document(text), input_context='AUTO')
    assert all(s.section in ('benefits','application_instructions') for s in spans)


@pytest.mark.parametrize('text', ['At least 2 years of experience will be gained during this program.',
    'Ít nhất 2 năm kinh nghiệm sẽ được tích lũy qua chương trình này.'])
def test_future_experience_offer_is_not_a_candidate_threshold(text):
    from app.services.jd_extractor.structure import requiredness
    spans = segment(text_document(text), input_context='AUTO')
    assert all(requiredness(text[s.start:s.end],s.section) == 'INFORMATIONAL' for s in spans)


@pytest.mark.parametrize('text', ['Ít nhất 2 năm kinh nghiệm với Python là một lợi thế.',
    'Tối thiểu 2 năm kinh nghiệm với Python là một điểm cộng.'])
def test_a_preferred_threshold_does_not_become_mandatory(text):
    from app.services.jd_extractor.structure import requiredness
    assert requiredness(text, 'requirements') == 'PREFERRED'


@pytest.mark.parametrize('predicate', ['Tư duy logic tốt.', 'Có khả năng phân tích dữ liệu.',
                                    'Thành thạo Python.'])
def test_flattened_vietnamese_requirement_heading_opens_all_its_requirements(predicate):
    from app.services.jd_extractor.structure import requiredness
    text = 'Mô tả công việc: Xây dựng phần mềm. Yêu cầu '+predicate+' Quyền lợi: Được đào tạo Docker.'
    spans = segment(text_document(text), input_context='AUTO')
    modes = [(text[s.start:s.end],requiredness(text[s.start:s.end],s.section).value) for s in spans]
    assert any(predicate in value and mode == 'REQUIRED' for value,mode in modes)
    assert all(mode == 'INFORMATIONAL' for value,mode in modes if 'Docker' in value)


def test_requirement_object_is_not_a_flattened_section_heading():
    text = 'Mô tả công việc: Phân tích Yêu cầu Có độ phức tạp cao.'
    assert all(s.section == 'responsibilities' for s in segment(text_document(text)))


@pytest.mark.parametrize('title', ['Product', 'Data Platform', 'AlphaOps'])
def test_explicit_position_fragment_is_an_unresolved_role(engine, title):
    text = '3 năm kinh nghiệm trong vai trò BA hoặc vị trí '+title+' tương đương.'
    value = engine.extract(text_document(text), document_id='role-fragment', input_context='REQUIREMENTS')
    assert any(m.surface == title and m.entity_type == 'ROLE' for m in value.mentions)
    assert not any(title in m.surface and m.entity_type == 'TECHNICAL_SKILL' for m in value.mentions)
    roles = [a for a in value.requirement_atoms if a.category == 'experience']
    assert len(roles) == 2
    assert all(a.experience_constraint and a.experience_constraint.duration.value == 3 for a in roles)


@pytest.mark.parametrize('text', ['Experience with RBAC roles: Admin.',
                                'Có kinh nghiệm triển khai tại vị trí X.'])
def test_access_roles_and_physical_positions_are_not_occupations(text):
    from app.services.role_spans import role_spans
    assert not role_spans(text)


def test_explicit_slash_role_list_keeps_every_unknown_member_and_amount(engine):
    text = '3 năm kinh nghiệm ở vị trí AlphaOps/BetaOps/GammaOps.'
    value = engine.extract(text_document(text), document_id='typed-role-list', input_context='REQUIREMENTS')
    assert {m.surface for m in value.mentions if m.entity_type == 'ROLE'} == {'AlphaOps','BetaOps','GammaOps'}
    roles = [a for a in value.requirement_atoms if a.category == 'experience']
    assert len(roles) == 3 and all(a.experience_constraint and a.experience_constraint.duration.value == 3 for a in roles)


def test_a_comma_does_not_turn_adjacent_technologies_into_titles(engine):
    text = '3 năm kinh nghiệm ở vị trí AlphaOps, Python and Java.'
    value = engine.extract(text_document(text), document_id='role-and-tech', input_context='REQUIREMENTS')
    assert {m.surface for m in value.mentions if m.entity_type == 'TECHNICAL_SKILL' and m.concept_id} >= {'Python','Java'}
    assert not any(m.surface in ('Python','Java') and m.entity_type == 'ROLE' for m in value.mentions)


def test_role_list_amount_reaches_a_locally_expanded_acronym(engine):
    text = 'Có từ 2–4 năm kinh nghiệm ở vị trí DevOps, Độ tin cậy hệ thống (SRE) hoặc vai trò liên quan.'
    value = engine.extract(text_document(text), document_id='role-definition-list', input_context='REQUIREMENTS')
    sre_ids = {m.id for m in value.mentions if m.entity_type == 'ROLE' and m.surface == 'SRE'}
    assert sre_ids
    assert any(a.experience_constraint and a.experience_constraint.role_mention_id in sre_ids
               and a.experience_constraint.duration.value == 2 and a.experience_constraint.duration.upper_value == 4
               for a in value.requirement_atoms)


def test_independent_knowledge_cannot_borrow_a_role_list_amount():
    from app.services.role_spans import role_list_connector
    text = '3 years experience in role AlphaOps, Knowledge of permissions (DBA)'
    assert not role_list_connector(text, text.index('AlphaOps')+len('AlphaOps'), text.index('DBA'))


@pytest.mark.parametrize('title', ['Project Manager', 'IT Project Manager'])
def test_specific_management_title_does_not_collapse_to_generic_manager(engine, title):
    text = 'Minimum 3 years of experience as a '+title+' or Business Analyst.'
    value = engine.extract(text_document(text), document_id='specific-management', input_context='REQUIREMENTS')
    assert any(m.surface == title and m.entity_type == 'ROLE' for m in value.mentions)
    assert not any(m.surface == 'Manager' and m.entity_type == 'ROLE' for m in value.mentions)
