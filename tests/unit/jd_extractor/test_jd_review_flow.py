"""Source-backed review regressions; confirmations cannot hide missing siblings."""
import asyncio
from types import SimpleNamespace
from pathlib import Path
import pytest
from app.services.jd_extractor import JDExtractor
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jobs.custom_review import stamp_custom, confirmed
from app.domain.common import ReviewItem


@pytest.fixture(scope='module')
def engine():
    return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.12.json'))))


def extract(engine, text):
    return engine.extract(text_document(text), document_id='review-flow', input_context='REQUIREMENTS')


@pytest.mark.parametrize('text,names', [
    ('Hiểu biết về bảo mật ứng dụng và tối ưu hiệu năng.', {'Application Security', 'Performance Optimization'}),
    ('Có kiến thức về bảo mật dữ liệu và kiểm thử phần mềm.', {'Data Security', 'Software Testing'}),
    ('Knowledge of application security and performance optimization.', {'Application Security', 'Performance Optimization'}),
    ('Biết kiểm soát chất lượng đầu ra của AI: review, kiểm thử, bảo mật dữ liệu.', {'Software Testing', 'Data Security'}),
])
def test_known_source_skills_become_atoms(engine, text, names):
    value = extract(engine, text)
    used = {mid for a in value.requirement_atoms for mid in a.mention_ids}
    assert names <= {m.canonical_name for m in value.mentions if m.id in used}


def test_output_review_is_an_action_not_an_unknown_technology(engine):
    value = extract(engine, 'Biết kiểm soát chất lượng đầu ra của AI: review, kiểm thử, bảo mật dữ liệu.')
    review = [m for m in value.mentions if m.surface == 'review']
    assert review and all(m.entity_type == 'CAPABILITY' and m.concept_id is None for m in review)
    assert all('CAPABILITY_OWNER' in m.detection_reasons for m in review)


@pytest.mark.parametrize('text', [
    'Thành thạo tối thiểu 1 ngôn ngữ Back-end (Java, Python, Go) và 1 Front-end framework (React, Vue, Angular).',
    'Proficient in at least 1 backend language (Java, Python) and 1 frontend framework (React, Angular).',
])
def test_counted_known_lists_do_not_create_unclassified_head_review(engine, text):
    value = extract(engine, text)
    assert not any(r.mandatory and not r.resolved and r.message.startswith('UNCLASSIFIED_SOURCE_PROPOSALS:') for r in value.review_items)
    root = next(c.expression for c in value.requirement_clauses if c.requiredness == 'REQUIRED')
    assert root.type == 'ALL_OF'
    assert len(root.children) == 2 and all(n.type == 'ANY_OF' for n in root.children)


def test_counted_head_does_not_hide_unknown_sibling(engine):
    value = extract(engine, 'Thành thạo 1 framework (React, NebulaForge) và khả năng thiết kế hệ thống riêng.')
    assert any(m.surface == 'NebulaForge' and not m.concept_id for m in value.mentions)


@pytest.mark.parametrize('text', [
    'Có kinh nghiệm ở vai trò Fullstack (hoặc Front-end + Back-end).',
    'Experience in the role Fullstack (or Frontend and Backend).',
])
def test_role_alternative_keeps_or_of_conjunction(engine, text):
    value = extract(engine, text)
    roles = {m.canonical_name for m in value.mentions if m.entity_type == 'ROLE'}
    assert {'Fullstack Developer', 'Frontend Developer', 'Backend Developer'} <= roles
    roots = [c.expression for c in value.requirement_clauses if c.requiredness == 'REQUIRED']
    assert len(roots) == 1
    assert roots[0].type == 'ANY_OF'
    assert any(n.type == 'ALL_OF' and len(n.children) == 2 for n in roots[0].children)
    assert all(a.unsupported_scope is None for a in value.requirement_atoms)


def test_unknown_role_alternative_not_flattened(engine):
    value = extract(engine, 'Kinh nghiệm ở vai trò Fullstack (hoặc Quantum Operations Engineer).')
    assert any(a.unsupported_scope for a in value.requirement_atoms)


