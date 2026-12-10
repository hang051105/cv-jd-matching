"""Source-level controls for the Chapter 4 root causes; no score-gate bypass."""
import asyncio
from pathlib import Path

import pytest

from app.services.jd_extractor import JDExtractor
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jobs.review_validation import validate_positive_scoring_scope
from app.domain.scoring import ScoringConfig
from scripts.remaining_jd_audit import primary_gate
from app.core.exceptions import WorkflowError


@pytest.fixture(scope='module')
def extract():
    taxonomy=asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.12.json')))
    def run(text):
        value=JDExtractor(taxonomy).extract(text_document(text),document_id='repair-control',
            input_context='REQUIREMENTS',automatic=True)
        assert all(text[m.evidence.start:m.evidence.end]==m.surface for m in value.mentions)
        return value
    return run


@pytest.mark.parametrize('source', [
    "A proven track record of effective 5 years' experience in Finance.",
    "At least 5 years of experience in Finance.",
])
def test_unresolved_dated_experience_object_does_not_become_a_skill(extract, source):
    jd = extract(source)
    atom, = jd.requirement_atoms
    assert atom.category == 'experience'
    assert atom.skill_duration is None
    assert atom.experience_constraint.duration.value == 5
    assert atom.experience_constraint.role_mention_id is None
    assert atom.unsupported_scope == 'EXPERIENCE_OBJECT_REQUIRES_SCOPE_REVIEW'
    assert any('Finance' in ev.text for ev in atom.evidence)
    with pytest.raises(WorkflowError) as error:
        validate_positive_scoring_scope(jd, ScoringConfig())
    assert error.value.code == 'UNSUPPORTED_SCORING_SCOPE'


def test_known_industry_and_technology_keep_their_duration_types(extract):
    industry, = extract('5 years of experience in Financial Services.').requirement_atoms
    assert industry.experience_constraint.industry_mention_id
    assert industry.skill_duration is None
    technology, = extract('At least 3 years of experience in Java.').requirement_atoms
    assert technology.skill_duration.value == 3
    assert technology.experience_constraint is None


@pytest.mark.parametrize('label',['Kỹ năng bắt buộc:','3. Yêu cầu khác:'])
def test_heading_retains_real_child_and_unknown_sibling(extract,label):
    text=label+'\nPython and AlienTool'
    value=extract(text)
    assert any(m.surface=='Python' and m.concept_id for m in value.mentions)
    assert any(m.surface=='AlienTool' for m in value.mentions)
    assert not any(c.expression.type=='AMBIGUOUS' and c.expression.source_text==label for c in value.requirement_clauses)
    assert primary_gate(value,text)!='PASS'


def test_basic_parent_keeps_preference_and_source_qualifier(extract):
    text='Requirements\nPython\nNice-to-have\nBasic knowledge of:\nDocker\nRedis\nFamiliar with Git.'
    value=extract(text)
    clauses=value.requirement_clauses
    assert clauses[0].requiredness=='REQUIRED'
    parent=next(c for c in clauses if any('Basic knowledge of:' in e.text for e in c.evidence))
    assert parent.requiredness=='PREFERRED' and parent.expression.type=='ALL_OF'
    assert len(parent.expression.children)==2
    assert next(c for c in clauses if any('Familiar with Git' in e.text for e in c.evidence)).requiredness=='PREFERRED'
    validate_positive_scoring_scope(value,ScoringConfig())


def test_graduate_parent_types_fields_and_keeps_open_choice(extract):
    value=extract('Final-year student or recent graduate in:\nComputer Science\nSoftware Engineering\nor related fields\nBasic knowledge of:\nPython')
    fields=[m for m in value.mentions if m.surface in ('Computer Science','Software Engineering')]
    assert len(fields)==2 and all(m.entity_type=='MAJOR' for m in fields)
    assert value.requirement_clauses[0].expression.type=='OPEN_ANY_OF'
    assert value.requirement_clauses[-1].expression.type=='ATOM'
    # Unknown major remains unresolved; no technical concept is repurposed.
    assert next(m for m in fields if m.surface=='Software Engineering').concept_id is None


@pytest.mark.parametrize('offer',[
    'Work from a smart office in the tech hub of [LOCATION].',
    'Our team boasts a culture of continuous learning, providing sponsored certifications.',
    'In return, we offer competitive benefits and training.',
    '<ORGANIZATION> is a global leader in financial services providing strategic advice.',
])
def test_employer_offer_is_not_candidate_requirement(extract,offer):
    value=extract('Requirements\nPython\n'+offer)
    assert len(value.requirement_clauses)==1
    assert len(value.requirement_atoms)>=1
    active={mid for a in value.requirement_atoms if a.id==value.requirement_clauses[0].expression.atom_id for mid in a.mention_ids}
    assert {m.surface for m in value.mentions if m.id in active}=={'Python'}


