from scripts.reviewed_extraction_benchmark import compatible,coverage

def test_relaxed_matching_requires_same_occurrence():
 text='English English'
 assert not compatible(text,(0,7),(8,15))

def test_recognized_component_in_gold_phrase():
 text='working with Selenium'
 assert compatible(text,(13,21),(0,21))

def test_overbroad_prose_not_forgiven():
 text='design across all systems'
 assert not compatible(text,(0,len(text)),(0,6))

def test_verified_system_error_kept_in_precision_denominator():
 v=coverage('Education',{(0,9)},{(0,9)},known_errors={(0,9)})
 assert v['predictions']==1 and v['supported_predictions']==0 and v['recovered_gold_regions']==0