def test_overall_years_are_not_imposed_on_nested_role_choice(engine):
    value = extract(engine, 'Từ 3 năm kinh nghiệm phát triển phần mềm, trong đó có kinh nghiệm thực tế ở vai trò Fullstack (hoặc Front-end + Back-end).')
    assert any(a.skill_duration and a.skill_duration.value == 3 for a in value.requirement_atoms)
    assert all(not a.experience_constraint or a.experience_constraint.duration is None for a in value.requirement_atoms)
    assert not any(r.mandatory and not r.resolved and r.message.startswith('SKILL_DURATION_BOUND:') for r in value.review_items)


def pending_custom(engine):
    value = extract(engine, 'Knowledge of NebulaForge.')
    atom = next(a for a in value.requirement_atoms if any(m.surface == 'NebulaForge' and m.id in a.mention_ids for m in value.mentions))
    mention = next(m for m in value.mentions if m.id in atom.mention_ids)
    owner = next(c for c in value.requirement_clauses if c.requiredness == 'REQUIRED')
    value.review_items.append(ReviewItem(id='parent-review', message='UNCLASSIFIED_SOURCE_PROPOSALS: Needs source coverage',
        source_id=owner.id, mandatory=True, details={'proposals':[
            {'start':mention.evidence.start,'end':mention.evidence.end,'surface':mention.surface}]}))
    return value, atom


def test_valid_confirmation_closes_its_covered_parent_review(engine):
    value, atom = pending_custom(engine)
    atom.resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(value, SimpleNamespace(id='reviewer'))
    assert confirmed(value, atom)
    assert next(r for r in value.review_items if r.id == 'parent-review').resolved
    assert not any(r.mandatory and not r.resolved and r.message.startswith('UNRESOLVED_CONCEPT:') for r in value.review_items)


def test_custom_confirmation_does_not_close_uncovered_parent(engine):
    value, atom = pending_custom(engine)
    item = next(r for r in value.review_items if r.id == 'parent-review')
    item.details['proposals'].append({'start':0,'end':9,'surface':'Knowledge'})
    atom.resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(value, SimpleNamespace(id='reviewer'))
    assert not item.resolved


def test_reconciled_review_reopens_if_confirmation_becomes_invalid(engine):
    value, atom = pending_custom(engine)
    atom.resolution_status = 'RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(value, SimpleNamespace(id='reviewer'))
    previous = value.model_copy(deep=True)
    from app.domain.requirement import MentionQualifier
    atom.qualifier = MentionQualifier.GENERIC_CAPABILITY
    stamp_custom(value, SimpleNamespace(id='reviewer'), previous)
    assert not confirmed(value, atom)
    assert not next(r for r in value.review_items if r.id == 'parent-review').resolved


def test_adding_independent_and_sibling_preserves_existing_confirmation(engine):
    from app.domain.requirement import RequirementExpression
    value=extract(engine,'Knowledge of NebulaForge and Python.')
    custom=next(a for a in value.requirement_atoms if any(m.surface=='NebulaForge' and m.id in a.mention_ids for m in value.mentions))
    owner=value.requirement_clauses[0]
    complete=owner.expression.model_copy(deep=True)
    owner.expression=RequirementExpression(type='ATOM',atom_id=custom.id)
    custom.resolution_status='RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(value,SimpleNamespace(id='reviewer'))
    previous=value.model_copy(deep=True)
    owner.expression=complete
    stamp_custom(value,SimpleNamespace(id='reviewer'),previous)
    assert confirmed(value,custom)


def test_legacy_confirmation_is_retained_on_unchanged_source(engine):
    from app.services.jobs.custom_review import fingerprint
    value,atom=pending_custom(engine)
    atom.resolution_status='RECRUITER_CONFIRMED_CUSTOM'
    stamp_custom(value,SimpleNamespace(id='reviewer'))
    atom.review_fingerprint=fingerprint(value,atom,legacy=True)
    assert confirmed(value,atom)


