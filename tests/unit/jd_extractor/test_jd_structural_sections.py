"""Source semantics and preservation guards; these fixtures are not human gold."""
import asyncio
import json
from pathlib import Path

import pytest

from app.services.jd_extractor import JDExtractor
from app.services.jd_extractor.structure import section_name
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document

ROOT = Path(__file__).resolve().parents[3]


def active(value):
    return [c for c in value.requirement_clauses if c.requiredness in ('REQUIRED', 'PREFERRED')]


def source(clause):
    return ''.join(e.text for e in clause.evidence)


@pytest.fixture(scope='module')
def real_extract():
    taxonomy = asyncio.run(taxonomy_from(ROOT / 'data/taxonomy_runtime/taxonomy_v4.2.11.json'))
    def extract(text, context='AUTO'):
        result = JDExtractor(taxonomy).extract(text_document(text), document_id='source-regression',
                                             input_context=context)
        for clause in result.requirement_clauses:
            for ev in clause.evidence:
                assert text[ev.start:ev.end] == ev.text
        return result
    extract.taxonomy=taxonomy
    return extract


@pytest.fixture(scope='module')
def cases():
    return json.loads((ROOT / 'tests/fixtures/jd_structural_sources.json').read_text(encoding='utf-8'))['cases']


@pytest.mark.parametrize('heading', ['Job Requirement', 'Job Requirements', 'Request',
    'Requirements Skills and Knowledge', 'Required knowledge and skills', 'NGOẠI NGỮ'])
def test_editorial_heading_variants_open_only_their_section(extract, heading):
    result = extract('Job Description\nDevelop Python services.\n' + heading + ':\nPython\nBenefits\nDocker')
    assert [source(c) for c in active(result)] == ['Python']
    assert section_name(heading) in ('requirements', 'technical_skills')


@pytest.mark.parametrize('heading', ['Hướng dẫn ứng tuyển', 'How to apply', 'Application instructions'])
def test_application_boundary_closes_and_explicit_requirement_can_reopen(extract, heading):
    result = extract('Requirements\nPython\n' + heading + ':\nSend CV using Docker.\n'
                     'Requirements\nSQL')
    assert [source(c) for c in active(result)] == ['Python', 'SQL']


@pytest.mark.parametrize('text', ['Request handling with Python', 'Ability to design application instructions',
    'Knowledge of job requirements analysis', 'Có kỹ năng hướng dẫn ứng viên sử dụng Python'])
def test_heading_words_inside_a_requirement_are_not_editorial(text):
    assert section_name(text) is None


@pytest.mark.parametrize('text', ['Candidates must provide information about security controls:',
    'Ứng viên cần cung cấp thông tin về kiến trúc hệ thống:',
    'Ability to design a form labelled "Applicants must submit CV:"'])
def test_document_instruction_requires_application_intent_and_unquoted_scope(text):
    from app.services.jd_extractor.editorial_headings import application_instruction_spans
    assert application_instruction_spans(text) == []


@pytest.mark.parametrize('text', ['Experience with Python (Job Requirement: Docker) and SQL.',
    'Knowledge of a field named "Job Requirement: Python" and SQL.'])
def test_nested_editorial_words_do_not_change_section_or_offsets(text):
    from app.services.jd_extractor.structure import segment
    spans=segment(text_document('Requirements\n'+text))
    assert len(spans)==1
    assert spans[0].section=='requirements'
    assert ('Requirements\n'+text)[spans[0].start:spans[0].end]==text


def test_flattened_application_header_keeps_earlier_technical_content(extract):
    result = extract('Yêu cầu: Python • SQL Hướng dẫn ứng tuyển: Gửi CV • Docker')
    required = ' '.join(source(c) for c in active(result))
    assert 'Python' in required and 'SQL' in required
    assert 'Gửi CV' not in required and 'Docker' not in required


def test_source_job_requirement_is_not_inherited_responsibility(real_extract, cases):
    case = cases['it_job_posting-023b4393ab0f0123d83197d1']
    result = real_extract(case['text'], case['input_context'])
    required = ' '.join(source(c) for c in active(result))
    assert 'Graduated from university' in required
    assert 'Programming languages: Python' in required
    assert 'Develop, apply, optimize' not in required


