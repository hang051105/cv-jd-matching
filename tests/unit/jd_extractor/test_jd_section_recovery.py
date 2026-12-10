"""Source-local section contracts: no blanket promotion of unheaded text."""
import asyncio
from pathlib import Path
from tests.campaign_fixtures import source_input
import pytest
from app.services.jd_extractor import JDExtractor
from app.services.document_parser.text_parser import parse_text
from scripts.benchmark_extraction import taxonomy_from

@pytest.fixture(scope='module')
def engine():
    return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json'))))

def extract(engine,text,context='AUTO'):
    doc=parse_text(text).document
    r=engine.extract(doc,document_id='section-proof',input_context=context)
    assert all(doc.canonical_text[m.evidence.start:m.evidence.end]==m.surface for m in r.mentions)
    return r

def named_modes(r):
    mm={m.id:m for m in r.mentions};am={a.id:a for a in r.requirement_atoms};out={}
    def leaves(n):return [n.atom_id] if n.type=='ATOM' else [a for c in n.children for a in leaves(c)]
    for c in r.requirement_clauses:
        for aid in leaves(c.expression):
            for mid in am[aid].mention_ids:out.setdefault(mm[mid].surface,set()).add(c.requiredness.value)
    return out

@pytest.mark.parametrize('layout',['\n','\n- ','\r\n'])
def test_quantified_applicant_paragraph_is_recovered_locally(engine,layout):
    text=('Phát triển sản phẩm React.\n\n'+layout.join([
        'Có tối thiểu 2 năm kinh nghiệm lập trình.',
        'Thành thạo Python và SQL.',
        'Có kinh nghiệm với API.',
        'Ưu tiên ứng viên biết Docker.',
    ])+'\n\nMức lương cạnh tranh.\nĐược đào tạo tiếng Nhật miễn phí.')
    r=extract(engine,text);m=named_modes(r)
    assert m['Python']=={'REQUIRED'} and m['SQL']=={'REQUIRED'}
    assert m['Docker']=={'PREFERRED'}
    assert not m.get('React',set()) & {'REQUIRED','PREFERRED'}
    assert not any(c.requiredness in ('REQUIRED','PREFERRED') and ('Mức lương' in c.evidence[0].text or 'miễn phí' in c.evidence[0].text) for c in r.requirement_clauses)

@pytest.mark.parametrize('suffix',[
    '\n\nChúng tôi phát triển React và Vue.js.',
    '\nBenefits\nThành thạo tiếng Nhật sau khóa đào tạo.',
    '\nMô tả công việc\nPhát triển hệ thống React.',
])
def test_recovery_does_not_leak_past_paragraph_or_heading(engine,suffix):
    prefix='Có ít nhất 2 năm kinh nghiệm lập trình.\nThành thạo Python.'
    r=extract(engine,prefix+suffix)
    assert named_modes(r)['Python']=={'REQUIRED'}
    assert all(c.requiredness not in ('REQUIRED','PREFERRED') for c in r.requirement_clauses if 'React' in c.evidence[0].text or 'khóa đào tạo' in c.evidence[0].text)

@pytest.mark.parametrize('text',[
    'Thành thạo Python.',
    'Có tối thiểu 2 năm kinh nghiệm lập trình.',
    'Có tối thiểu 2 năm kinh nghiệm lập trình.\n\nThành thạo Python.',
    'Benefits\nCó tối thiểu 2 năm kinh nghiệm lập trình.\nThành thạo Python.',
    'Chúng tôi có tối thiểu 2 năm kinh nghiệm.\nThành thạo Python.',
    'Được đào tạo thành thạo Python.\nCó tối thiểu 2 năm kinh nghiệm lập trình.',
])
def test_isolated_cues_and_employer_benefits_do_not_open_requirements(engine,text):
    r=extract(engine,text)
    assert all(c.requiredness not in ('REQUIRED','PREFERRED') for c in r.requirement_clauses)

def test_frozen_flutter_source_restores_requirements_and_preference(engine):
    data=source_input('test_jd_section_recovery','it_job_posting-fe398e204dbf40d378011fa9')
    r=extract(engine,data['text'],data['input_context']);m=named_modes(r)
    assert 'REQUIRED' in m['OOP'] and 'REQUIRED' in m['API']
    assert m['Docker']=={'PREFERRED'} and m['Kubernetes']=={'PREFERRED'}
    for c in r.requirement_clauses:
        text=c.evidence[0].text
        if text.startswith(('Phát triển và bảo trì','Tích hợp API','Mức lương','Môi trường làm việc','Được','Hỗ trợ đào tạo','Cơ hội')):
            assert c.requiredness not in ('REQUIRED','PREFERRED')

@pytest.mark.parametrize('tail',[
    '\nBenefits: Được đào tạo SQL.\n\nCó tối thiểu 2 năm kinh nghiệm lập trình.\nThành thạo Java.',
    '\nQuyền lợi\nĐược đào tạo SQL.\n\nCó tối thiểu 2 năm kinh nghiệm lập trình.\nThành thạo Java.',
])
def test_explicit_benefits_remain_authoritative_after_recovery(engine,tail):
    r=extract(engine,'Có tối thiểu 2 năm kinh nghiệm lập trình.\nThành thạo Python.'+tail)
    assert named_modes(r)['Python']=={'REQUIRED'}
    assert not named_modes(r).get('Java',set()) & {'REQUIRED','PREFERRED'}


