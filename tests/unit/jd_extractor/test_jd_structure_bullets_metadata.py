import pytest
from app.domain.document import ParsedDocument
from app.services.jd_extractor.structure import segment, requiredness, is_metadata, is_offered_benefit

def rows(text):
 return [(text[s.start:s.end],requiredness(text[s.start:s.end],s.section).value) for s in segment(ParsedDocument(canonical_text=text,parsing_method='TEXT'),input_context='REQUIREMENTS')]

def test_numbered_field_recovers_internal_bullets_with_exact_offsets():
 text='1. Years of Experience: At least 1 year work experience, 2. Required Skill: - English skill: Ability to read/write technical documentation, - Capability to install Windows and Linux, - Capability to edit JAVA, 3. Working place and hours: - Hanoi office - Monday to Friday'
 result=rows(text)
 assert any(value=='Capability to install Windows and Linux,' and status=='REQUIRED' for value,status in result)
 assert any(value=='Capability to edit JAVA,' and status=='REQUIRED' for value,status in result)
 assert not any('English skill' in value and 'Windows' in value for value,status in result)
 assert any('Monday to Friday' in value and status=='INFORMATIONAL' for value,status in result)

def test_parenthesized_plus_and_dash_are_not_flattened_bullets():
 text='1. Experience: 3 years as Fullstack (Front-end + Back-end), 2. Required Skill: - Python - Docker'
 result=rows(text)
 assert any('Fullstack (Front-end + Back-end)' in value for value,status in result)

@pytest.mark.parametrize('text',['2. Tuổi: dưới 30','3) Working hours: 9-5','+ Giới tính: Nam/Nữ'])
def test_numbered_metadata(text):
 assert is_metadata(text)

@pytest.mark.parametrize('text',['Các bạn sẽ được đào tạo ngay từ bước đầu','Ứng viên được đào tạo AWS miễn phí','2. Bạn sẽ được đào tạo tiếng Nhật'])
def test_offered_training(text):
 assert is_offered_benefit(text)
 assert rows(text)[0][1]=='INFORMATIONAL'

@pytest.mark.parametrize('text',['Có khả năng đào tạo nhân viên','Kinh nghiệm đào tạo nhân viên AWS','Có kiến thức về hệ thống sức khỏe điện tử'])
def test_capabilities_remain_active(text):
 assert not is_metadata(text)
 assert not is_offered_benefit(text)
 assert rows(text)[0][1]=='REQUIRED'

def test_wrapped_quantified_experience():
 text='A minimum of 1 years of relevant\nexperience'
 assert rows(text)==[(text,'REQUIRED')]

def test_age_does_not_swallow_criterion():
 text='Độ tuổi: 25 – 35 Tốt nghiệp đại học chuyên ngành xây dựng'
 result=rows(text)
 assert result[0][1]=='INFORMATIONAL'
 assert result[1][0].startswith('Tốt nghiệp') and result[1][1]=='REQUIRED'

def test_gender_does_not_swallow_criterion():
 result=rows('Giới tính: Nam/Nữ Có kinh nghiệm Python')
 assert result[0][1]=='INFORMATIONAL'
 assert result[1][1]=='REQUIRED'

def test_notation_and_negation_preserved():
 text='Không yêu cầu kinh nghiệm. Proficient in .NET, Node.js (e.g., AWS). Knowledge of SQL.'
 result=rows(text)
 assert len(result)==3
 assert result[0][1]=='INFORMATIONAL'
 assert result[1][0]=='Proficient in .NET, Node.js (e.g., AWS).'

@pytest.mark.parametrize('text,tail',[
 ('Có laptop cá nhân Có kinh nghiệm NVKD tối thiểu 6 tháng','Có kinh nghiệm NVKD tối thiểu 6 tháng'),
 ('Tuổi từ 20 trở lên, có bằng tốt nghiệp THPT','có bằng tốt nghiệp THPT'),
 ('Tuổi từ 30 trở lên Có kinh nghiệm kiểm hàng','Có kinh nghiệm kiểm hàng'),
 ('Tuổi từ 25- 35 tuổi Có 2 năm kinh nghiệm trở lên','Có 2 năm kinh nghiệm trở lên'),
 ('Lương: Cơ bản theo từng cấp độ chuyên môn. Tốt nghiệp các ngành CNTT, IT','Tốt nghiệp các ngành CNTT, IT'),
 ('Giới tính: Nam Kinh nghiệm 6 tháng trở lên','Kinh nghiệm 6 tháng trở lên'),
 ('Có laptop cá nhân Có khả năng điều khiển thiết bị Quantum','Có khả năng điều khiển thiết bị Quantum'),
])
def test_operational_prefix_preserves_criteria(text,tail):
 result=rows(text)
 assert any(tail in value and importance!='INFORMATIONAL' for value,importance in result)

