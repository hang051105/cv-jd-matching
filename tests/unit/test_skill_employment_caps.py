"""User-approved employment-span policy, with boundaries and evidence controls."""
from decimal import Decimal
import pytest
from tests.unit.test_skill_duration_sources import taxonomy, score

@pytest.mark.parametrize('requirement,months,expected',[
 ('Less than 2 years using Python',12,'100'),
 ('Less than 2 years using Python',24,'0'),
 ('Less than 2 years using Python',36,'0'),
 ('At most 2 years using Python',24,'100'),
 ('At most 2 years using Python',36,'0'),
 ('0-3 years using Python',36,'100'),
 ('0-2 years using Python',36,'0'),
 ('2-4 years using Python',12,'50'),
 ('At least 0 years using Python',12,'100'),
])
def test_direct_employment_hard_cap(taxonomy,requirement,months,expected):
 end={12:'Dec 2020',24:'Dec 2021',36:'Dec 2022'}[months]
 result=score(taxonomy,requirement,f'Work Experience\nDeveloper | A\nJan 2020 - {end}\nPython')
 assert result.final_score==Decimal(expected)
 assert result.requirement_scores[0].inputs['skill_duration_months']==str(months)

@pytest.mark.parametrize('body',[
 'Skills\nPython',
 'Work Experience\nDeveloper | A\nPython',
 'Projects\nExample\nJan 2020 - Dec 2022\nPython',
])
def test_skill_cap_requires_dated_professional_link(taxonomy,body):
 assert score(taxonomy,'Less than 2 years using Python',body).final_score is None

def test_unrelated_career_does_not_violate_skill_cap(taxonomy):
 result=score(taxonomy,'Less than 2 years using Python','Work Experience\nAccountant | A\nJan 2010 - Dec 2019\nAccounting\nDeveloper | B\nJan 2020 - Dec 2020\nPython')
 assert result.final_score==Decimal('100')

def test_overlapping_python_jobs_count_once(taxonomy):
 result=score(taxonomy,'At most 3 years using Python','Work Experience\nDeveloper | A\nJan 2020 - Dec 2021\nPython\nDeveloper | B\nJan 2021 - Dec 2022\nPython')
 assert result.final_score==Decimal('100')
 assert result.requirement_scores[0].inputs['skill_duration_months']=='36'

def test_negated_skill_cannot_earn_cap_credit(taxonomy):
 assert score(taxonomy,'Less than 2 years using Python','Work Experience\nDeveloper | A\nJan 2020 - Dec 2020\nPython: never used').final_score==Decimal('0')

def test_coarse_dates_cannot_prove_under_cap(taxonomy):
 assert score(taxonomy,'Less than 2 years using Python','Work Experience\nDeveloper | A\n2020 - 2020\nPython').final_score is None