def test_recovery_proof_is_source_aligned():
    from app.services.jd_extractor.section_recovery import applicant_paragraph
    from app.services.jd_extractor.structure import section_name,is_offered_benefit
    text='Mô tả.\n\nCó tối thiểu 2 năm kinh nghiệm.\n- Thành thạo Python.\n\nQuyền lợi'
    start=text.index('Có tối thiểu')
    proof=applicant_paragraph(text,start,section_name,is_offered_benefit)
    assert text[proof.anchor_start:proof.anchor_end]=='Có tối thiểu 2 năm kinh nghiệm'
    assert text[proof.support_start:proof.support_end]=='Thành thạo'
    assert text[proof.start:proof.end].endswith('Python.')


def test_unknown_skill_is_preserved_in_recovered_requirements(engine):
    r=extract(engine,'Có tối thiểu 2 năm kinh nghiệm.\nThành thạo Python và SomeNewFramework.')
    assert named_modes(r)['SomeNewFramework']=={'REQUIRED'}
    assert any(m.surface=='SomeNewFramework' and m.concept_id is None for m in r.mentions)


def test_support_after_inline_benefits_cannot_prove_earlier_anchor(engine):
    text='Có tối thiểu 2 năm kinh nghiệm lập trình.\nBenefits: Được đào tạo công nghệ.\nThành thạo Python sau khóa đào tạo.'
    r=extract(engine,text)
    assert all(c.requiredness not in ('REQUIRED','PREFERRED') for c in r.requirement_clauses)


def test_recovered_paragraph_does_not_promote_uncued_duties(engine):
    r=extract(engine,'Có tối thiểu 2 năm kinh nghiệm.\nThành thạo Python.\nViết tài liệu cho API.\nPhối hợp các nhóm QA để triển khai sản phẩm.\nCó kinh nghiệm với SQL.')
    assert named_modes(r)['Python']=={'REQUIRED'}
    assert named_modes(r)['SQL']=={'REQUIRED'}
    assert all(c.requiredness not in ('REQUIRED','PREFERRED') for c in r.requirement_clauses if c.evidence[0].text.startswith(('Viết tài liệu','Phối hợp')))


def test_explicit_optional_knowledge_is_preferred_after_recovery(engine):
    r=extract(engine,'Có tối thiểu 2 năm kinh nghiệm.\nThành thạo Python.\nNếu biết cả .NET và Flutter là một lợi thế nhưng không bắt buộc.')
    modes=named_modes(r)
    assert modes['.NET']=={'PREFERRED'} and modes['Flutter']=={'PREFERRED'}


def test_approved_parenthetical_preference_is_automatic(engine):
    # User policy supersedes the previous deferred interpretation.
    text='Có ít nhất 2 năm kinh nghiệm với ReactJS.\nThành thạo TypeScript, HTML, CSS (hoặc TailwindCSS là một lợi thế).\nCó kinh nghiệm với RESTful API.'
    r=extract(engine,text);m=named_modes(r)
    assert all(m[n]=={'REQUIRED'} for n in ['TypeScript','HTML','CSS'])
    assert m['TailwindCSS']=={'PREFERRED'}

@pytest.mark.parametrize('text',[
    'Nếu biết SQL là một lợi thế nhưng không bắt buộc, phải có Python.',
    'Phải biết SQL là một lợi thế nhưng không bắt buộc.',
])
def test_optional_suffix_never_erases_an_independent_obligation(text):
    from app.services.jd_extractor.structure import requiredness
    assert requiredness(text,'requirements')=='REQUIRED'


@pytest.mark.parametrize('marker',['1 - ','1 – ','1 — '])
def test_numbered_dash_applicant_paragraph_recovers_only_requirements(engine,marker):
    dash=marker[2]
    text=('1 '+dash+' Tham gia phát triển sản phẩm React.\n2 '+dash+' Xây dựng hệ thống.\n\n'
          '1 '+dash+' Có kinh nghiệm làm việc với PHP, Laravel hoặc NodeJS\n'
          '2 '+dash+' Nắm vững cơ sở dữ liệu MySQL, MongoDB\n'
          '3 '+dash+' Có kỹ năng làm việc nhóm\n\n'
          '1 '+dash+' Lương: Theo năng lực\n2 '+dash+' Được đào tạo Python miễn phí.')
    r=extract(engine,text);m=named_modes(r)
    for name in ['PHP','Laravel','NodeJS','MySQL','MongoDB']:assert m[name]=={'REQUIRED'}
    assert not m.get('React',set()) & {'REQUIRED','PREFERRED'}
    assert not m.get('Python',set()) & {'REQUIRED','PREFERRED'}


@pytest.mark.parametrize('text',[
    '1 - Có kinh nghiệm với Python.',
    '1 - Thành thạo Python.\n2 - Phát triển API.',
    '1 - Có kinh nghiệm Python.\n2 - Được đào tạo SQL miễn phí.',
    'Quyền lợi\n1 - Có kinh nghiệm Python.\n2 - Nắm vững SQL.',
])
def test_numbered_dash_without_applicant_corroboration_is_not_promoted(engine,text):
    r=extract(engine,text)
    assert all(c.requiredness not in ('REQUIRED','PREFERRED') for c in r.requirement_clauses)