def test_education_exemption_after_gender_keeps_exemption_scope():
 result=rows('Giới tính: Nam Trình độ chuyên môn: Không yêu cầu trình độ')
 assert ('Không yêu cầu trình độ','INFORMATIONAL') in result
 assert not any(text=='Trình độ chuyên môn:' for text,_ in result)

@pytest.mark.parametrize('text',['Làm việc tại Hà Nội.','Sẵn sàng làm việc ngoài giờ và đi công tác','Yêu cầu đi làm tối thiểu 8 buổi/tuần.','Xoay ca theo tuần.','Yêu cầu sức khỏe tốt, không có vấn đề thị lực.'])
def test_exact_operational_variants(text):
 assert is_metadata(text)

def test_field_boundary_survives_single_document_block():
 from app.domain.document import DocumentBlock
 text='Có laptop cá nhân Có khả năng điều khiển thiết bị Quantum'
 doc=ParsedDocument(canonical_text=text,parsing_method='TEXT',blocks=[DocumentBlock(id='block-0001',text=text,start=0,end=len(text))])
 spans=segment(doc,input_context='REQUIREMENTS')
 assert [text[s.start:s.end] for s in spans]==['Có laptop cá nhân','Có khả năng điều khiển thiết bị Quantum']

def test_entity_like_semicolon_and_ms_excel_preserved():
 assert len(rows('A problem-solver who isn&039;t afraid to propose solutions.'))==1
 assert len(rows('Strong proficiency in SQL and MS. Excel (Advanced Level).'))==1

def test_inline_experience_heading_separates_same_block():
 from app.domain.document import DocumentBlock
 text='Education: Bachelor’s Degree in Finance Experience: 5+ years of data analytics.'
 doc=ParsedDocument(canonical_text=text,parsing_method='TEXT',blocks=[DocumentBlock(id='b',text=text,start=0,end=len(text))])
 result=[text[s.start:s.end] for s in segment(doc,input_context='REQUIREMENTS')]
 assert result==['Bachelor’s Degree in Finance','5+ years of data analytics.']

def test_selected_technical_editorial_labels():
 text='Data Modeling: Experience in SQL performance. Modern Tools: Familiar with Airflow, Kafka. GCP Expertise: Deep mastery of Big Query.'
 doc=ParsedDocument(canonical_text=text,parsing_method='TEXT')
 result=segment(doc,input_context='REQUIREMENTS')
 assert len(result)==3
 assert all(requiredness(text[s.start:s.end],s.section).value=='REQUIRED' for s in result)

def test_plus_bullets_do_not_swallow_experience_under_age():
 result=rows('+ Nam/Nữ. Độ tuổi: 22 - 35 + Có ít nhất 2 năm kinh nghiệm vị trí QC + Có thể tăng ca theo yêu cầu công việc')
 assert any('2 năm kinh nghiệm' in text and importance=='REQUIRED' for text,importance in result)

@pytest.mark.parametrize('text,active,inactive',[
 ('Tốt nghiệp ngành cơ khí chế tạo máy Không yêu cầu kinh nghiệm Làm việc tại 1 trong 2 cơ sở: 1. Km12, đường 32, Hà Nội. 2. Khu CN Nam Thăng Long, Hà Nội.','Tốt nghiệp ngành cơ khí chế tạo máy','Khu CN Nam Thăng Long, Hà Nội.'),
 ('Trình độ học vấn: Từ trung cấp, Cao đẳng trở lên các ngành công nghệ thông tin Ưu tiên có bằng lái xe B2 Địa chỉ nơi làm việc: Số 328 đường Võ Thị Sáu. KP1, TP Biên Hòa. Tỉnh Đồng Nai.','Trình độ học vấn: Từ trung cấp, Cao đẳng trở lên các ngành công nghệ thông tin','Tỉnh Đồng Nai.'),
 ('Tốt nghiệp: Cao đẳng, Đại học về ngành Cơ khí Có thể tăng ca đáp ứng tiến độ công việc Chịu khó, siêng năng, có thể đi công trình (nếu có) Có tinh thần trách nhiệm. Chấp nhận sinh viên mới ra trường','Tốt nghiệp: Cao đẳng, Đại học về ngành Cơ khí','có thể đi công trình (nếu có)'),
 ('Làm việc theo chế độ 03 ca (bắt buộc) Trình độ từ trung cấp trở lên, thuộc các ngành Hóa. Mắt không bị cận quá 4 đi-ốp Nam - Sức khỏe tốt','Trình độ từ trung cấp trở lên, thuộc các ngành Hóa.','Làm việc theo chế độ 03 ca (bắt buộc)'),
])
def test_mixed_field_boundaries_with_real_blocks(text,active,inactive):
 from app.domain.document import DocumentBlock
 doc=ParsedDocument(canonical_text=text,parsing_method='TEXT',blocks=[DocumentBlock(id='b',text=text,start=0,end=len(text))])
 result=[(text[s.start:s.end],requiredness(text[s.start:s.end],s.section).value) for s in segment(doc,input_context='REQUIREMENTS')]
 assert (active.removeprefix('Trình độ học vấn: '),'REQUIRED') in result
 assert (inactive,'INFORMATIONAL') in result
 assert all(text[s.start:s.end] for s in segment(doc,input_context='REQUIREMENTS'))

