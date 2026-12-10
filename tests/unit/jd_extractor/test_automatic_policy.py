from app.domain.requirement import RequirementExpression
from app.services.jd_extractor.automatic_policy import automatic_interpretation


def audit(value):
    return value.review_items[-1].details


def test_automatic_preserves_active_unknown_source_and_excludes_benefits(extract):
    source = 'Requirements\nPython\nQuantumUnseenFramework\nBenefits\nDocker training'
    original = extract(source)
    result = automatic_interpretation(original)
    assert result.requirement_clauses
    assert all(c.requiredness in ('REQUIRED', 'PREFERRED') for c in result.requirement_clauses)
    assert any('QuantumUnseenFramework' in e.text for c in result.requirement_clauses for e in c.evidence)
    assert result.mentions == original.mentions
    assert all(source[m.evidence.start:m.evidence.end] == m.surface for m in result.mentions)
    assert any(d['action'] == 'EXCLUDE_NON_REQUIREMENT' for d in audit(result)['decisions'])
    assert all(a.reviewed_by is None for a in result.requirement_atoms)


def test_unknown_relation_is_preserved_without_assuming_or(extract):
    original = extract('Requirements\nPython and Docker')
    clause = original.requirement_clauses[0]
    leaves = clause.expression.children
    assert len(leaves) == 2
    clause.expression = RequirementExpression(type='AMBIGUOUS', children=leaves, source_text='Python and Docker')
    result = automatic_interpretation(original)
    assert result.requirement_clauses[0].expression.type == 'AMBIGUOUS'
    assert any(d['action'] == 'RETAIN_UNRESOLVED_LOGIC' for d in audit(result)['decisions'])
    assert original.requirement_clauses[0].expression.type == 'AMBIGUOUS'


def test_no_criteria_does_not_invent_requirements(extract):
    result = automatic_interpretation(extract('About us\nWe use Python\nBenefits\nDocker training'))
    assert result.requirement_clauses == []
    assert result.requirement_tree is None


def test_extended_required_heading_does_not_leave_everything_in_summary(extract):
    value = extract('## Job Summary\nOur company uses Docker.\n## Required Skills and Expertise\nPython\n## Responsibilities\nOperate Docker systems')
    active = [c for c in value.requirement_clauses if c.requiredness == 'REQUIRED']
    assert active and all('Docker' not in e.text for c in active for e in c.evidence)


def test_flattened_headings_bullets_stop_before_benefits_and_keep_offsets(extract):
    text = 'Our company builds systems. What You Bring: • Python • Docker. Perks & Benefits: • AWS training'
    result = extract(text)
    active = [c for c in result.requirement_clauses if c.requiredness == 'REQUIRED']
    assert active
    assert all('training' not in e.text for c in active for e in c.evidence)
    assert all(text[m.evidence.start:m.evidence.end] == m.surface for m in result.mentions)


def test_offer_heading_never_becomes_requirement(extract):
    result = extract('What We Offer\nPython training')
    assert not any(c.requiredness == 'REQUIRED' for c in result.requirement_clauses)


def test_inline_heading_without_previous_full_stop_and_square_bullets(extract):
    text = 'Company narrative. Your Mission: • Operate services Who We’re Looking For: ▪ Python ▪ Docker What We Offer: ▪ AWS training'
    result = extract(text)
    active = [c for c in result.requirement_clauses if c.requiredness == 'REQUIRED']
    snippets = [e.text for c in active for e in c.evidence]
    assert len(active) >= 2
    assert any('Python' in text for text in snippets)
    assert any('Docker' in text for text in snippets)
    assert all('AWS' not in text and 'Operate' not in text for text in snippets)


def test_unresolved_cardinality_remains_explicit_instead_of_being_dropped(extract):
    value = extract('Requirements\nPython and Docker')
    clause = value.requirement_clauses[0]
    clause.expression = RequirementExpression(type='AMBIGUOUS', children=clause.expression.children,
        source_text='At least 3 tools (Python, Docker)')
    result = automatic_interpretation(value)
    assert result.requirement_clauses[0].expression.type=='AMBIGUOUS'
    assert audit(result)['decisions'][0]['action'] == 'RETAIN_UNRESOLVED_LOGIC'


def test_automatic_end_to_end_scores_without_human_stamps(taxonomy):
    from datetime import date
    from app.domain.document import ParsedDocument
    from app.domain.scoring import ScoringConfig
    from app.services.jd_extractor import JDExtractor
    from app.services.cv_extractor import CVExtractor
    from app.services.matching import MatchingEngine
    from app.services.scoring import ScoringEngine
    from app.services.processing.engine_pipeline import resolve_runtime_scores
    jd = JDExtractor(taxonomy).extract(ParsedDocument(canonical_text='Requirements\nPython\nBenefits\nDocker training',
        parsing_method='TEXT'), document_id='jd-auto', automatic=True)
    cv = CVExtractor(taxonomy).extract(ParsedDocument(canonical_text='Skills\nPython', parsing_method='TEXT'), document_id='cv-auto')
    config = ScoringConfig()
    matched = MatchingEngine(taxonomy).match(jd, cv, reference_date=date(2026, 10, 16), scoring_config=config)
    result = resolve_runtime_scores(ScoringEngine().score(matched, config, config_version='test', jd_metadata=jd))
    assert result.final_score is not None
    assert len(result.requirement_scores) == 1
    assert all(a.reviewed_by is None for a in jd.requirement_atoms)