def test_employer_question_requires_offer_context(extract):
    value=extract('Requirements\nPython\nWhy Acme?\nWe offer competitive benefits.')
    assert len(value.requirement_clauses)==1
    value=extract('Requirements\nPython\nWhy Python?\nMust know SQL.')
    assert any(m.surface=='SQL' for m in value.mentions)
    sql_ids={m.id for m in value.mentions if m.surface=='SQL'}
    assert any(sql_ids.intersection(a.mention_ids) for a in value.requirement_atoms)


@pytest.mark.parametrize('separator',['; ','. '])
def test_mixed_offer_retains_actual_applicant_obligation(extract,separator):
    value=extract('Requirements\nPython\nIn return, we offer training'+separator+'candidates must know SQL.')
    def leaves(node):return {node.atom_id} if node.type=='ATOM' else set().union(*(leaves(c) for c in node.children))
    active_atoms=set().union(*(leaves(c.expression) for c in value.requirement_clauses))
    active_ids={mid for atom in value.requirement_atoms if atom.id in active_atoms for mid in atom.mention_ids}
    assert {'Python','SQL'}<={m.surface for m in value.mentions if m.id in active_ids}
    assert any('SQL' in e.text for c in value.requirement_clauses for e in c.evidence)


@pytest.mark.parametrize('text',[
    'Ability to convey complex ideas clearly, both to technical teams and external stakeholders.',
    'The ability to work both independently and collaboratively in a startup-like culture.',
])
def test_interpersonal_predicate_preserves_entire_scope(extract,text):
    value=extract(text)
    assert len(value.requirement_atoms)==1
    atom=value.requirement_atoms[0]
    assert atom.category=='soft_skill' and atom.qualifier=='NORMAL' and atom.unsupported_scope is None
    owner=next(m for m in value.mentions if m.id in atom.mention_ids)
    assert 'stakeholders' in owner.surface or 'startup-like culture' in owner.surface
    validate_positive_scoring_scope(value,ScoringConfig())


def test_single_programming_duration_has_local_owner(extract):
    value=extract('Có hơn 6 tháng viết mã bằng ngôn ngữ Golang')
    assert len(value.requirement_atoms)==1
    atom=value.requirement_atoms[0]
    assert atom.skill_duration.value==6 and atom.skill_duration.unit=='months'
    assert atom.skill_duration.comparator=='GT' and atom.unsupported_scope is None


def test_backend_duration_is_not_assigned_to_an_illustrative_list(extract):
    value = extract('Có hơn 6 tháng viết mã backend bằng các ngôn ngữ như Golang và Python')
    assert not any(a.skill_duration for a in value.requirement_atoms)


def test_interpersonal_matching_requires_full_source_object():
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from datetime import date
    taxonomy=asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.12.json')))
    text='Ability to convey complex ideas clearly, both to technical teams and external stakeholders.'
    jd=JDExtractor(taxonomy).extract(text_document(text),document_id='jd',input_context='REQUIREMENTS',automatic=True)
    scores=[]
    for statement in [text,'Communication','Ability to convey messages.']:
        cv=CVExtractor(taxonomy).extract(text_document('Skills\n'+statement),document_id='cv')
        matches=MatchingEngine(taxonomy).match(jd,cv,reference_date=date(2026,11,6))
        result=ScoringEngine().score(matches,ScoringConfig(),config_version='regression',jd_metadata=jd)
        scores.append(result.requirement_scores[0].score)
    assert scores[0] is not None and scores[0]>0
    assert scores[1]==scores[2]==0


@pytest.mark.parametrize('jid',['2894','8350','6617'])
def test_real_flattened_chapter4_source_boundaries(extract,jid):
    import json
    # Verbatim copies of the three Multiview JDs (see the fixture's source/revision).
    fixture=Path(__file__).resolve().parents[1]/'fixtures'/'chapter4_flattened_jds.json'
    rows=json.loads(fixture.read_text(encoding='utf8'))['jobs']
    source=next(r['text'] for r in rows if str(r['job_id'])==jid)
    value=extract(source)
    active=[' '.join(e.text for e in c.evidence) for c in value.requirement_clauses]
    assert not any(any(fragment in text for fragment in ['Your day-to-day will include:','In return, we offer',
        'A Few Extras:','Our team boasts','A Day in Your Life:','Why EnerGlobe?',
        'Work from a smart office','Collaborating closely with product managers']) for text in active)
    expected={'2894':'Proficiency with tools','8350':'Formal education in Cybersecurity','6617':'growing mastery of Python'}[jid]
    assert any(expected in text for text in active)
    if jid=='2894':assert any('willingness to mentor junior designers' in text for text in active)