def test_role_working_at_is_not_location():
 text='Tốt nghiệp Cao đẳng. - Có kinh nghiệm từ 3 năm làm việc tại vị trí tương đương hoặc các vị trí tương đồng. - Ưu tiên có kinh nghiệm về công tác trong lĩnh vực giáo dục.'
 result=rows(text)
 assert all(importance!='INFORMATIONAL' for _,importance in result)
 assert any('3 năm làm việc tại vị trí' in value for value,_ in result)

def test_nice_to_have_governs_following_bullets():
 result=rows('Experience: • Python. • Nice to have: - Experience in Hadoop ecosystem including HDFS, MapReduce, YARN, Hive... - Experience in building large-scale data processing Knowledge / Skills: • Strong problem-solving skills.')
 assert any('Hadoop' in text and importance=='PREFERRED' for text,importance in result)
 assert any('large-scale' in text and importance=='PREFERRED' for text,importance in result)
 assert any('Strong problem' in text and importance=='REQUIRED' for text,importance in result)
 assert not any(text.endswith('Knowledge /') for text,_ in result)

def test_education_editorial_label_has_no_residue():
 result=rows('Trình độ học vấn: Tốt nghiệp Đại học. Kinh nghiệm: Tối thiểu 1-3 năm kinh nghiệm. Kiến thức chuyên môn: Kỹ năng mềm:')
 assert not any(text in {'Trình độ','Kiến thức chuyên môn:'} for text,_ in result)

def test_numbered_labels_belong_to_following_item():
 result=rows('1. Tốt nghiệp đại học. 2. Tuổi từ 24 đến 35. 3. Có ít nhất 1 năm kinh nghiệm. 4. Có khả năng giao tiếp bằng tiếng Anh, ưu tiên biết thêm tiếng Nhật.')
 assert len(result)==5
 assert result[1][0].startswith('2.') and result[1][1]=='INFORMATIONAL'
 assert result[-1][1]=='PREFERRED'

def test_degree_then_have_ux_research_boundary():
 result=rows('A Bachelor&039;s degree (required) in or related to design, UX, UI, graphic design, product design or other disciplines Have UX Research experience.')
 assert len(result)==2 and result[1][0]=='Have UX Research experience.'

def test_annotated_warehouse_product_is_not_dash_bullet():
 result=rows('• Snowflake – Cloud data warehouse platform')
 assert result==[('Snowflake – Cloud data warehouse platform','REQUIRED')]
 assert len(rows('Requirements: - Python - SQL'))==2

def test_education_label_after_metadata_is_not_empty_active_clause():
 result=rows('Độ tuổi / Ngoại hình / Sức khỏe: 20 - 35 tuổi, Sức khỏe tốt. Trình độ học vấn: Tốt nghiệp cao đẳng trở lên.')
 assert not any(value=='Trình độ học vấn:' for value,_ in result)
 assert ('Tốt nghiệp cao đẳng trở lên.','REQUIRED') in result

def test_compound_qualification_headings_recover_auto_requirement_scope():
 text='KEY RESPONSIBILITIES:\n- Deliver software.\nSKILLS/COMPETENCY SPECIFICATION\nCompetency/Skill Requirements:\n- Experience in Kotlin or Java\nBehaviour skills:\n- Good teamwork\nLanguages:\n- Able to communicate in English\nEducation Qualifications / Experience Requirements:\n- Middle: 2-5 years of experience\nWhy you’ll love working here:\n- Training and free coffee'
 spans=segment(ParsedDocument(canonical_text=text,parsing_method='TEXT'),input_context='AUTO')
 actual=[(text[s.start:s.end],requiredness(text[s.start:s.end],s.section).value) for s in spans]
 assert ('Experience in Kotlin or Java','REQUIRED') in actual
 assert ('Able to communicate in English','REQUIRED') in actual
 assert ('Middle: 2-5 years of experience','REQUIRED') in actual
 assert actual[-1][1]=='INFORMATIONAL'

