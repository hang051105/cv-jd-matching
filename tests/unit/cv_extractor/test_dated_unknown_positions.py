import pytest
from app.services.cv_extractor.structural import implicit_position
from app.services.cv_extractor.assertions import detect


@pytest.mark.parametrize('title', ['Tool and Die maker', 'Assistant to Senior Cost estimators', 'Chartered Accountant (CA)'])
def test_occupation_titles_do_not_depend_on_taxonomy_or_capitalization(title):
    assert implicit_position(title)


def test_bulleted_dated_unknown_positions_remain_owned_jobs(extract):
    value = extract('Experience\n- Level III Tool and Die maker at Example Co (2015 - 2020)\n- Assistant to Senior Cost estimators at Sample Ltd (2010 - 2015)')
    assert len(value.employments) == 2
    assert all(f.position_raw and f.company and f.start_date and f.end_date for f in value.employments)
    assert all(f.role_mention_id for f in value.employments)


def test_actions_do_not_become_unknown_positions():
    assert not implicit_position('Managed delivery with the project manager')


@pytest.mark.parametrize('verb', ['Oversaw', 'Configured', 'Deployed', 'Maintained', 'Administered', 'Operated'])
def test_direct_work_actions_provide_usage_evidence(verb):
    text = verb+' Python systems'
    assert detect(text, text.index('Python'), text.index('Python')+6, 'WORK_EXPERIENCE', 'TECHNICAL_SKILL') == 'USED'
    text = 'Never '+text.lower()
    assert detect(text, text.index('python'), text.index('python')+6, 'WORK_EXPERIENCE', 'TECHNICAL_SKILL') == 'NEGATED'
