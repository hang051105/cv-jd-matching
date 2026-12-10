"""B09/B10: preserved skill durations and nested groups through scoring."""
import asyncio
from datetime import date
from decimal import Decimal
from pathlib import Path
import pytest
from app.domain.document import ParsedDocument
from app.domain.scoring import ScoringConfig
from app.services.taxonomy_service import TaxonomyService
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine

# Complete handoff JD (section 8 of the former docs/audit/ACCEPTANCE_CASES.md), kept verbatim.
FULL_JD = Path(__file__).resolve().parents[2] / 'fixtures' / 'jd_full_java_fullstack.txt'

@pytest.fixture
def service():
    names = ['Python','Java','Docker','Go','Microservices Architecture','AWS','Azure','GCP',
        'JavaScript','HTML5','CSS','React','Vue','Angular']
    rows = [dict(concept_id=name, entity_type='TECHNICAL_SKILL', canonical=name, aliases=[], group=None) for name in names]
    class Repository:
        async def get_version(self, version):
            return dict(version=version, status='PUBLISHED', runtime_hash='synthetic')
        async def verify(self, metadata):
            return rows
    taxonomy = TaxonomyService(Repository())
    asyncio.run(taxonomy.refresh('handoff-groups'))
    def extract(text):
        return JDExtractor(taxonomy).extract(ParsedDocument(canonical_text='Requirements\n'+text, parsing_method='TEXT'), document_id='jd')
    return taxonomy, extract

@pytest.mark.parametrize('text,value,comparator', [
    ('3 năm Python',3,'GTE'), ('3 năm kinh nghiệm Python',3,'GTE'),
    ('ít nhất 2 năm với Python',2,'GTE'), ('Python (3+ năm)',3,'GTE'),
    ('3+ years of Python',3,'GTE'), ('over 2 years of Python',2,'GT'),
])
def test_d02_d03_bound_duration(service, text, value, comparator):
    _, extract = service
    result = extract(text)
    atom = next(a for a in result.requirement_atoms if a.skill_duration)
    assert atom.skill_duration.value == value and atom.skill_duration.comparator == comparator
    assert not any(a.experience_constraint for a in result.requirement_atoms)
    assert any(m.surface == 'Python' and m.id in atom.mention_ids for m in result.mentions)
    assert any(r.message.startswith('SKILL_DURATION_BOUND:') and not r.mandatory for r in result.review_items)

@pytest.mark.parametrize('text', ['Có kinh nghiệm làm việc với Python, Java','Biết Python, Java'])
def test_d01_no_invented_duration(service, text):
    result = service[1](text)
    assert not any(a.skill_duration or a.experience_constraint for a in result.requirement_atoms)


def test_d04_duration_not_deduplicated_into_plain_skill(service):
    result = service[1]('Có kinh nghiệm Python, Java; ít nhất 2 năm với Python')
    python = [a for a in result.requirement_atoms if any(m.surface == 'Python' and m.id in a.mention_ids for m in result.mentions)]
    assert len(python) == 2 and sum(a.skill_duration is not None for a in python) == 1

@pytest.mark.parametrize('text', ['Tối thiểu 3 năm kinh nghiệm Python hoặc Java','Python hoặc Java, tối thiểu 2 năm','3 năm Python và Docker'])
def test_d05_d06_multiskill_duration_has_source_graph_proof(service, text):
    result = service[1](text)
    assert sum(a.skill_duration is not None for a in result.requirement_atoms) == 2
    assert not any(a.experience_constraint for a in result.requirement_atoms)
    reviews=[r for r in result.review_items if r.message.startswith('SKILL_DURATION_BOUND:')]
    assert reviews and all(not r.mandatory for r in reviews)
    assert reviews[0].details['binding_proof']['policy']=='HOMOGENEOUS_SKILL_DURATION_GRAPH_V1'

G1='Microservices Architecture and cloud platforms (AWS, Azure, or GCP)'
G2='JavaScript, HTML5, CSS, and at least one modern framework (React, Vue, or Angular)'