def test_resumed_requirement_tail_keeps_negation_and_parentheses():
 text='Giới tính NAM Độ tuổi 20 - 35 Thông thạo Photoshop (thiết kế) Nếu chưa có kinh nghiệm sẽ đào tạo và hướng dẫn.'
 result=rows(text)
 assert any('Thông thạo Photoshop' in value and 'Nếu chưa có kinh nghiệm' in value for value,_ in result)
 assert not any(value.startswith('có kinh nghiệm sẽ') for value,_ in result)

def test_existing_bullets_take_precedence_over_operational_flattening():
 result=rows('• Độ tuổi: từ 28 tuổi. • Trình độ chuyên môn: Tốt nghiệp từ Cao đẳng trở lên. • Kinh nghiệm: từ 02 năm trở lên.')
 assert not any(value=='Trình độ chuyên môn:' for value,_ in result)
 assert ('Tốt nghiệp từ Cao đẳng trở lên.','REQUIRED') in result

@pytest.mark.parametrize('bullet',['⁃','−'])
def test_unicode_bullets_preserve_requirements_without_bare_glyph_clause(bullet):
 result=rows(f'{bullet} Kinh nghiệm: 3 năm trở lên {bullet} Tốt nghiệp: Cao đẳng, đại học {bullet} Có khả năng đọc hiểu tiếng Anh')
 assert len(result)==3 and all(value!=bullet for value,_ in result)

def test_slash_numbering_and_bilingual_labels_have_no_residue():
 result=rows('1/ Kinh nghiệm: 1 năm. 2/ Trình độ: không yêu cầu. 3/ Biết sử dụng office')
 assert not any(value in {'1/','2/','3/'} for value,_ in result)
 bilingual=rows('Trình độ học vấn/ Education: Bằng cử nhân đại học Kinh nghiệm/ Experience: Có kinh nghiệm trong các dự án IT là một lợi thế Ngoại ngữ / Foreign language: - Tiếng Hàn giao tiếp tốt Kỹ năng/ Skills: Sử dụng tốt Microsoft Office')
 assert not any(value.endswith('/') for value,_ in bilingual)

def test_lowercase_experience_in_descriptive_label_does_not_leave_adjective():
 result=rows('• Qualification: Bachelor’s degree in IT. • Realistic experience: LINQ, Store Procedure, analyze Database')
 assert not any(value=='Realistic' for value,_ in result)

def test_experience_heading_preserves_quantity_with_postfix_comparator():
 from app.services.jd_extractor import JDExtractor
 from tests.unit.matching.conftest import taxonomy
 from scripts.evaluation_integrity import text_document
 jd=JDExtractor(taxonomy.__wrapped__()).extract(text_document('Kinh nghiệm: 3 năm trở lên'),document_id='jd',input_context='REQUIREMENTS')
 quantities=[a.experience_constraint.duration for a in jd.requirement_atoms if a.experience_constraint]
 assert quantities and quantities[0].value==3

def test_inline_exemption_does_not_consume_next_education_field():
 result=rows('Nam: tuổi từ 25 – 35 Kinh nghiệm: Không yêu cầu KN Trình độ : Tốt nghiệp trung cấp trở lên')
 assert ('Tốt nghiệp trung cấp trở lên','REQUIRED') in result

def test_plus_bullets_upper_age_and_education_label_remain_separate():
 result=rows('+ Độ tuổi dưới 30 tuổi + Có kiến thức tốt về Drupal/HTML/CSS. + Tiếng Anh: giao tiếp tốt')
 assert result[0][1]=='INFORMATIONAL'
 assert any('Drupal' in value and importance=='REQUIRED' for value,importance in result)
 assert all(value!='+' for value,_ in result)

def test_selected_degree_label_does_not_reset_all_following_requirements():
 result=rows('Bachelor degree: Electrical, automation or mechatronic major. - Fluent English - Working experience : More than 3 years')
 assert any('Electrical' in value and importance=='REQUIRED' for value,importance in result)

def test_subject_is_preserved_when_leaving_age_metadata():
 result=rows('Độ tuổi từ 22 - 36 - Ứng viên có ít nhất 6 tháng kinh nghiệm ở vị trí tương đương')
 assert not any(value.endswith('Ứng viên') for value,_ in result)
 assert any(value.startswith('Ứng viên có') for value,_ in result)

def test_heading_fragment_created_after_metadata_is_not_an_empty_requirement():
 result=rows('Giới tính: Nam Kinh nghiệm: Sinh viên mới ra trường hoặc kinh nghiệm quản lý suất ăn công nghiệp.')
 assert not any(value.strip()=='Kinh nghiệm:' for value,_ in result)
 assert any('Sinh viên mới ra trường' in value for value,_ in result)

def test_numbered_workplace_heading_is_informational():
 result=rows('1. Experience: 2 years. 2. Working place and hours: - NSV Ha Noi Office. - Monday to Friday')
 assert any('NSV Ha Noi Office' in value and importance=='INFORMATIONAL' for value,importance in result)