def test_learning_from_other_people_does_not_require_their_industry(extract):
    value=extract('Familiarity with Linux environments, basic scripting skills and a keen desire to learn from our industry veterans.')
    assert not any(m.entity_type=='INDUSTRY' and 'veteran' in m.surface for m in value.mentions)
    assert not any(a.category=='experience' for a in value.requirement_atoms)
    assert any(m.entity_type=='SOFT_SKILL' and 'desire to learn from our industry veterans' in m.surface for m in value.mentions)


@pytest.mark.parametrize('heading', ['What We Need', 'What You Provide', 'About You',
    'Who We Believe You Are', 'What you’ll need', 'Your value proposition'])
def test_applicant_profile_heading_keeps_duties_and_benefits_out(extract, heading):
    source = (f'Your role encompasses: • Develop web services using Java. '
              f'{heading}: • At least 3 years of experience in Python. '
              f'Extra Goodies: • The company offers training in SQL.')
    jd = extract(source)
    active = [ev.text for clause in jd.requirement_clauses for ev in clause.evidence]
    assert any('3 years of experience in Python' in text for text in active)
    assert not any('web services' in text or 'offers training' in text for text in active)
    validate_positive_scoring_scope(jd, ScoringConfig())


def test_explicit_applicant_sentence_does_not_open_the_whole_paragraph(extract):
    jd = extract('Your role encompasses: • Build services with Java. '
                 'We seek someone with a working knowledge of Python. '
                 'Additional benefits include training in SQL.')
    active = [ev.text for clause in jd.requirement_clauses for ev in clause.evidence]
    assert any('working knowledge of Python' in text for text in active)
    assert not any('Build services' in text or 'Additional benefits' in text for text in active)


def test_plural_technical_term_preserves_original_evidence(extract):
    jd = extract('Proficient in working with Data Warehouses.')
    target, = [m for m in jd.mentions if m.surface == 'Data Warehouses']
    assert target.canonical_name == 'Data Warehouse'
    assert target.normalization_method == 'ALIAS'
    assert target.evidence.text == 'Data Warehouses'
    validate_positive_scoring_scope(jd, ScoringConfig())


def test_skill_choice_and_learning_intent_keep_separate_evidence(extract):
    from app.services.jd_extractor.automatic_policy import benchmark_scoring_projection

    jd = extract('Basic scripting skills in Python or Bash and an eagerness to learn more about CI/CD pipelines using Jenkins.')
    projected, audit = benchmark_scoring_projection(jd)
    clause, = projected.requirement_clauses
    assert clause.expression.type == 'ANY_OF'
    assert 'Python or Bash' in clause.evidence[0].text
    assert 'Jenkins' not in clause.evidence[0].text
    assert audit['exclusions']
    validate_positive_scoring_scope(projected, ScoringConfig())


def test_degree_alternative_does_not_absorb_separate_minimum_duration(extract):
    from app.services.jd_extractor.automatic_policy import benchmark_scoring_projection
    source = ('You possess a Master’s degree in Data Science, Engineering, or a related field'
              '—or equivalent real-world experience—and have 5+ years of hands-on experience in data analytics.')
    jd = extract(source)
    choice, years = jd.requirement_clauses
    assert choice.expression.type == 'ANY_OF'
    assert '5+ years' not in choice.evidence[0].text
    assert any(m.entity_type == 'DEGREE' and m.canonical_name == 'Thạc sĩ' for m in jd.mentions)
    assert {m.surface for m in jd.mentions if m.entity_type == 'MAJOR'} >= {'Data Science', 'Engineering'}
    projected, audit = benchmark_scoring_projection(jd)
    assert [c.id for c in projected.requirement_clauses] == [years.id]
    atom = next(a for a in projected.requirement_atoms if a.id == years.expression.atom_id)
    assert atom.skill_duration.value == 5
    assert audit['exclusions'][0]['clause_id'] == choice.id