def test_source_application_and_marketing_are_not_scoring_requirements(real_extract, cases):
    case = cases['tinix-1047ccee2cf83da94e8584bc']
    result = real_extract(case['text'], case['input_context'])
    required = ' '.join(source(c) for c in active(result))
    assert 'Tốt nghiệp Đại học' in required and 'FastAPI' in required
    assert 'Thông tin cá nhân' not in required
    assert 'Số điện thoại' not in required
    assert 'Ai yêu' not in required


def test_sentence_then_single_dash_bullet_separates_independent_education_and_role(extract):
    result = extract('Requirements\nTốt nghiệp đại học chuyên ngành CNTT hoặc chuyên ngành tương đương. '
                     '- Đã có kinh nghiệm ở vị trí Tester.')
    assert len(active(result)) == 2
    assert 'Tester' not in source(active(result)[0])
    assert 'Tốt nghiệp' not in source(active(result)[1])


@pytest.mark.parametrize('tail', ['or similar', 'or similar tools', 'hoặc công cụ tương tự'])
def test_equivalent_list_tail_is_an_open_relation_not_a_technology(extract, tail):
    result = extract('Requirements\nExperience with Python, SQL, ' + tail + '.')
    assert not any(m.surface.casefold() in ('similar', 'similar tools', 'công cụ tương tự') for m in result.mentions)
    assert active(result)[0].expression.type == 'OPEN_ANY_OF'


def test_role_reference_is_not_an_unknown_technical_skill(real_extract):
    result = real_extract('Từ 2 năm kinh nghiệm ở vị trí tương đương.', 'REQUIREMENTS')
    assert not any(m.entity_type == 'TECHNICAL_SKILL' for m in result.mentions)
    assert any(a.unsupported_scope for a in result.requirement_atoms) or any(
        r.mandatory and not r.resolved for r in result.review_items)


def test_open_list_keeps_unknown_named_sibling_and_independent_conjunction(extract):
    result = extract('Requirements\nPython, QuantumWidget or similar tools, and SQL')
    assert any(m.surface == 'QuantumWidget' for m in result.mentions)
    assert any(m.surface == 'SQL' for m in result.mentions)


@pytest.mark.parametrize('phrase', ['similarity search', 'equivalence partitioning'])
def test_equivalence_words_in_a_technique_are_not_discarded(phrase):
    from app.services.jd_extractor.relations import equivalence_phrase_only
    assert not equivalence_phrase_only(phrase)


@pytest.mark.parametrize('bridge', ['in the field of', 'in the area of', 'trong lĩnh vực'])
def test_field_experience_duration_belongs_to_the_named_technical_object(extract, bridge):
    result = extract('Requirements\nAt least 2 years of experience ' + bridge + ' Python.')
    atom = next(a for a in result.requirement_atoms if a.skill_duration)
    assert atom.skill_duration.value == 2 and atom.skill_duration.comparator == 'GTE'
    assert atom.unsupported_scope is None
    assert not any(a.experience_constraint for a in result.requirement_atoms)


def test_source_nlp_duration_is_not_unrestricted_career_experience(real_extract):
    result = real_extract('At least 2 years of experience in the field of Natural Language Processing (NLP).', 'REQUIREMENTS')
    atom = next(a for a in result.requirement_atoms if a.skill_duration)
    assert atom.skill_duration.value == 2
    assert atom.unsupported_scope is None
    assert not any(a.experience_constraint for a in result.requirement_atoms)


def test_unknown_experience_field_stays_scoped_and_reviewable(extract):
    result = extract('Requirements\nAt least 2 years of experience in the field of QuantumWidget.')
    assert any(a.unsupported_scope for a in result.requirement_atoms)
    assert not any(a.experience_constraint and not a.experience_constraint.role_mention_id
                   and not a.unsupported_scope for a in result.requirement_atoms)


@pytest.mark.parametrize('cv_text,full_credit', [
    ('Work Experience\nSoftware Engineer at Acme\n01/2021 - 01/2026\nUsed Natural Language Processing (NLP).', True),
    ('Skills\nNatural Language Processing (NLP)\nWork Experience\nAccountant at Acme\n01/2021 - 01/2026\nManaged accounts.', False),
])
def test_nlp_tenure_uses_direct_dated_evidence_not_unrelated_career_years(real_extract, cv_text, full_credit):
    from datetime import date
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from app.domain.scoring import ScoringConfig
    jd=real_extract('At least 2 years of experience in the field of Natural Language Processing (NLP).','REQUIREMENTS')
    cv=CVExtractor(real_extract.taxonomy).extract(text_document(cv_text),document_id='cv-nlp')
    draft=MatchingEngine(real_extract.taxonomy).match(jd,cv,reference_date=date(2026,11,5))
    scores=ScoringEngine().score(draft,ScoringConfig(),config_version='nlp-regression',jd_metadata=jd)
    assert (scores.required_score == 100) is full_credit


