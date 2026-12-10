from types import SimpleNamespace
import pytest
from app.domain.entity import EntityType
from scripts.it_subset_experiment import prediction_spans

def mention(kind,surface,start,end):
 return SimpleNamespace(entity_type=EntityType(kind),surface=surface,evidence=SimpleNamespace(start=start,end=end))

def test_all_types_recover_language_and_role_without_duplicate_span():
 text='English Java Developer';prefix='Requirements\n';n=len(prefix)
 mentions=[mention('LANGUAGE','English',n,n+7),mention('TECHNICAL_SKILL','Java',n+8,n+12),
  mention('ROLE','Developer',n+13,n+22),mention('CAPABILITY','Java',n+8,n+12)]
 p,types=prediction_spans(mentions,text,prefix,'skillspan','all_mentions')
 assert p=={(0,7),(8,12),(13,22)}
 assert set(types)=={'LANGUAGE','TECHNICAL_SKILL','ROLE','CAPABILITY'}
 assert prediction_spans(mentions,text,prefix,'skillspan','skills')[0]=={(8,12)}

def test_no_gold_filter_removes_unmatched_entity():
 p,_=prediction_spans([mention('COMPANY','Example',0,7)],'Example','','skillspan','all_mentions')
 assert p=={(0,7)} # Must remain a FP if gold does not label it.

def test_adapter_heading_is_not_original_source_prediction():
 p,_=prediction_spans([mention('ROLE','Requirements',0,12)],'Java','Requirements\n','skillspan','all_mentions')
 assert not p

def test_invalid_source_offsets_fail_instead_of_silent_alignment():
 with pytest.raises(AssertionError):prediction_spans([mention('ROLE','Java',0,4)],'SQL!','','skillspan','all_mentions')
