from scripts.jd_extraction_delta import compare

def test_ids_are_not_semantic_changes():
    left={'mentions':[{'id':'m1','surface':'Python','entity_type':'TECHNICAL_SKILL','concept_id':'python','evidence':{'start':0,'end':6,'text':'Python'}}]}
    right={'mentions':[{**left['mentions'][0],'id':'different'}]}
    assert not any(v['removed'] or v['added'] for v in compare(left,right).values())

def test_type_and_evidence_changes_are_visible():
    left={'mentions':[{'id':'m','surface':'Python','entity_type':'TECHNICAL_SKILL','evidence':{'start':0,'end':6,'text':'Python'}}]}
    right={'mentions':[{**left['mentions'][0],'entity_type':'ROLE'}]}
    assert len(compare(left,right)['mentions']['removed'])==1
    assert len(compare(left,right)['mentions']['added'])==1
