from app.services.jd_extractor.open_world import slots

def test_mindset_and_system_logic_are_owned_phrases(extract):
    result=extract('Yêu cầu\nCó tư duy Business Analyst, logic hệ thống và Automation.')
    assert [m.surface for m in result.mentions]==['tư duy Business Analyst','logic hệ thống','Automation']
    assert all(m.concept_id is None for m in result.mentions[:2])
    assert all(m.entity_type=='CAPABILITY' for m in result.mentions[:2])
    assert result.requirement_clauses[0].expression.type=='ALL_OF'

def test_unknown_sibling_is_not_discarded(extract):
    result=extract('Yêu cầu\nThành thạo Python, SomeNewFramework và Docker.')
    assert [m.surface for m in result.mentions]==['Python','SomeNewFramework','Docker']
    assert result.mentions[1].normalization_method=='UNRESOLVED'
    assert result.requirement_clauses[0].expression.type=='ALL_OF'

def test_unknown_alternative_preserves_or(extract):
    result=extract('Yêu cầu\nPostgreSQL hoặc NewDatabase')
    assert [m.surface for m in result.mentions]==['PostgreSQL','NewDatabase']
    assert result.requirement_clauses[0].expression.type=='ANY_OF'

def test_project_predicate_preserves_three_choices(extract):
    source='Ưu tiên\nỨng viên đã từng tự xây dựng tool AI, workflow hoặc automation có thể demo.'
    result=extract(source)
    assert [m.surface for m in result.mentions]==['AI','workflow','automation']
    assert [m.entity_type for m in result.mentions]==['TECHNICAL_SKILL','CAPABILITY','TECHNICAL_SKILL']
    assert all(a.category!='experience' for a in result.requirement_atoms)
    assert result.requirement_clauses[0].expression.type in ('ANY_OF','OPEN_ANY_OF')
    assert 'xây dựng' in result.requirement_clauses[0].evidence[0].text

def test_capability_keeps_action_and_context(extract):
    result=extract('Yêu cầu\nCó khả năng viết và tối ưu Prompt theo yêu cầu nghiệp vụ.')
    assert [(m.surface,m.entity_type) for m in result.mentions]==[('viết và tối ưu Prompt theo yêu cầu nghiệp vụ','CAPABILITY')]
    assert result.mentions[0].concept_id is None

def test_all_of_can_partition_categories_without_losing_atoms(extract):
    result=extract('Yêu cầu\nPython và Communication')
    assert len(result.requirement_clauses)==2
    assert {a.category for a in result.requirement_atoms}=={'technical','soft_skill'}
    assert {c.expression.atom_id for c in result.requirement_clauses}=={a.id for a in result.requirement_atoms}

def test_cross_category_or_is_preserved_without_category_only_review(extract):
    result=extract('Yêu cầu\nPython hoặc Communication')
    assert len(result.requirement_clauses)==1
    assert result.requirement_clauses[0].expression.type=='ANY_OF'
    assert not any(r.mandatory and 'CROSS_CATEGORY_CHOICE' in r.message for r in result.review_items)


def test_missing_known_soft_skill_remains_active_zero_not_excluded(extract,taxonomy):
    from datetime import date
    from app.domain.candidate import CVExtractionResult
    from app.domain.scoring import ScoringConfig
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from app.services.processing.engine_pipeline import resolve_runtime_scores
    jd=extract('Yêu cầu\nPython và Communication')
    cv=CVExtractionResult(document_id='cv',taxonomy_version=taxonomy.version,extractor_version='test')
    matching=MatchingEngine(taxonomy).match(jd,cv,reference_date=date(2026,10,3))
    scores=resolve_runtime_scores(ScoringEngine().score(matching,ScoringConfig(),config_version='test',jd_metadata=jd))
    active={c.category:c for c in scores.category_scores if c.active}
    assert set(active)=={'technical','soft_skill'}
    assert active['soft_skill'].score==0 and active['soft_skill'].effective_weight>0
    assert active['technical'].effective_weight<1

def test_unresolved_capability_is_not_zero(extract,taxonomy):
    from datetime import date
    from app.domain.candidate import CVExtractionResult
    from app.domain.scoring import ScoringConfig
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    jd=extract('Yêu cầu\nCó khả năng biến dữ liệu thành công cụ hỗ trợ quyết định.')
    cv=CVExtractionResult(document_id='cv',taxonomy_version=taxonomy.version,extractor_version='test')
    matching=MatchingEngine(taxonomy).match(jd,cv,reference_date=date(2026,10,3))
    scores=ScoringEngine().score(matching,ScoringConfig(),config_version='test',jd_metadata=jd)
    assert scores.requirement_scores[0].score is None
