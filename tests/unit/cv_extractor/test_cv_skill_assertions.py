"""B01 / CV-A01–A09: source-local assertions and owned skill defaults."""
import pytest
from app.services.cv_extractor.assertions import detect

@pytest.mark.parametrize('prefix,expected', [
    ('Không rành ', 'NEGATED'), ('no knowledge of ', 'NEGATED'),
    ('Without experience in ', 'NEGATED'), ('Never used ', 'NEGATED'),
    ('Chưa thành thạo ', 'UNKNOWN'), ('Không thành thạo ', 'UNKNOWN'),
    ('Limited knowledge of ', 'UNKNOWN'), ('Đang học ', 'LEARNING'),
    ('Mong muốn làm việc với ', 'ASPIRATIONAL'), ('Không sử dụng ', 'NEGATED'),
    ('', 'STATED'), ('proficient in ', 'STATED'),
])
def test_a01_a02_a06_cues_and_positive_controls(prefix, expected):
    assert detect(prefix+'Docker', len(prefix), len(prefix)+6, 'SKILLS', 'TECHNICAL_SKILL') == expected

@pytest.mark.parametrize('section', ['Work Experience', 'Projects'])
@pytest.mark.parametrize('line,skill', [
    ('Lập trình backend bằng Python, Docker', 'Docker'),
    ('Tech stack: React, Node.js', 'React'), ('Công nghệ: Python, Docker', 'Python'),
])
def test_a04_a05_owned_default_and_skills_control(extract, section, line, skill):
    result = extract(section+'\nBackend Developer\n2020 - 2022\n'+line)
    mention = next(m for m in result.mentions if m.surface == skill)
    assert mention.assertion == 'USED'
    assert any(mention.id in f.skill_mention_ids for f in [*result.employments, *result.projects])
    stated = extract('Skills\n'+line)
    assert next(m for m in stated.mentions if m.surface == skill).assertion == 'STATED'
    assert not stated.employments and not stated.projects

@pytest.mark.parametrize('prefix,expected', [
    ('Limited knowledge of ', 'UNKNOWN'), ('Chưa thành thạo ', 'UNKNOWN'),
    ('Không sử dụng ', 'NEGATED'), ('Đang học ', 'LEARNING'),
    ('Mong muốn làm việc với ', 'ASPIRATIONAL'),
])
def test_a06_a09_cue_wins_owned_default(extract, prefix, expected):
    result = extract('Work Experience\nBackend Developer\n2020 - 2022\n'+prefix+'Docker\nTech stack: Python')
    docker = next(m for m in result.mentions if m.surface == 'Docker')
    assert docker.assertion == expected
    assert next(m for m in result.mentions if m.surface == 'Python').assertion == 'USED'
    if expected == 'UNKNOWN':
        assert 'LIMITED_PROFICIENCY' in docker.detection_reasons
        assert any(r.source_id == docker.id and r.message == 'LIMITED_PROFICIENCY' for r in result.review_items)
    assert docker.evidence.text == 'Docker'


def test_a03_a07_scope_and_negative_control(extract):
    result = extract('Skills\nLimited knowledge of Docker; no knowledge of Python\nUsed React but never used Angular. Currently learning Java.\nDocker')
    assert [(m.surface, m.assertion.value) for m in result.mentions if m.surface in {'Docker', 'Python'}] == [
        ('Docker', 'UNKNOWN'), ('Python', 'NEGATED'), ('Docker', 'STATED')]
    for skill, state in [('React','STATED'), ('Angular','NEGATED'), ('Java','LEARNING')]:
        assert next(m for m in result.mentions if m.surface == skill).assertion == state


def test_a08_company_contact_and_project_control(extract):
    result = extract('Work Experience\nBackend Developer\nCompany: Docker\n2020 - 2022\nEmail: react@example.org\nTech stack: Python\nProjects\nProject: Portfolio\nTech stack: React')
    assert not any(m.surface == 'Docker' for m in result.mentions)
    assert all(m.evidence.text != 'react' for m in result.mentions)
    react = next(m for m in result.mentions if m.surface == 'React')
    assert react.assertion == 'USED'
    assert any(react.id in p.skill_mention_ids for p in result.projects)


def test_a08_section_alone_does_not_invent_concrete_skill_owner(extract):
    for text in ['Work Experience\nTech stack: Python', 'Projects\nTech stack: Python']:
        result=extract(text)
        python=next(m for m in result.mentions if m.surface=='Python')
        assert python.assertion=='UNKNOWN'
        assert 'SKILL_OWNERSHIP_UNRESOLVED' in python.detection_reasons
    named=extract('Projects\nProject: Portfolio\nTech stack: Python')
    assert next(m for m in named.mentions if m.surface=='Python').assertion=='USED'