def test_source_refresh_preserves_unrelated_edits_and_existing_confirmation(engine):
    from app.domain.requirement import RequirementExpression,RequirementImportance
    from scripts.repair_source_review import merge_reviewed_clauses
    fresh=extract(engine,'Biết kiểm soát chất lượng đầu ra của AI: review, kiểm thử, bảo mật dữ liệu.\nExperience with Python.')
    previous=fresh.model_copy(deep=True)
    owner=previous.requirement_clauses[0]
    ids=set(__import__('app.services.jobs.custom_review',fromlist=['atom_ids']).atom_ids(owner.expression))
    missing=next(a for a in previous.requirement_atoms if a.id in ids and any(m.canonical_name=='Data Security' and m.id in a.mention_ids for m in previous.mentions))
    target=next(m for m in previous.mentions if m.id in missing.mention_ids)
    owner.expression.children=[n for n in owner.expression.children if n.atom_id!=missing.id]
    previous.requirement_atoms=[a for a in previous.requirement_atoms if a.id!=missing.id]
    previous.mentions=[m for m in previous.mentions if m.id!=target.id]
    previous.review_items.append(ReviewItem(id='source-parent',message='UNCLASSIFIED_SOURCE_PROPOSALS: Uncovered data security',
        source_id=owner.id,mandatory=True,details={'proposals':[{'start':target.evidence.start,'end':target.evidence.end,'surface':target.surface}]}))
    custom=next(a for a in previous.requirement_atoms if any(m.surface=='review' and m.id in a.mention_ids for m in previous.mentions))
    custom.resolution_status='RECRUITER_CONFIRMED_CUSTOM'
    previous.requirement_clauses[-1].importance=RequirementImportance.HIGH
    stamp_custom(previous,SimpleNamespace(id='reviewer'))
    unrelated=previous.requirement_clauses[-1].model_dump(mode='json')
    merged,traces=merge_reviewed_clauses(previous,fresh)
    assert traces
    assert merged.requirement_clauses[-1].model_dump(mode='json')==unrelated
    assert any(m.canonical_name=='Data Security' for m in merged.mentions)
    restored=next(a for a in merged.requirement_atoms if a.id==custom.id)
    assert confirmed(merged,restored) and restored.reviewed_by=='reviewer'


def test_source_refresh_expands_legacy_role_carrier_without_losing_its_identity(engine):
    from app.domain.requirement import RequirementExpression
    from scripts.repair_source_review import merge_reviewed_clauses
    fresh=extract(engine,'Từ 3 năm kinh nghiệm phát triển phần mềm, trong đó có kinh nghiệm thực tế ở vai trò Fullstack (hoặc Front-end + Back-end).')
    previous=fresh.model_copy(deep=True)
    owner=next(c for c in previous.requirement_clauses if any(m.surface=='Fullstack' and m.id in a.mention_ids for a in previous.requirement_atoms if a.id in __import__('app.services.jobs.custom_review',fromlist=['atom_ids']).atom_ids(c.expression) for m in previous.mentions))
    role=next(m for m in previous.mentions if m.surface=='Fullstack')
    atom=next(a for a in previous.requirement_atoms if role.id in a.mention_ids)
    role.surface='Fullstack (hoặc Front-end + Back-end)'
    role.evidence.text=role.surface
    role.evidence.end=role.evidence.start+len(role.surface)
    owner.expression=RequirementExpression(type='ATOM',atom_id=atom.id)
    previous.review_items.append(ReviewItem(id='legacy-role',message='SKILL_DURATION_BOUND: Legacy role scope',source_id=owner.id,mandatory=True))
    merged,traces=merge_reviewed_clauses(previous,fresh)
    assert traces
    assert any(m.concept_id==role.concept_id and m.surface=='Fullstack' for m in merged.mentions)
    assert any(n.type=='ANY_OF' for c in merged.requirement_clauses for n in [c.expression,*c.expression.children])


