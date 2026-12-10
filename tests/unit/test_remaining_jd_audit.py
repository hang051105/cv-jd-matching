"""Offline audit invariants, no corpus/model/DB access."""
import json
from types import SimpleNamespace as NS
import pytest
from scripts.remaining_jd_audit import classify_title,read_rows,select_cohort,Freeze,quantity_audit,clause_blockers,write_new
from app.services.jd_extractor import JDExtractor
from tests.unit.test_taxonomy_normalization import load,concept,document

@pytest.mark.parametrize('title,expected',[
    ('Senior Infrastructure Engineer','INCLUDE'),('Junior Tableau Developer FULLTIME','INCLUDE'),
    ('Lead .NET Programmer Analyst','INCLUDE'),('DevOps Lead','INCLUDE'),
    ('IT Project Manager (Mobile Apps)','INCLUDE'),('Network Administrator','INCLUDE'),
    ('Mechanical Drafters in the Food Industry','EXCLUDE'),('Childcare Workers','EXCLUDE'),
    ('Atoll Engineer','REVIEW'),('RF Engineer','REVIEW'),('Project Manager','REVIEW'),
    ('Lead Generation Specialist','REVIEW'),('','REVIEW'),('Senior Citizens Coordinator','REVIEW')])
def test_title_domain_uses_explicit_title_not_gate(title,expected):
    assert classify_title(title)[0]==expected


def test_selection_label_blind_entire_source_and_stable(tmp_path):
    source=tmp_path/'dev.jsonl'
    source.write_text('\n'.join(json.dumps({'Job-Description':f'## Job Title\n{title}\n## Requirements\nunknown',
        'Resume-matched':{'not_a_string':'must never access'},'Resume-unmatched':None}) for title in ['Software Engineer','Childcare Workers','Cloud Architect','Atoll Engineer']),encoding='utf-8')
    rows=read_rows(source)
    assert len(rows)==4 and len(select_cohort(rows))==2
    assert select_cohort(list(reversed(rows)))==select_cohort(rows)
    assert all(set(row)<= {'id','jd','title','decision','reason','sha256'} for row in rows)


def test_all_blockers_not_only_primary():
    taxonomy=load([concept('Python',kind='TECHNICAL_SKILL')])
    result=JDExtractor(taxonomy).extract(document('Requirements\n3 years using Python and unknownWidget'),document_id='jd')
    clauses=[c for c in result.requirement_clauses if c.requiredness=='REQUIRED']
    codes=set(code for clause in clauses for code in clause_blockers(result,clause,'Requirements\n3 years using Python and unknownWidget'))
    assert 'UNSUPPORTED_SCORING_CONSTRAINT' not in codes
    assert 'REVIEW_INCOMPLETE' in codes
    assert 'CUSTOM_REVIEW_REQUIRED' in codes


def test_quantity_loss_scope_and_evidence_locality():
    def atom(a,b,value=None,scope=None):
        constraint=NS(value=value,unit='years') if value is not None else None
        return NS(id=str(a),evidence=[NS(start=a,end=b)],skill_duration=constraint,experience_constraint=None,numeric_constraint=None,unsupported_scope=scope)
    text='two years Python; two years Docker; 2-year degree; Five years unknown'
    result=NS(requirement_atoms=[atom(0,16,2),atom(49,len(text),scope='UNSUPPORTED_ROLE')])
    rows=quantity_audit(result,text)
    assert [r['state'] for r in rows]==['STRUCTURED','LOST','NONPROFESSIONAL','SCOPED_REVIEW']


def test_freeze_rejects_source_and_input_mutation(tmp_path):
    (tmp_path/'app').mkdir();source=tmp_path/'app/test.py';source.write_text('a=1')
    data=tmp_path/'input.json';data.write_text('{}')
    frozen=Freeze(tmp_path,[data]);frozen.guard()
    source.write_text('a=2')
    with pytest.raises(ValueError,match='Source changed'):frozen.guard()
    source.write_text('a=1');data.write_text('[]')
    with pytest.raises(ValueError,match='input changed'):frozen.guard()


def test_exclusive_output_never_overwrites(tmp_path):
    path=tmp_path/'result.json';write_new(path,{'historical':True})
    with pytest.raises(FileExistsError):write_new(path,{})
    assert json.loads(path.read_text())=={'historical':True}


def test_equal_quantities_in_one_clause_cannot_reuse_one_constraint():
    text='two years Python and two years Docker'
    atom=NS(id='one',evidence=[NS(start=0,end=len(text))],skill_duration=NS(value=2,unit='years'),experience_constraint=None,numeric_constraint=None,unsupported_scope=None)
    rows=quantity_audit(NS(requirement_atoms=[atom]),text)
    assert [r['state'] for r in rows]==['STRUCTURED','LOST']


def test_compound_quantity_preserved_as_single_duration():
    text='2 years 6 months using Python'
    atom=NS(id='compound',evidence=[NS(start=0,end=len(text))],skill_duration=NS(value=2.5,unit='years'),experience_constraint=None,numeric_constraint=None,unsupported_scope=None)
    rows=quantity_audit(NS(requirement_atoms=[atom]),text)
    assert len(rows)==1 and rows[0]['months']==30 and rows[0]['state']=='STRUCTURED'