def test_generic_industry_years_survive_removal_of_unscorable_motivation(extract):
    from app.services.jd_extractor.automatic_policy import benchmark_scoring_projection
    jd = extract('Armed with 5+ years of industry experience, you bring both vision and practical know-how in guiding products. '
                 'Your dedication to understanding customer needs sets you apart.')
    projected, audit = benchmark_scoring_projection(jd)
    clause, = projected.requirement_clauses
    atom = next(a for a in projected.requirement_atoms if a.id == clause.expression.atom_id)
    assert atom.experience_constraint.duration.value == 5
    assert atom.experience_constraint.role_mention_id is None
    assert atom.experience_constraint.industry_mention_id is None
    assert len(audit['exclusions']) == 2
    validate_positive_scoring_scope(projected, ScoringConfig())


def test_ideal_degree_preserves_alternative_without_inventing_level(extract):
    jd = extract('A degree in Computer Engineering or a related discipline is ideal, though equivalent hands-on experience is welcomed.')
    clause, = jd.requirement_clauses
    assert clause.requiredness == 'PREFERRED' and clause.expression.type == 'ANY_OF'
    assert any(m.entity_type == 'DEGREE' and not m.concept_id for m in jd.mentions)
    assert any(a.category == 'experience' for a in jd.requirement_atoms)


def test_scoped_equivalent_experience_is_not_replaced_with_general_tenure(extract):
    from app.services.qualification_choice import unquantified_alternative
    jd = extract('A recent graduate with a degree in Computer Science, Business, '
                 'or equivalent hands-on experience in a fast-paced tech environment.')
    assert not any(unquantified_alternative(atom) for atom in jd.requirement_atoms)

def test_recruiting_headings_and_salary_offer_are_not_scoring_requirements(extract):
    source = ("Requirements:\nExperience with Python.\nExtra Highlights\n"
              "Enjoy competitive salary packages, comprehensive healthcare, and professional development programs.\n"
              "Additional Skills:\nExperience with Java.")
    jd = extract(source)
    active = [e.text for c in jd.requirement_clauses if c.requiredness in ('REQUIRED', 'PREFERRED')
              for e in c.evidence]
    assert any('Python' in text for text in active)
    assert any('Java' in text for text in active)
    assert not any('Highlights' in text or 'salary' in text or 'Additional Skills' in text for text in active)
    validate_positive_scoring_scope(jd, ScoringConfig())


def test_explicit_backend_language_owns_months_without_dating_backend_atom(extract):
    jd = extract('Có hơn 6 tháng viết mã backend bằng ngôn ngữ Golang')
    mentions = {m.id: m for m in jd.mentions}
    atoms = {mentions[a.mention_ids[0]].surface: a for a in jd.requirement_atoms if a.mention_ids}
    duration = atoms['Golang'].skill_duration
    assert duration.value == 6 and duration.unit == 'months' and duration.comparator == 'GT'
    assert atoms['backend'].skill_duration is None
    validate_positive_scoring_scope(jd, ScoringConfig())


def test_flattened_education_experience_and_knowledge_keep_independent_evidence(extract):
    source = ('Tốt nghiệp ngành CNTT hoặc các ngành liên quan\n'
              'Có tối thiểu 01 năm kinh nghiệm làm iOS\n'
              'Có kiến thức lập trình Swift/SwiftUI; Restful API')
    jd = extract(source)
    mentions = {m.id: m for m in jd.mentions}
    dated = [a for a in jd.requirement_atoms if a.skill_duration]
    assert len(dated) == 1
    assert mentions[dated[0].mention_ids[0]].surface == 'iOS'
    assert dated[0].skill_duration.value == 1
    assert all(not a.unsupported_scope for a in jd.requirement_atoms)
    # 18/11/2026: each pasted line is its own requirement from the start, so the
    # third line's ';' list splits like any other ';' list (was merged, then re-split).
    assert [[e.text for e in c.evidence] for c in jd.requirement_clauses] == [
        ['Tốt nghiệp ngành CNTT hoặc các ngành liên quan'], ['Có tối thiểu 01 năm kinh nghiệm làm iOS'],
        ['Có kiến thức lập trình Swift/SwiftUI'], ['Restful API']]
    validate_positive_scoring_scope(jd, ScoringConfig())