def test_unquantified_experience_preference_is_retained_without_inventing_years(real_extract):
    result=real_extract('Có kinh nghiệm là một lợi thế.','REQUIREMENTS')
    assert active(result)[0].requiredness == 'PREFERRED'
    assert any(a.category=='experience' and a.unsupported_scope=='UNQUANTIFIED_EXPERIENCE_REQUIRES_REVIEW'
               and a.experience_constraint is None for a in result.requirement_atoms)


@pytest.mark.parametrize('text,actions,object_text,purpose', [
    ('Có kỹ năng phân tích dữ liệu ghi âm để đưa ra vấn đề và giải pháp.',
     ['ANALYZE'], 'dữ liệu ghi âm', 'đưa ra vấn đề và giải pháp'),
    ('Ability to design and deploy distributed services in order to reduce latency.',
     ['DESIGN', 'DEPLOY'], 'distributed services', 'reduce latency'),
])
def test_compositional_action_preserves_object_and_purpose(real_extract, text, actions, object_text, purpose):
    result = real_extract(text, 'REQUIREMENTS')
    owner = next(m for m in result.mentions if m.detection_metadata.get('source_action_frame'))
    frame = json.loads(owner.detection_metadata['source_action_frame'])
    assert frame['actions'] == actions
    assert frame['object_text'] == object_text and frame['purpose'] == purpose
    assert owner.entity_type == 'CAPABILITY'
    assert not any(m.entity_type == 'TECHNICAL_SKILL' and m.surface.casefold() in
                   ('design', 'deploy', 'phân tích', 'building') for m in result.mentions)


def test_training_coordination_retains_missing_object_and_preference(real_extract):
    result = real_extract('Có kinh nghiệm đào tạo và huấn luyện là một lợi thế.', 'REQUIREMENTS')
    owner = next(m for m in result.mentions if m.detection_metadata.get('source_action_frame'))
    frame = json.loads(owner.detection_metadata['source_action_frame'])
    assert frame['actions'] == ['TRAIN', 'COACH']
    assert frame['object_text'] == ''
    assert all(c.requiredness == 'PREFERRED' for c in active(result))
    assert not any('lợi thế' in m.surface for m in result.mentions)
    from scripts.remaining_jd_audit import primary_gate
    assert primary_gate(result, 'Có kinh nghiệm đào tạo và huấn luyện là một lợi thế.') != 'PASS'


def test_action_proof_requires_object_context_and_purpose():
    from app.services.source_criteria import whole_predicate, candidate_proves
    from types import SimpleNamespace
    required = whole_predicate('analyze audio data in order to identify defects')
    assert required is not None
    assert candidate_proves(required, SimpleNamespace(surface='analyzed audio data in order to identify defects'))
    assert not candidate_proves(required, SimpleNamespace(surface='audio data'))
    assert not candidate_proves(required, SimpleNamespace(surface='analyzed financial data in order to identify defects'))
    assert not candidate_proves(required, SimpleNamespace(surface='analyzed audio data'))


def test_typed_compound_name_does_not_collapse_to_its_known_prefix(real_extract):
    result=real_extract('Experience with tools like React Query, SWR, or similar.', 'REQUIREMENTS')
    owner=next(m for m in result.mentions if m.surface=='React Query')
    assert owner.concept_id is None
    parent=next(m for m in result.mentions if m.surface=='React')
    assert 'NAMED_OBJECT_CONTEXT_ARGUMENT' in parent.detection_reasons
    assert not any(parent.id in a.mention_ids for a in result.requirement_atoms)
    assert any(owner.id in a.mention_ids for a in result.requirement_atoms)


def test_approved_whole_name_and_separate_list_members_stay_intact(real_extract):
    result=real_extract('Tools: React Native, Python and Docker.', 'REQUIREMENTS')
    assert any(m.surface=='React Native' and m.concept_id for m in result.mentions)
    assert any(m.surface=='Python' and m.concept_id for m in result.mentions)
    assert any(m.surface=='Docker' and m.concept_id for m in result.mentions)


