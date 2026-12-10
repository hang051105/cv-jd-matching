"""Reviewed product definitions and deliberate non-tool/multi-purpose controls."""
import asyncio
from pathlib import Path
from tests.campaign_fixtures import fixture_data
from decimal import Decimal
import pytest
from scripts.benchmark_extraction import taxonomy_from
from tests.unit.matching.test_software_use_classes import evaluate

# Reduced reviewed decisions; inventory completeness tests historical dispositions.
LEDGER=fixture_data('software_membership.json')
@pytest.fixture(scope='module')
def taxonomy():return asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json')))

@pytest.mark.parametrize('row',LEDGER['software_membership_decisions'],ids=lambda r:r['canonical'])
def test_reviewed_existing_product_recognized_and_credited(taxonomy,row):
 j,c,m,s=evaluate(taxonomy,'Use '+row['parent']+'.','Skills\n'+row['canonical'])
 assert m.requirement_matches[0].status=='SATISFIED'
 assert s.requirement_scores[0].score==Decimal('.85')

@pytest.mark.parametrize('name',['ANOVA','ARIMA','Data Analytics','Data Mining','Data Visualization','Linear Regression','DAX','NumPy','JAX','ClickHouse','SAP MM','SAP SD','SAP Basis','SAP ERP','Qlik','SAS Management Console'])
def test_methods_languages_and_broad_platforms_do_not_prove_tool_purpose(taxonomy,name):
 j,c,m,s=evaluate(taxonomy,'Use financial software.','Skills\n'+name)
 assert s.requirement_scores[0].score==0

def test_bounded_inventory_has_no_undecided_dispositions():
 assert len(LEDGER['inventory'])==193
 assert all(r['disposition'] in {'REVIEWED_DIRECTED_CLASS_MEMBERSHIP','LOCAL_PURPOSE_REQUIRED_NO_STATIC_PROOF','METHOD_OR_COMPETENCY_NOT_SOFTWARE_PROOF'} for r in LEDGER['inventory'])