@pytest.mark.parametrize('jdtext,skills,expected', [
    (G1,['Microservices Architecture','AWS'],Decimal('0.85')),
    (G1,['Microservices Architecture'],Decimal('0.425')),
    (G1,['AWS'],Decimal('0.425')),
    (G2,['JavaScript','HTML5','CSS','React'],Decimal('0.85')),
    (G2,['React'],Decimal('0.2125')),
    (G2,['JavaScript','HTML5','CSS'],Decimal('0.6375')),
])
def test_g01_g02_g08_matching_scoring_truth_table(service, jdtext, skills, expected):
    taxonomy, extract = service
    jd = extract(jdtext)
    cv = CVExtractor(taxonomy).extract(ParsedDocument(canonical_text='Skills\n'+', '.join(skills), parsing_method='TEXT'), document_id='cv')
    draft = MatchingEngine(taxonomy).match(jd,cv, reference_date=date(2026,10,22))
    scored = ScoringEngine().score(draft,ScoringConfig(),config_version='test',jd_metadata=jd)
    assert scored.final_score == expected * 100
    assert not any(r.message.startswith('AMBIGUOUS_INTERPRETATION:') for r in jd.review_items)

@pytest.mark.parametrize('text,kind', [('Python and Docker','ALL_OF'),('Python or Java','ANY_OF'),
    ('cloud platforms (AWS, Azure and GCP)','ALL_OF'),('at least two of Python, Java, Go','AT_LEAST_N')])
def test_g03_g05_g07_negative_controls(service,text,kind):
    result = service[1](text)
    assert result.requirement_tree.type == kind


def test_g06_nested_outer_and(service):
    result = service[1]('Python and (Java or Docker)')
    assert result.requirement_tree.type == 'ALL_OF'
    assert [c.type for c in result.requirement_tree.children] == ['ATOM','ANY_OF']


@pytest.fixture(scope='module')
def published_taxonomy():
    import json
    from pathlib import Path
    release = json.loads(Path('data/taxonomy_runtime/taxonomy_v3.9.0.json').read_text(encoding='utf-8'))
    class Repository:
        async def get_version(self, version):
            return dict(version=version, status='PUBLISHED', runtime_hash=release['runtime_hash'])
        async def verify(self, metadata):
            return release['concepts']
    taxonomy = TaxonomyService(Repository())
    asyncio.run(taxonomy.refresh(release['version']))
    return taxonomy


def test_g04_abbreviations_are_not_alternatives(published_taxonomy):
    for text in ['Continuous Integration (CI)', 'Amazon Web Services (AWS)']:
        result = JDExtractor(published_taxonomy).extract(ParsedDocument(canonical_text='Requirements\n'+text, parsing_method='TEXT'),document_id='jd')
        assert not any(c.expression.type in ('ANY_OF','OPEN_ANY_OF') for c in result.requirement_clauses)
        assert len(result.requirement_atoms) == 1


def test_full_raw_noheading_and_explicit_requirements(published_taxonomy):
    # Exercise the complete handoff fixture, never a shortened paraphrase.
    full = FULL_JD.read_text(encoding='utf-8')
    service = JDExtractor(published_taxonomy)
    auto = service.extract(ParsedDocument(canonical_text=full, parsing_method='TEXT'), document_id='auto')
    assert auto.requirement_tree is None
    result = service.extract(ParsedDocument(canonical_text='Requirements\n'+full, parsing_method='TEXT'), document_id='explicit')
    bound = [(m.surface,a.skill_duration.value) for a in result.requirement_atoms if a.skill_duration for m in result.mentions if m.id in a.mention_ids]
    assert ('Java',5) in bound
    assert not any(a.experience_constraint and not a.experience_constraint.role_mention_id and not a.experience_constraint.industry_mention_id for a in result.requirement_atoms)
    assert not {'banking) digital channel development','integration','development','technical meetings','documentation'} & {m.surface for m in result.mentions}
    assert {'CI/CD','DevOps','English'} <= ({m.canonical_name for m in result.mentions} | {m.surface for m in result.mentions})
    scores = [a.numeric_constraint for a in result.requirement_atoms if a.numeric_constraint]
    assert any(n.value == 700 and n.comparator == 'GTE' for n in scores)
    # Unsupported domain/narrative scope remains an honest mandatory review.
    assert any(r.mandatory and r.message.startswith('AMBIGUOUS_INTERPRETATION:') for r in result.review_items)


