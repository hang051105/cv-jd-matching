import pytest
from app.services.cv_extractor.assertions import detect

@pytest.mark.parametrize('name',[
    'AWS Certified Machine Learning – Specialty',
    'DeepLearning.AI Deep Learning Specialization – Coursera',
    'Learning Python Certificate',
])
@pytest.mark.parametrize('prefix,expected',[
    ('', 'OBTAINED'), ('2021 ', 'OBTAINED'),
    ('Currently learning ', 'LEARNING'), ('Đang học ', 'LEARNING'),
    ('Preparing for ', 'PREPARING'), ('Chuẩn bị thi ', 'PREPARING'),
    ('Earned ', 'OBTAINED'), ('Want to ', 'ASPIRATIONAL'),
])
def test_title_words_do_not_override_external_assertion(name,prefix,expected):
    text=prefix+name
    assert detect(text,len(prefix),len(text),'CERTIFICATIONS','CERTIFICATION')==expected

@pytest.mark.parametrize('prefix,expected', [('Learning ', 'LEARNING'),('Used ', 'USED'),('Never used ', 'NEGATED')])
def test_real_skill_cues_are_preserved(prefix,expected):
    assert detect(prefix+'Machine Learning',len(prefix),len(prefix+'Machine Learning'),'PROJECTS','TECHNICAL_SKILL')==expected

def test_unknown_certificate_title_is_not_learning(extract):
    result=extract('Certifications\nAWS Certified Machine Learning – Specialty')
    cert=next(m for m in result.mentions if m.entity_type=='CERTIFICATION')
    assert cert.surface=='AWS Certified Machine Learning – Specialty'
    assert cert.assertion=='OBTAINED'
    assert result.certifications[0].status=='OBTAINED'
