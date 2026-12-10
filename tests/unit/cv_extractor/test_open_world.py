from app.domain.document import DocumentBlock,ParsedDocument
from app.services.cv_extractor import CVExtractor

def test_unknown_business_positions_are_still_employment_facts(extract):
    result=extract('KINH NGHIỆM LÀM VIỆC\n2024 - Nay\nCông ty cổ phần HLT\nChuyên viên kinh doanh\n- Phân tích nhu cầu khách hàng\n2022 - 2023\nCông ty cổ phần MML\nNhân viên kinh doanh\n- Tư vấn khách hàng')
    assert [(f.company,f.position_raw) for f in result.employments]==[('Công ty cổ phần HLT','Chuyên viên kinh doanh'),('Công ty cổ phần MML','Nhân viên kinh doanh')]
    assert [f.start_date.year for f in result.employments]==[2024,2022]

def test_wrapped_explicit_skill_and_certification_ownership(extract):
    result=extract('CHỨNG CHỈ\nSCPS™ – Chuyên viên bán hàng chuyên nghiệp\nKỸ NĂNG\nKỹ năng giải quyết vấn\n\nđề\nKỹ năng quản lý thời\n\ngian')
    assert len(result.certifications)==1
    assert all(m.entity_type=='CERTIFICATION' for m in result.mentions if m.evidence.section=='CERTIFICATIONS')
    skills=[m for m in result.mentions if m.evidence.section=='SKILLS']
    assert [' '.join(m.surface.split()) for m in skills]==['giải quyết vấn đề','quản lý thời gian']
    assert all(m.assertion=='STATED' for m in skills)
    assert all(m.evidence.text==m.surface for m in skills)

def test_full_width_header_resets_stale_contact_column(taxonomy):
    texts=[('CONTACT',1),('name@example.test',1),('KINH NGHIỆM LÀM VIỆC',None),('2022 - 2023',None),('Công ty cổ phần MML',None),('Nhân viên kinh doanh',None),('- Used Python',1)]
    source='';blocks=[]
    for i,(text,column) in enumerate(texts):
        start=len(source);source+=text+'\n'
        blocks.append(DocumentBlock(id=str(i),start=start,end=len(source),text=text+'\n',column=column,page=1))
    document=ParsedDocument(canonical_text=source,blocks=blocks,parsing_method='PDF_LAYOUT')
    result=CVExtractor(taxonomy).extract(document,document_id='cv')
    assert len(result.employments)==1
    assert result.employments[0].company=='Công ty cổ phần MML'
    assert any(m.surface=='Python' and m.assertion=='USED' for m in result.mentions)


def test_action_evidence_is_retained_without_inventing_a_role(extract):
    result=extract('KINH NGHIỆM LÀM VIỆC\n2022 - 2023\nCông ty MML\nNhân viên kinh doanh\nPhân tích nhu cầu khách hàng và đề xuất cải tiến quy trình.')
    action=next(m for m in result.mentions if m.entity_type=='CAPABILITY')
    assert action.surface=='Phân tích nhu cầu khách hàng và đề xuất cải tiến quy trình.'
    assert action.assertion=='USED' and action.concept_id is None
    assert action.id in result.employments[0].skill_mention_ids
    assert not any(m.canonical_name=='Business Analyst' for m in result.mentions)
