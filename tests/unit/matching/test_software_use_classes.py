"""Approved software-class policy: directed taxonomy or local tool/task proof."""
import asyncio,json
from datetime import date
from decimal import Decimal
from pathlib import Path
import pytest
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from app.services.matching import MatchingEngine
from app.services.scoring import ScoringEngine
from app.domain.scoring import ScoringConfig

@pytest.fixture(scope='module',params=['4.2.8','4.2.9','4.2.10'])
def runtime(request):return asyncio.run(taxonomy_from(Path(f'data/taxonomy_runtime/taxonomy_v{request.param}.json')))

def evaluate(runtime,jdtext,cvtext):
    jd=JDExtractor(runtime).extract(text_document(jdtext),document_id='class-jd',input_context='REQUIREMENTS')
    cv=CVExtractor(runtime).extract(text_document(cvtext),document_id='class-cv')
    matched=MatchingEngine(runtime).match(jd,cv,reference_date=date(2026,10,28))
    score=ScoringEngine().score(matched,ScoringConfig(),config_version='approved-software-class',jd_metadata=jd)
    return jd,cv,matched,score

@pytest.mark.parametrize('tool,requirement',[
    ('Power BI','data analysis software'),('Tableau','data analysis software'),
    ('QuickBooks','financial software'),('SAP FI','financial software'),
    ('MISA AMIS Kế toán','financial software'),('QuickBooks','accounting software'),
])
def test_reviewed_member_satisfies_generic_class_with_stated_weight(runtime,tool,requirement):
    jd,cv,m,s=evaluate(runtime,'Knowledge of '+requirement+'.','Skills\n'+tool)
    assert m.requirement_matches[0].status=='SATISFIED'
    assert s.requirement_scores[0].score==Decimal('0.85')
    assert not any(a.reviewed_by or a.reviewed_at for a in jd.requirement_atoms)

@pytest.mark.parametrize('claim',[
    'Used Excel to analyze sales data.',
    'Sử dụng Python để phân tích dữ liệu bán hàng.',
    'Used SQL for analyzing sales data.',
    'Used Python for data analysis.',
    'Used Excel and SQL to analyze sales data.',
    'Analyzed sales data using Excel.',
])
def test_multi_purpose_tool_requires_explicit_local_task(runtime,claim):
    _,cv,m,s=evaluate(runtime,'Use data analysis software.','Experience\nEngineer at Example\n01/2020 - 12/2021\n'+claim)
    assert m.requirement_matches[0].status=='SATISFIED'
    assert s.requirement_scores[0].score==1
    assert any('SOURCE_TOOL_PURPOSE' in w for a in m.audit.values() for w in a.warnings)

def test_later_tool_in_independent_action_does_not_inherit_purpose(runtime):
    text='Experience\nEngineer at Example\n01/2020 - 12/2021\nAnalyzed sales data using Excel and prepared documents using Python.'
    _,cv,m,s=evaluate(runtime,'Use data analysis software.',text)
    audit=next(iter(m.audit.values()))
    assert s.requirement_scores[0].score==1
    credited=set(audit.assertions)
    assert not any(x.id in credited and x.surface=='Python' for x in cv.mentions)

def test_generic_software_use_sentence_is_source_evidence_without_invented_product(runtime):
    _,cv,m,s=evaluate(runtime,'Use data analysis software.','Experience\nEngineer at Example\n01/2020 - 12/2021\nUsed software to analyze sales data.')
    assert m.requirement_matches[0].status=='SATISFIED' and s.requirement_scores[0].score==1
    assert not any(x.canonical_name in ('Power BI','Tableau') for x in cv.mentions)

def test_finance_knowledge_or_employer_is_not_software_use(runtime):
    _,_,m,s=evaluate(runtime,'Use financial software.','Skills\nFinancial Analysis\nExperience\nAnalyst at Bank\n01/2020 - 12/2022')
    assert m.requirement_matches[0].status=='MISSING' and s.requirement_scores[0].score==0

def test_and_is_not_weakened_to_or(runtime):
    jd,_,m,s=evaluate(runtime,'Use data analysis software and financial software.','Skills\nPower BI')
    assert jd.requirement_clauses[0].expression.type=='ALL_OF'
    assert m.requirement_matches[0].status=='MISSING'
    assert s.final_score==Decimal('42.5')

@pytest.mark.parametrize('cvtext',[
    'Skills\nExcel, Python, SQL',
    'Skills\nExploratory Data Analysis',
    'Experience\nEngineer at Example\n01/2020 - 12/2021\nUsed Excel.\nAnalyzed sales data.',
    'Experience\nEngineer at Example\n01/2020 - 12/2021\nUsed Excel to write documents.',
    'Skills\nSAP',
])
def test_group_relatedness_or_disconnected_task_cannot_prove_software_class(runtime,cvtext):
    _,_,m,s=evaluate(runtime,'Use data analysis software.',cvtext)
    assert m.requirement_matches[0].status=='MISSING'
    assert s.requirement_scores[0].score==0