def test_testing_role_duration_is_not_recast_as_skill_duration(engine):
    value=extract(engine,'Kinh nghiệm tối thiểu 03 năm vị trí kiểm thử.')
    roles=[m for m in value.mentions if m.surface=='kiểm thử']
    assert roles and all(m.entity_type=='ROLE' for m in roles)
    assert any(a.experience_constraint and a.experience_constraint.duration.value==3 for a in value.requirement_atoms)
    assert not any(a.skill_duration for a in value.requirement_atoms)


def test_generic_testing_does_not_replace_automation_or_framework_objects(engine):
    value=extract(engine,'Có ít nhất 3 năm kinh nghiệm trong lĩnh vực kiểm thử phần mềm, đặc biệt tập trung vào tự động hóa kiểm thử.\nCó kinh nghiệm rộng rãi với các công cụ và khung tự động hóa kiểm thử.')
    testing=[m for m in value.mentions if m.canonical_name=='Software Testing']
    assert len(testing)==1 and testing[0].surface=='kiểm thử phần mềm'


@pytest.mark.parametrize('lead',['Có kinh nghiệm','Có khả năng'])
def test_translated_action_head_does_not_fragment_provable_capability(engine,lead):
    from app.services.source_criteria import atom_proof
    value=extract(engine,lead+' tối ưu hiệu năng web, bảo mật và theo dõi hành vi người dùng.')
    assert len(value.requirement_atoms)==1
    assert value.mentions[0].surface=='tối ưu hiệu năng web, bảo mật và theo dõi hành vi người dùng'
    assert atom_proof(value,value.requirement_atoms[0]) is not None


def test_legacy_mixed_and_scores_like_native_category_partition(engine):
    from datetime import date
    from app.domain.requirement import RequirementExpression
    from app.domain.scoring import ScoringConfig
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from app.services.processing.engine_pipeline import jd_snapshot,resolve_runtime_scores,canonical_importance
    native=extract(engine,'Từ 3 năm kinh nghiệm phát triển phần mềm, trong đó có kinh nghiệm thực tế ở vai trò Fullstack (hoặc Front-end + Back-end).')
    assert len(native.requirement_clauses)==2
    legacy=native.model_copy(deep=True)
    owner=legacy.requirement_clauses[0]
    owner.expression=RequirementExpression(type='ALL_OF',children=[c.expression for c in legacy.requirement_clauses])
    legacy.requirement_clauses=[owner]
    from app.services.processing.normalization import normalize_mentions
    contexts={m.id:[ev for c in legacy.requirement_clauses for ev in c.evidence] for m in legacy.mentions}
    legacy.mentions=normalize_mentions(legacy.mentions,engine.suggestions.taxonomy,contexts=contexts,source_taxonomy_version=legacy.taxonomy_version)
    assert all(m.concept_id for m in legacy.mentions if m.entity_type=='ROLE')
    for atom in legacy.requirement_atoms:atom.resolution_status='RESOLVED'
    version=SimpleNamespace(**legacy.model_dump(exclude={'document_id'}),source_document_id=legacy.document_id)
    # Keep domain instances, as production JobVersion does.
    for key in ['mentions','requirement_atoms','requirement_clauses','requirement_tree','review_items']:setattr(version,key,getattr(legacy,key))
    before=legacy.model_dump(mode='json')
    projected=jd_snapshot(version)
    assert len(projected.requirement_clauses)==2
    assert legacy.model_dump(mode='json')==before
    weights=canonical_importance(projected,{owner.id:'HIGH'})
    assert all(weights[c.id]=='HIGH' for c in projected.requirement_clauses)
    assert owner.id not in weights
    tax=engine.suggestions.taxonomy
    cv=CVExtractor(tax).extract(text_document('Skills\nPython'),document_id='ranking-cv')
    totals=[]
    for jd in [native,projected]:
        matched=MatchingEngine(tax).match(jd,cv,reference_date=date(2026,11,6))
        scored=ScoringEngine().score(matched,ScoringConfig(),config_version='1',jd_metadata=jd)
        totals.append(resolve_runtime_scores(scored).final_score)
        if jd is projected:
            weighted=ScoringEngine().score(matched,ScoringConfig(),config_version='1',jd_metadata=jd,importance_overrides=weights)
            assert resolve_runtime_scores(weighted).final_score is not None
    assert totals[0] is not None and totals[0]==totals[1]