def test_adjacent_approved_names_are_not_reinvented_as_one_unknown_compound(real_extract):
    result=real_extract('Frameworks: Django Flask', 'REQUIREMENTS')
    assert {m.surface for m in result.mentions if m.concept_id} >= {'Django','Flask'}
    assert not any(m.surface=='Django Flask' for m in result.mentions)


def test_flattened_requirements_and_benefits_are_not_one_whole_heading(extract):
    result=extract('Requirements • Python • SQL Benefits • Docker')
    required=' '.join(source(c) for c in active(result))
    assert 'Python' in required and 'SQL' in required
    assert 'Docker' not in required


def test_compound_name_never_owns_a_partial_unicode_word(extract):
    result=extract('Requirements\nTools: Python Kỹ năng giao tiếp tốt.')
    assert any(m.surface=='giao tiếp' and m.concept_id for m in result.mentions)
    assert not any(m.surface=='Python K' for m in result.mentions)


def test_generic_label_suffix_keeps_the_preceding_named_object():
    from app.services.jd_extractor.structure import segment
    text='Requirements: Python • Knowledge: SQL • AI knowledge: Docker'
    spans=segment(text_document(text))
    assert any(text[s.start:s.end]=='AI knowledge: Docker' for s in spans)


def test_strong_flattened_english_headings_without_colons_recover_sections(extract):
    result=extract('Job Description: Build services. JOB REQUIREMENTS Experience with Python Preferred Qualifications Experience with Docker COMPENSATION & BENEFITS Free SQL training')
    required=' '.join(source(c) for c in active(result) if c.requiredness.value=='REQUIRED')
    preferred=' '.join(source(c) for c in active(result) if c.requiredness.value=='PREFERRED')
    assert 'Python' in required and 'Docker' in preferred
    assert 'SQL' not in required+preferred


@pytest.mark.parametrize('text,terms', [
    ('Tools: Looker Studio Excel nâng cao', ('Excel nâng cao',)),
    ('Framework: Angular State management (Redux)', ('State management',)),
    ('Tools: Node.js Mobile automation testing tools', ('Mobile automation testing',)),
])
def test_compound_name_cannot_cut_across_an_approved_name(real_extract,text,terms):
    result=real_extract(text,'REQUIREMENTS')
    for term in terms:
        assert any(m.surface==term and m.concept_id for m in result.mentions)


def test_experience_at_employer_is_not_a_work_location_boundary(real_extract):
    text='Tốt nghiệp đại học. - Ưu tiên có kinh nghiệm làm việc tại các công ty công nghệ - Tối thiểu 3 năm kinh nghiệm Python'
    result=real_extract(text,'REQUIREMENTS')
    assert any('3 năm' in source(c) and 'Python' in source(c) for c in active(result))


def test_operational_sentence_without_space_cannot_hide_competencies(real_extract):
    result=real_extract('Có thể đi công tác ngoại tỉnh.Trung thực, nhiệt tình, có trách nhiệm.','REQUIREMENTS')
    assert any(m.surface=='nhiệt tình' and m.concept_id for m in result.mentions)


def test_recruitment_count_is_not_a_criterion(real_extract):
    result=real_extract('Vị trí tuyển dụng: 2. - Có hiểu biết Python.','REQUIREMENTS')
    assert all('tuyển dụng' not in source(c) for c in active(result))


def test_age_field_recovery_preserves_independent_bullet_duration_scope(real_extract):
    result=real_extract('Độ tuổi 22 - 28 - Tốt nghiệp cao đẳng, đại học. - Kinh nghiệm làm việc 1 – 2 năm - Năng động, thân thiện, hòa đồng - Có chứng chỉ MCSA, CCNA càng tốt','REQUIREMENTS')
    duration=[c for c in active(result) if '1 – 2 năm' in source(c)]
    assert len(duration)==1 and 'Năng động' not in source(duration[0])


@pytest.mark.parametrize('text',['Có kinh nghiệm quản lý chất lượng sản phẩm.', 'Experience in designing services.'])
def test_action_experience_never_becomes_a_bare_ability_requirement(real_extract,text):
    result=real_extract(text,'REQUIREMENTS')
    from app.services.source_criteria import atom_proof
    proofs = [atom_proof(result, a) for a in result.requirement_atoms]
    assert any(p and p.modality == 'EXPERIENCE' for p in proofs)
    assert not any(p and p.modality == 'ABILITY' for p in proofs)