def test_m02_m04_purpose_noise_controls(service):
    _, extract = service
    # A standalone useful unknown skill survives; only grammatical design tails
    # and language-purpose lists are suppressed by contextual guards.
    assert any(m.surface.casefold() == 'documentation' for m in extract('Experience with Documentation').mentions)


@pytest.mark.parametrize('text', ['Lương: 10–15 triệu','Độ tuổi: 20–25','Giờ làm: 8h–17h'])
def test_m01_metadata_keeps_source_without_scoring(service, text):
    taxonomy, _ = service
    result = JDExtractor(taxonomy).extract(ParsedDocument(canonical_text=text, parsing_method='TEXT'),document_id='jd',input_context='REQUIREMENTS')
    assert result.requirement_tree is None
    assert not result.requirement_atoms
    metadata = next(r for r in result.review_items if r.message.startswith('NON_SCORING_METADATA:'))
    assert metadata.resolved and metadata.details['evidence']['text'] == text
    assert metadata.details['evidence']['start'] == 0


def test_m06_requirements_context_preserves_original_offsets_and_headings(service):
    taxonomy, _ = service
    document = ParsedDocument(canonical_text='Python\nBenefits\nDocker allowance',parsing_method='TEXT')
    service = JDExtractor(taxonomy)
    auto = service.extract(document,document_id='jd')
    assert auto.requirement_tree is None
    explicit = service.extract(document,document_id='jd',input_context='REQUIREMENTS')
    python = next(m for m in explicit.mentions if m.surface == 'Python')
    assert python.evidence.start == 0 and python.evidence.end == 6
    active = [c for c in explicit.requirement_clauses if c.requiredness in ('REQUIRED','PREFERRED')]
    assert len(active) == 1 and active[0].evidence[0].text == 'Python'
    assert document.canonical_text == 'Python\nBenefits\nDocker allowance'
    with pytest.raises(ValueError, match='input_context'):
        service.extract(document,document_id='jd',input_context='OTHER')


def test_d07_programming_years_keep_their_scope_instead_of_any_career(service):
    result = service[1]('3 năm kinh nghiệm lập trình')
    assert any(a.skill_duration and a.skill_duration.value == 3 for a in result.requirement_atoms)
    assert any(m.surface=='lập trình' for m in result.mentions)
    assert not any(a.experience_constraint and not a.experience_constraint.role_mention_id for a in result.requirement_atoms)


def test_d07_management_scope_is_retained_and_cannot_be_resolved_into_general_years(service):
    from app.services.jobs.review_validation import validate_positive_scoring_scope
    from app.core.exceptions import WorkflowError
    result=service[1]('3 năm kinh nghiệm quản lý')
    for item in result.review_items:item.resolved=True
    assert any(a.unsupported_scope=='MANAGEMENT_DURATION_REQUIRES_SCOPE_REVIEW' for a in result.requirement_atoms)
    assert any(a.experience_constraint.duration.value==3 for a in result.requirement_atoms if a.experience_constraint)
    with pytest.raises(WorkflowError) as error:validate_positive_scoring_scope(result,ScoringConfig())
    assert error.value.code=='UNSUPPORTED_SCORING_SCOPE'