def test_bare_role_family_without_explicit_source_alternative_is_not_inferred(engine):
    from app.services.processing.normalization import normalize_mentions
    from app.domain.entity import EntityMention
    m=EntityMention(id='role',entity_type='ROLE',surface='Front-end',normalization_method='UNRESOLVED',
        evidence=dict(document_id='d',text='Front-end',start=0,end=9))
    assert normalize_mentions([m],engine.suggestions.taxonomy)[0].concept_id is None


@pytest.mark.parametrize('label,expected',[
    ('® Kinh nghiệm làm việc','WORK_EXPERIENCE'),
    ('◆ Work Experience ★','WORK_EXPERIENCE'),
    ('✦ Học vấn','EDUCATION'),
    ('® Education at Example Company',None),
    ('2020 - 2023',None),
])
def test_cv_exact_heading_ignores_ocr_boundary_decoration(label,expected):
    from app.services.cv_extractor.structure import heading
    assert heading(label)==expected


def test_ocr_decorated_cv_heading_retains_dated_employment(engine):
    from app.services.cv_extractor import CVExtractor
    source='® Kinh nghiệm làm việc\nSoftware Developer at Acme\n01/2020 - 01/2023\nDeveloped services using Python.'
    value=CVExtractor(engine.suggestions.taxonomy).extract(text_document(source),document_id='ocr-cv')
    assert len(value.employments)==1
    assert value.employments[0].start_date and value.employments[0].end_date
    assert all(source[e.start:e.end]==e.text for f in value.employments for e in f.evidence)


@pytest.mark.parametrize('title',['Fullstack Developer','Frontend Developer','Backend Developer'])
def test_approved_dated_developer_roles_prove_software_development_duration(engine,title):
    from datetime import date
    from app.domain.scoring import ScoringConfig
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from app.services.matching.role_skill_duration import POLICY
    jd=extract(engine,'Ít nhất 3 năm kinh nghiệm phát triển phần mềm.')
    cv=CVExtractor(engine.suggestions.taxonomy).extract(text_document('Work Experience\n'+title+' at Acme\n01/2020 - 01/2023\nBuilt products.'),document_id='role-cv')
    matched=MatchingEngine(engine.suggestions.taxonomy).match(jd,cv,reference_date=date(2026,11,7))
    scored=ScoringEngine().score(matched,ScoringConfig(),config_version='1',jd_metadata=jd)
    assert scored.final_score==100
    node=scored.requirement_scores[0]
    assert node.inputs['duration_policy']==POLICY
    assert node.inputs['skill_duration_months']=='37'  # Existing inclusive-month convention.
    assert node.inputs['duration_employment_ids']
    from app.services.explanation import ExplanationService
    explanation=ExplanationService().explain(matched,scored,jd=jd,cv=cv)
    assert explanation.requirement_explanations[0].template_key=='VERIFIED_DEVELOPER_SOFTWARE_DURATION'
    for audit in matched.audit.values():
        if POLICY in audit.warnings:
            primary=next(m for m in cv.mentions if m.id==audit.primary_candidate_mention_id)
            assert audit.assertions[primary.id]==primary.assertion.value