def test_solving_technical_objects_is_not_automatically_a_soft_skill(real_extract):
    result=real_extract('Ability to solve equations.','REQUIREMENTS')
    assert result.requirement_atoms[0].category=='technical'


@pytest.mark.parametrize('text',['Yêu thích công việc UI/UX.', 'Interested in Python.', 'Passionate about Docker.'])
def test_interest_does_not_establish_technical_proficiency(real_extract,text):
    result=real_extract(text,'REQUIREMENTS')
    assert any(a.unsupported_scope=='INTEREST_NOT_PROFICIENCY_REQUIRES_REVIEW' for a in result.requirement_atoms)


@pytest.mark.parametrize('issuer',['Acme Labs','Example Group'])
def test_application_boundary_keeps_uncertain_issuer_but_excludes_request_verb(extract,issuer):
    text='Requirements: Python '+issuer+' yêu cầu ứng viên ứng tuyển cần cung cấp chi tiết thông tin sau: Họ tên, số điện thoại'
    result=extract(text)
    assert any('Python' in source(c) for c in active(result))
    assert all('yêu cầu' not in source(c) and 'số điện thoại' not in source(c) for c in active(result))


def test_explicit_preference_for_candidates_is_preferred(real_extract):
    result=real_extract('Preference for candidates with at least 1.5 years of equivalent experience.','REQUIREMENTS')
    assert active(result) and all(c.requiredness=='PREFERRED' for c in active(result))


@pytest.mark.parametrize('label',['Backend','Flutter','Data Skills','Collaboration'])
def test_unknown_field_cannot_silently_end_a_confirmed_requirement_section(extract,label):
    result=extract('Requirements: Python. '+label+': Docker. Benefits: SQL training')
    text=' '.join(source(c) for c in active(result))
    assert 'Python' in text and 'Docker' in text and 'SQL' not in text


def test_unknown_field_cannot_open_requirements_without_source_evidence(extract):
    result=extract('About us: Build services. Our Platform: Python. Our Clients: Docker.')
    assert not active(result)


@pytest.mark.parametrize('text,terms',[
    ('Requirements\n• Basic DevOps skills: Docker, VPS, deployment.',('Docker','VPS')),
    ('Requirements\n• Communication skills: excellent communication and teamwork skills.',('teamwork',)),
    ('Requirements\n• Computer skills: Professional in SQL, Excel, R/Python/SPSS.',('SQL','Excel','Python','SPSS')),
    ('Requirements\nStrong English skills: Ability to understand technical documentation.',('English',)),
])
def test_field_label_and_contents_both_keep_their_known_entities(real_extract,text,terms):
    result=real_extract(text)
    for term in terms:
        assert any(m.surface==term and m.concept_id for m in result.mentions)


def test_flattened_named_fields_do_not_become_one_capability_owner(real_extract):
    text='JOB REQUIREMENTS: Strong English skills: Ability to understand documentation Technical foundation: 3 years experience with Python and TensorFlow Version control: Proficiency with Git Benefits: Free Docker training'
    result=real_extract(text)
    for term in ('English','Python','TensorFlow','Git'):
        assert any(m.surface==term and m.concept_id for m in result.mentions)
    assert all('Free Docker' not in source(c) for c in active(result))


def test_sentence_candidate_cues_recover_requirements_inside_unheaded_auto_text(real_extract):
    text='Develop services. Có tư duy logic. Thành thạo SQL. Tốt nghiệp đại học CNTT. Địa điểm: Hà Nội Kinh nghiệm: 1 Năm'
    result=real_extract(text)
    text_active=' '.join(source(c) for c in active(result))
    assert 'SQL' in text_active and 'Tốt nghiệp' in text_active and 'Develop services' not in text_active


def test_bare_key_requirements_heading_resumes_a_flattened_document(extract):
    result=extract('Job description Build services. Key requirements Experience with Python. Benefits: Docker training')
    assert any('Python' in source(c) for c in active(result))


def test_single_inline_plus_is_not_a_bullet_detaching_a_shared_duration(real_extract):
    result=real_extract('Requirements: Minimum 3 years with Node.js + TypeScript. Benefits: Docker training')
    assert any('Node.js + TypeScript' in source(c) for c in active(result))