@pytest.mark.parametrize('head',['các công cụ, phần mềm','các công cụ và phần mềm','phần mềm/công cụ'])
def test_shared_head_retains_or_evidence_and_one_parent_score(runtime,head):
    text='Có khả năng sử dụng '+head+' phân tích dữ liệu hoặc về tài chính.'
    jd,cv,m,s=evaluate(runtime,text,'Skills\nPower BI')
    classes=[m for m in jd.mentions if m.canonical_name in ('Data Analysis Software','Financial Software')]
    assert len(classes)==2 and len(jd.requirement_atoms)==2
    assert all(text[m.evidence.start:m.evidence.end]==m.surface for m in classes)
    assert any(m.surface=='về tài chính' and m.detection_metadata.get('tool_class_head_text') for m in classes)
    assert jd.requirement_clauses[0].expression.type=='ANY_OF'
    assert m.requirement_matches[0].status=='SATISFIED'
    assert s.final_score==Decimal('85')
    assert not any(i.mandatory and not i.message.startswith('RECRUITER_CONFIRMATION_REQUIRED:') for i in jd.review_items)

def test_both_or_branches_do_not_add_two_scores(runtime):
    text='Use data analysis software or financial software.'
    _,_,_,s=evaluate(runtime,text,'Skills\nPower BI, QuickBooks')
    assert s.final_score==Decimal('85')

@pytest.mark.parametrize('cvtext',[
    'Skills\nNever used Power BI',
    'Experience\nEngineer at Example\n01/2020 - 12/2021\nNever used Excel to analyze data.',
])
def test_negation_does_not_prove_class(runtime,cvtext):
    _,_,m,s=evaluate(runtime,'Use data analysis software.',cvtext)
    assert m.requirement_matches[0].status=='MISSING'
    assert s.requirement_scores[0].score==0

def test_generic_claim_is_not_exact_named_product(runtime):
    _,_,m,s=evaluate(runtime,'Power BI.','Skills\nData Analysis Software')
    assert m.requirement_matches[0].status!='SATISFIED'
    assert s.requirement_scores[0].score<1

def test_known_named_tool_and_weight_stay_unchanged(runtime):
    _,_,m,s=evaluate(runtime,'Excel.','Skills\nExcel')
    assert m.requirement_matches[0].status=='SATISFIED' and s.requirement_scores[0].score==Decimal('0.85')

def test_taxonomy_additions_are_directed_and_do_not_reclassify_multi_purpose_tools(runtime):
    old=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.7.json').read_text(encoding='utf8'))
    new=json.loads(Path('data/taxonomy_runtime/taxonomy_v4.2.8.json').read_text(encoding='utf8'))
    before={c['concept_id']:c for c in old['concepts']};after={c['concept_id']:c for c in new['concepts']}
    assert before.keys()<=after.keys()
    fresh=[c for k,c in after.items() if k not in before];assert len(fresh)==3
    assert all(c['group'] and c['relations'] for c in fresh)
    for name in ['Microsoft Excel','Python','SQL','SAP']:
        c=runtime.lookup(name,'TECHNICAL_SKILL');assert c==before[c['concept_id']]
    assert runtime.lookup('MISA','TECHNICAL_SKILL') is None

def test_expanded_reviewed_catalog_is_not_limited_to_first_examples():
    runtime=asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.9.json')))
    from app.services.matching.concepts import ConceptMatcher
    matcher=ConceptMatcher(runtime)
    for name in ['Power BI Desktop','Tableau Desktop','Tableau Server','Apache Superset','Metabase','Google Data Studio','Qlik Sense','Amazon QuickSight','Xero','Tally','Prophix','Tagetik']:
        root='Data Analysis Software' if runtime.lookup(name,'TECHNICAL_SKILL')['group']=='DATA_ANALYTICS' else 'Financial Software'
        relation=matcher.graph.resolve(runtime.lookup(name,'TECHNICAL_SKILL')['concept_id'],runtime.lookup(root,'TECHNICAL_SKILL')['concept_id'])
        assert relation and relation['type']=='SPECIALIZATION_OF' and relation['direction']=='NARROWER'

def test_learning_is_not_full_satisfaction(runtime):
    _,_,m,s=evaluate(runtime,'Use data analysis software.','Skills\nCurrently learning Power BI')
    assert m.requirement_matches[0].status!='SATISFIED'
    assert s.requirement_scores[0].score<Decimal('0.85')