@pytest.mark.parametrize('title',['Accountant','Site Reliability Engineer','Project Manager'])
def test_unapproved_roles_do_not_prove_software_development_duration(engine,title):
    from datetime import date
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.matching.role_skill_duration import POLICY
    jd=extract(engine,'Ít nhất 3 năm kinh nghiệm phát triển phần mềm.')
    cv=CVExtractor(engine.suggestions.taxonomy).extract(text_document('Work Experience\n'+title+' at Acme\n01/2020 - 01/2023\nManaged services.'),document_id='role-cv')
    matched=MatchingEngine(engine.suggestions.taxonomy).match(jd,cv,reference_date=date(2026,11,7))
    assert not any(POLICY in a.warnings for a in matched.audit.values())


def test_developer_role_duration_unions_overlaps_instead_of_adding_them(engine):
    from datetime import date
    from app.domain.scoring import ScoringConfig
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    jd=extract(engine,'Ít nhất 4 năm kinh nghiệm phát triển phần mềm.')
    cv=CVExtractor(engine.suggestions.taxonomy).extract(text_document('Work Experience\nFullstack Developer at Acme\n01/2020 - 01/2022\nBuilt products.\n\nBackend Developer at Beta\n01/2021 - 01/2023\nBuilt services.'),document_id='role-cv')
    matched=MatchingEngine(engine.suggestions.taxonomy).match(jd,cv,reference_date=date(2026,11,7))
    scored=ScoringEngine().score(matched,ScoringConfig(),config_version='1',jd_metadata=jd)
    assert float(scored.final_score)==pytest.approx(37/48*100)
    assert scored.requirement_scores[0].inputs['skill_duration_months']=='37'


@pytest.mark.parametrize('source',[
    'Skills\nFullstack Developer',
    'Work Experience\nFullstack Developer at Acme\nBuilt products.',
])
def test_developer_role_without_dated_employment_does_not_supply_duration(engine,source):
    from datetime import date
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.matching.role_skill_duration import POLICY
    jd=extract(engine,'Ít nhất 3 năm kinh nghiệm phát triển phần mềm.')
    cv=CVExtractor(engine.suggestions.taxonomy).extract(text_document(source),document_id='role-cv')
    matched=MatchingEngine(engine.suggestions.taxonomy).match(jd,cv,reference_date=date(2026,11,7))
    assert not any(POLICY in a.warnings for a in matched.audit.values())


def test_developer_role_is_not_evidence_of_python_or_an_internship(engine):
    from datetime import date
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.matching.role_skill_duration import POLICY
    cv=CVExtractor(engine.suggestions.taxonomy).extract(text_document('Work Experience\nFullstack Developer at Acme\n01/2020 - 01/2023\nBuilt products.'),document_id='role-cv')
    jd=extract(engine,'At least 3 years experience with Python.')
    matched=MatchingEngine(engine.suggestions.taxonomy).match(jd,cv,reference_date=date(2026,11,7))
    assert not any(POLICY in a.warnings for a in matched.audit.values())
    from app.domain.candidate import EmploymentType
    for fact in cv.employments:fact.employment_type=EmploymentType.INTERNSHIP
    jd=extract(engine,'Ít nhất 3 năm kinh nghiệm phát triển phần mềm.')
    matched=MatchingEngine(engine.suggestions.taxonomy).match(jd,cv,reference_date=date(2026,11,7))
    assert not any(POLICY in a.warnings for a in matched.audit.values())


def test_semantic_role_guess_is_not_verified_role_duration(engine):
    from datetime import date
    from app.domain.entity import NormalizationMethod
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.matching.role_skill_duration import POLICY
    cv=CVExtractor(engine.suggestions.taxonomy).extract(text_document('Work Experience\nFullstack Developer at Acme\n01/2020 - 01/2023\nBuilt products.'),document_id='role-cv')
    for m in cv.mentions:
        if m.entity_type=='ROLE':m.normalization_method=NormalizationMethod.SEMANTIC
    jd=extract(engine,'Ít nhất 3 năm kinh nghiệm phát triển phần mềm.')
    matched=MatchingEngine(engine.suggestions.taxonomy).match(jd,cv,reference_date=date(2026,11,7))
    assert not any(POLICY in a.warnings for a in matched.audit.values())