@pytest.mark.parametrize('text', ['AI, AI','AI-first approach and AI'])
def test_h04_unresolved_acronym_same_clause_dedup_keeps_review(published_taxonomy, text):
    result = JDExtractor(published_taxonomy).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='jd',input_context='REQUIREMENTS')
    mentions = [m for m in result.mentions if m.surface == 'AI']
    assert len(mentions) == 2 and all(m.concept_id is None for m in mentions)
    assert len(result.requirement_atoms) == 1
    assert all(any(r.source_id == m.id and r.message.startswith('UNRESOLVED_CONCEPT:') for r in result.review_items) for m in mentions)


def test_h04_unknown_distinct_scopes_and_durations_not_blindly_merged(published_taxonomy):
    service = JDExtractor(published_taxonomy)
    result = service.extract(ParsedDocument(canonical_text='AI\nAI\n2 years Python\n3 years Python',parsing_method='TEXT'),document_id='jd',input_context='REQUIREMENTS')
    assert len([a for a in result.requirement_atoms if any(m.surface == 'AI' and m.id in a.mention_ids for m in result.mentions)]) == 2
    assert sorted(a.skill_duration.value for a in result.requirement_atoms if a.skill_duration) == [2,3]


def test_m05_language_presence_level_and_threshold_remain_distinct(published_taxonomy):
    text = 'English\nBusiness-level English communication skills (mandatory)\nProficiency in English (Toeic 700+, business communication)'
    result = JDExtractor(published_taxonomy).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='jd',input_context='REQUIREMENTS')
    language = [a for a in result.requirement_atoms if a.category == 'language']
    assert len(language) == 3
    assert sum(a.numeric_constraint is not None for a in language) == 1
    assert not any(m.entity_type == 'SOFT_SKILL' for m in result.mentions)
    descriptors = [e['text'] for r in result.review_items if r.message.startswith('SOURCE_QUALIFIERS:') for e in r.details['qualifiers']]
    assert {'Business-level','mandatory','Proficiency'} <= set(descriptors)
    assert not any('CEFR' in r.message for r in result.review_items)


@pytest.mark.parametrize('line_index,skills,expected', [
    (3,['JavaScript','HTML5','CSS','React'],Decimal('85')),
    # Published taxonomy permits existing related-group partial credit for JS;
    # it still retains all four required components in the denominator.
    # User approval 20/11/2026 (direct related 0.50, same group 0.25):
    # 85 x (React 1 + JavaScript 0.5 + HTML5 0.25 + CSS 0.25) / 4 = 42.5.
    (3,['React'],Decimal('42.5')),
    (11,['Microservices Architecture','AWS'],Decimal('85')),
    (11,['Microservices Architecture'],Decimal('42.5')),
])
def test_full_g01_g02_subgroups_reach_matching_scoring(published_taxonomy,line_index,skills,expected):
    from app.domain.requirement import JDExtractionResult
    raw = FULL_JD.read_text(encoding='utf-8')
    jd = JDExtractor(published_taxonomy).extract(ParsedDocument(canonical_text=raw,parsing_method='TEXT'),document_id='full',input_context='REQUIREMENTS')
    line = raw.splitlines()[line_index]
    clause = next(c for c in jd.requirement_clauses if any(line in e.text for e in c.evidence))
    def ids(n):
        return {n.atom_id} if n.type == 'ATOM' else set().union(*(ids(c) for c in n.children))
    selected = ids(clause.expression)
    subset = JDExtractionResult(document_id=jd.document_id,taxonomy_version=jd.taxonomy_version,extractor_version=jd.extractor_version,
        mentions=jd.mentions,requirement_atoms=[a for a in jd.requirement_atoms if a.id in selected],requirement_clauses=[clause],requirement_tree=clause.expression)
    cv = CVExtractor(published_taxonomy).extract(ParsedDocument(canonical_text='Skills\n'+', '.join(skills),parsing_method='TEXT'),document_id='cv')
    draft = MatchingEngine(published_taxonomy).match(subset,cv,reference_date=date(2026,10,22))
    result = ScoringEngine().score(draft,ScoringConfig(),config_version='test',jd_metadata=subset)
    assert result.final_score == expected