def test_comma_before_proficiency_preserves_independent_career_range(extract):
    jd = extract('Từ 3-4 năm kinh nghiệm, thành thạo các công nghệ và ngôn ngữ lập trình backend (NodeJS, Typescript).')
    dated, = [a for a in jd.requirement_atoms if a.experience_constraint]
    assert dated.experience_constraint.duration.value == 3
    assert dated.experience_constraint.duration.upper_value == 4
    assert all(a.skill_duration is None for a in jd.requirement_atoms)
    validate_positive_scoring_scope(jd, ScoringConfig())

def test_dated_data_analysis_is_a_skill_and_academic_field_stays_major(extract):
    jd = extract('Có ít nhất 4 năm kinh nghiệm trong phân tích dữ liệu')
    atom, = jd.requirement_atoms
    mention, = [m for m in jd.mentions if m.id in atom.mention_ids]
    assert (mention.surface, mention.canonical_name, mention.entity_type) == (
        'phân tích dữ liệu', 'Data Analytics', 'TECHNICAL_SKILL')
    assert atom.skill_duration.value == 4
    validate_positive_scoring_scope(jd, ScoringConfig())
    degree = extract('Tốt nghiệp đại học chuyên ngành Phân tích dữ liệu.')
    assert any(m.entity_type == 'MAJOR' for m in degree.mentions)


def test_itil_gloss_is_not_a_second_requirement(extract):
    jd = extract('Understanding of ITIL (Information Technology Infrastructure)')
    atom, = jd.requirement_atoms
    mention, = [m for m in jd.mentions if m.id in atom.mention_ids]
    assert mention.canonical_name == 'ITIL'
    validate_positive_scoring_scope(jd, ScoringConfig())


def test_editorial_benefits_and_responsibilities_do_not_become_requirements(extract):
    jd = extract('Yêu cầu chuyên môn\nExperience with Java.\n'
                 'Your insights will feed directly into our transformation roadmap.\n'
                 'Why You’ll Love\nEngaging work culture with regular team outings.\n'
                 'Requirements\nExperience with Python.')
    active = [e.text for c in jd.requirement_clauses if c.requiredness in ('REQUIRED','PREFERRED')
              for e in c.evidence]
    assert active == ['Experience with Java.', 'Experience with Python.']
    validate_positive_scoring_scope(jd, ScoringConfig())

def test_backend_duration_binds_each_explicit_tool(extract):
    jd = extract('3–5 years of professional experience developing backend applications using Python and Django')
    mentions = {m.id:m.surface for m in jd.mentions}
    dated = {mentions[a.mention_ids[0]]:a.skill_duration for a in jd.requirement_atoms if a.skill_duration}
    assert set(dated) == {'Python', 'Django'}
    assert all(x.comparator == 'BETWEEN' and x.value == 3 and x.upper_value == 5 for x in dated.values())
    assert any('backend' in mentions[mid].casefold() and not a.skill_duration
               for a in jd.requirement_atoms for mid in a.mention_ids)
    validate_positive_scoring_scope(jd, ScoringConfig())

def test_independent_mobile_and_react_native_thresholds(extract):
    jd = extract('Tối thiểu 3 năm kinh nghiệm làm Mobile, trong đó ít nhất 2 năm chuyên sâu với React Native.')
    names = {m.id:m.canonical_name for m in jd.mentions}
    assert {names[a.mention_ids[0]]:a.skill_duration.value for a in jd.requirement_atoms} == {
        'Mobile Application Development':3, 'React Native':2}
    validate_positive_scoring_scope(jd, ScoringConfig())


def test_equivalent_position_uses_recruitment_title(extract):
    jd = extract('Job title: Senior iOS Developer\nRequirements\nCó tối thiểu 5 năm kinh nghiệm ở vị trí tương đương')
    atom, = jd.requirement_atoms
    role, = [m for m in jd.mentions if m.id == atom.experience_constraint.role_mention_id]
    assert role.canonical_name == 'iOS Developer'
    assert atom.experience_constraint.duration.value == 5
    validate_positive_scoring_scope(jd, ScoringConfig())


def test_hands_on_sql_experience_has_duration(extract):
    jd = extract('5+ years of hands-on SQL experience.')
    atom, = jd.requirement_atoms
    assert atom.skill_duration.value == 5
    validate_positive_scoring_scope(jd, ScoringConfig())

def test_toeic_minimum_before_test_name(extract):
    jd = extract('Tiếng Anh tương đương 650+ TOEIC')
    atom, = jd.requirement_atoms
    assert atom.category == 'language'
    assert atom.numeric_constraint.value == 650
    assert atom.numeric_constraint.comparator == 'GTE'
    validate_positive_scoring_scope(jd, ScoringConfig())