@pytest.mark.parametrize('text',[
    'Tiếng Anh: giao tiếp tốt, đọc hiểu tài liệu.',
    'Ngôn ngữ & Frameworks: Python, Django, Flask.',
    'Lập trình viên Fullstack Back-end: Python, Docker.',
])
def test_english_field_suffix_cannot_cut_a_vietnamese_label(real_extract,text):
    result=real_extract(text,'REQUIREMENTS')
    assert all(source(c) not in ('Tiếng','Ngôn ngữ &','Lập trình viên') for c in active(result))
    assert any('Python' in source(c) or 'Tiếng Anh' in source(c) for c in active(result))


@pytest.mark.parametrize('text',['Nam/nữ tuổi từ 21 – 35','Năm sinh từ 1996-2000','Location: Ha Noi, Da Nang, Ho Chi Minh.'])
def test_operational_age_birth_year_and_location_are_not_competencies(real_extract,text):
    result=real_extract(text+'\nPython','REQUIREMENTS')
    assert all(source(c)!=text for c in active(result))


def test_flattened_middle_dot_sections_keep_real_requirements(extract):
    result=extract('Required Qualifications and Skills Education & Experience · Python · AWS Benefits · Docker')
    required=' '.join(source(c) for c in active(result))
    assert 'Python' in required and 'AWS' in required and 'Docker' not in required


def test_requirement_word_inside_language_certificate_field_is_not_a_new_header():
    from app.services.jd_extractor.structure import segment
    text='Ngoại ngữ: tiếng Anh • Chứng chỉ tiếng Anh yêu cầu: tối thiểu B1'
    spans=segment(text_document(text),input_context='REQUIREMENTS')
    assert any(text[s.start:s.end]=='Chứng chỉ tiếng Anh yêu cầu: tối thiểu B1' for s in spans)


def test_unresolved_name_in_typed_slot_is_not_discarded_as_a_free_adjective(extract):
    result=extract('Requirements\nTools: Similar')
    assert any(m.surface=='Similar' for m in result.mentions)


@pytest.mark.parametrize('text', ['design or deploy services', 'design and deploy or optimize services',
    'design 3 services', 'analyze complex requirements'])
def test_unresolved_action_logic_quantities_and_degree_never_get_automatic_proof(text):
    from app.services.source_criteria import whole_predicate
    assert whole_predicate(text) is None


@pytest.mark.parametrize('text', ['analyze logs. also design services',
    'design two services', 'design services when servers fail', 'design '+('service '*120)])
def test_action_literal_proof_cannot_hide_sentences_counts_conditions_or_unbounded_text(text):
    from app.services.source_criteria import whole_predicate
    assert whole_predicate(text) is None


@pytest.mark.parametrize('text', ['No ability to design services', 'Không có khả năng thiết kế dịch vụ',
    'Tools: Building', 'Job responsibilities: design services'])
def test_action_frame_does_not_invent_positive_ability_from_negation_or_metadata(text):
    from app.services.source_actions import action_frame
    assert action_frame(text) is None


@pytest.mark.parametrize('cv_text,status,score', [
    ('Projects\nAudio pipeline\nAnalyzed audio data in order to identify defects.', 'SATISFIED',100),
    ('Projects\nAudio pipeline\nAnalyzed financial data in order to identify defects.', 'MISSING',0),
    ('Projects\nAudio pipeline\nAnalyzed audio data.', 'MISSING',0),
    ('Skills\nanalyze audio data in order to identify defects', 'SATISFIED',85),
    ('Projects\nAudio pipeline\nNever analyzed audio data in order to identify defects.', 'MISSING',0),
])
def test_compositional_action_matching_and_scoring_keeps_evidence_levels(real_extract, cv_text, status, score):
    from datetime import date
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from app.domain.scoring import ScoringConfig
    jd=real_extract('Ability to analyze audio data in order to identify defects.', 'REQUIREMENTS')
    cv=CVExtractor(real_extract.taxonomy).extract(text_document(cv_text),document_id='cv-action')
    draft=MatchingEngine(real_extract.taxonomy).match(jd,cv,reference_date=date(2026,11,5))
    assert draft.requirement_matches[0].status == status
    scores=ScoringEngine().score(draft,ScoringConfig(),config_version='action-regression',jd_metadata=jd)
    assert scores.required_score == score
    if cv_text.startswith('Skills'):
        assert all(m.assertion != 'USED' for m in cv.mentions)
