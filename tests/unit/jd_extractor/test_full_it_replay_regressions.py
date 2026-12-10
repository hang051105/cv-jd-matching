"""Source regressions exposed by first frozen replay; tested before repair."""
import asyncio,gzip,json
from pathlib import Path
import pytest
from app.services.jd_extractor.structure import segment
from app.services.jd_extractor import JDExtractor
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document

@pytest.mark.parametrize('text',[
 '1. Quen thuộc với kiến trúc hệ thống. 2. Quen thuộc với phần mềm và phần cứng. 3. Thành thạo tiếng Trung. 4. Tốt nghiệp ĐH trở lên.',
 '1. Python required, 2. SQL required, 3. Docker required.'
])
def test_replay_inline_numbered_items_do_not_attach_next_number(text):
 parts=[text[s.start:s.end] for s in segment(text_document(text),input_context='REQUIREMENTS')]
 assert len(parts)==(4 if 'ĐH' in text else 3)
 assert all(p.startswith(str(i)+'. ') for i,p in enumerate(parts,1))
 assert all(not p.rstrip().endswith(str(i+1)+'.') for i,p in enumerate(parts,1))

@pytest.fixture(scope='module')
def engine():return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.0.json'))))

@pytest.mark.parametrize('text',['Có sức khỏe tốt.','Độ tuổi / Ngoại hình / Sức khỏe: 20 - 35 tuổi, Sức khỏe tốt, có khả năng đi công tác dài ngày.'])
def test_replay_operational_metadata_preserved_without_skill_atoms(engine,text):
 result=engine.extract(text_document(text),document_id='operational',input_context='REQUIREMENTS')
 assert not result.requirement_atoms
 assert not result.mentions
 assert any(r.message.startswith('NON_SCORING_METADATA:') and r.details['evidence']['text']==text for r in result.review_items)

def test_replay_health_technology_custom_requirement_stays_active(engine):
 text='Có khả năng xây dựng hệ thống chăm sóc sức khỏe. Thành thạo Python.'
 result=engine.extract(text_document(text),document_id='healthtech',input_context='REQUIREMENTS')
 assert result.requirement_atoms
 assert any(m.surface=='Python' for m in result.mentions)

@pytest.mark.parametrize('text,expected',[
 ('Tuổi từ 23 - 45, tối thiểu tốt nghiệp Trung Cấp', 'tối thiểu tốt nghiệp Trung Cấp'),
 ('Tuổi từ 22 đến 32 Ưu tiên có kinh nghiệm từ 1 năm trở lên', 'Ưu tiên có kinh nghiệm từ 1 năm trở lên'),
])
def test_replay_age_metadata_does_not_swallow_other_requirement(text,expected):
 parts=[text[s.start:s.end] for s in segment(text_document(text),input_context='REQUIREMENTS')]
 assert expected in parts

@pytest.mark.parametrize('text',['Giới tính: Nam','Sẵn sàng đi công tác dài ngày','Chấp nhận đi công tác đến công trình khi được yêu cầu'])
def test_replay_operational_conditions_keep_source_for_display(engine,text):
 result=engine.extract(text_document(text),document_id='conditions',input_context='REQUIREMENTS')
 assert not result.requirement_atoms
 assert any(r.message.startswith('NON_SCORING_METADATA:') and r.details['evidence']['text']==text for r in result.review_items)