@pytest.mark.parametrize('cvtext,template',[
    ('Skills\nPower BI','SOFTWARE_CLASS_MEMBERSHIP'),
    ('Experience\nEngineer at Example\n01/2020 - 12/2021\nUsed software to analyze sales data.','SOFTWARE_PURPOSE_SOURCE'),
])
def test_explanation_is_grounded_for_class_and_narrative_purpose(runtime,cvtext,template):
    from app.services.explanation.explanation_service import ExplanationService
    jd,cv,m,s=evaluate(runtime,'Use data analysis software.',cvtext)
    e=ExplanationService().explain(m,s,jd=jd,cv=cv)
    row=e.requirement_explanations[0]
    assert row.template_key==template and row.evidence_ids
    assert 'Không tìm thấy minh chứng trực tiếp' not in row.text

@pytest.mark.parametrize('claim', ['Used Power BI.','Used Excel to analyze sales data.','Used software to analyze sales data.'])
def test_class_duration_uses_only_matching_use_employment(runtime,claim):
    _,_,m,s=evaluate(runtime,'2 years using data analysis software.','Experience\nEngineer at Example\n01/2020 - 12/2021\n'+claim)
    assert m.requirement_matches[0].status=='SATISFIED' and s.requirement_scores[0].score==1
    assert s.requirement_scores[0].inputs['skill_duration_months']=='24'

def test_class_duration_union_does_not_double_count_tools_or_overlapping_jobs(runtime):
    text='Experience\nEngineer at A\n01/2020 - 12/2021\nUsed Power BI and Tableau.\nEngineer at B\n01/2021 - 12/2022\nUsed Tableau.'
    _,_,m,s=evaluate(runtime,'3 years using data analysis software.',text)
    assert s.requirement_scores[0].score==1 and s.requirement_scores[0].inputs['skill_duration_months']=='36'

def test_class_missing_dates_uses_disclosed_floor_not_unrelated_career(runtime):
    _,_,m,s=evaluate(runtime,'2 years using data analysis software.','Experience\nAccountant at A\n01/2010 - 12/2025\nAccounting\nSkills\nPower BI')
    assert m.requirement_matches[0].status=='PARTIAL'
    assert s.requirement_scores[0].score==Decimal('0.10625')
    assert s.requirement_scores[0].inputs['assumed_duration_months']=='3'

def test_class_upper_bound_keeps_hard_cap(runtime):
    _,_,m,s=evaluate(runtime,'Less than 1 year using data analysis software.','Experience\nEngineer at A\n01/2020 - 12/2021\nUsed Power BI.')
    assert s.requirement_scores[0].score==0
    _,_,m,s=evaluate(runtime,'Less than 1 year using data analysis software.','Skills\nPower BI')
    assert m.requirement_matches[0].status=='UNKNOWN' and s.requirement_scores[0].score is None

@pytest.mark.parametrize('text',['Develop financial software.','Thiết kế phần mềm tài chính.','Thiết kế phần mềm phân tích dữ liệu hoặc về tài chính.'])
def test_developing_software_is_not_interpreted_as_software_use(runtime,text):
    jd,_,m,s=evaluate(runtime,text,'Skills\nQuickBooks')
    assert any(i.message.startswith('SOFTWARE_CLASS_OBJECT_SCOPE_REQUIRES_REVIEW:') for i in jd.review_items)
    assert s.final_score is None

@pytest.mark.parametrize('text',['Developed financial software.','Financial software development','Developed data analysis software and financial software.'])
def test_cv_generic_development_object_does_not_prove_using_a_financial_tool(runtime,text):
    _,_,m,s=evaluate(runtime,'Use financial software.','Experience\nEngineer at A\n01/2020 - 12/2021\n'+text)
    assert m.requirement_matches[0].status=='MISSING' and s.requirement_scores[0].score==0

@pytest.mark.parametrize('tool',['Pandas','Statsmodels','SPSS','STATA','Minitab','JMP','KNIME','SAS Viya','IBM Cognos Analytics','Oracle Analytics Cloud'])
def test_final_reviewed_software_and_dedicated_libraries(tool):
    runtime=asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.10.json')))
    _,_,m,s=evaluate(runtime,'Use data analysis software.','Skills\n'+tool)
    assert m.requirement_matches[0].status=='SATISFIED' and s.requirement_scores[0].score==Decimal('0.85')

def test_budgeting_purpose_is_financial_but_not_automatically_accounting(runtime):
    cv='Experience\nAnalyst at A\n01/2020 - 12/2021\nUsed Excel for budgeting.'
    _,_,m,s=evaluate(runtime,'Use financial software.',cv)
    assert m.requirement_matches[0].status=='SATISFIED' and s.requirement_scores[0].score==1
    _,_,m,s=evaluate(runtime,'Use accounting software.',cv)
    assert m.requirement_matches[0].status=='MISSING' and s.requirement_scores[0].score==0
