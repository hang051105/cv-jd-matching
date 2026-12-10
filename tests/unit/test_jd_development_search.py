"""TF-IDF retrieves source evidence; scores never become extraction decisions."""
import json
import pytest
from scripts.jd_development_search import build_index,query_index

@pytest.fixture
def index(tmp_path):
    records=[{'jd_id':'it','text':'Kiến thức nền tảng công nghệ thông tin. Python SQL.'},
             {'jd_id':'finance','text':'Kinh nghiệm nghiệp vụ ngân hàng, tài chính.'},
             {'jd_id':'cooperate','text':'Strong sense of ownership; collaborate with designers.'}]
    path=tmp_path/'index';m=build_index(records,path)
    return path,records,m

def test_retrieves_source_and_never_assigns_correctness_or_scoring(index):
    path,rows,m=index;r=query_index(path,'nghiệp vụ ngân hàng',2)
    assert m['jd_count']==3 and r['hits'][0]['jd_id']=='finance'
    by_id={r['jd_id']:r['text'] for r in rows}
    for hit in r['hits']:
        e=hit['evidence'];assert e['text']==by_id[hit['jd_id']][e['start']:e['end']]
        assert hit['scoring_decision'] is None and hit['extraction_correctness'] is None

def test_empty_vocabulary_query_does_not_invent_hits(index):
    assert query_index(index[0],'zzunseentermxx')['hits']==[]

def test_rebuild_preserves_existing_artifacts(index):
    with pytest.raises(FileExistsError):build_index(index[1],index[0])

def test_corrupt_index_is_rejected(index):
    path=index[0];(path/'vocabulary.json').write_text('{}',encoding='utf8')
    with pytest.raises(ValueError,match='checksum'):query_index(path,'Python')

def test_duplicate_ids_rejected_before_writing(tmp_path):
    path=tmp_path/'bad'
    with pytest.raises(ValueError,match='unique'):build_index([{'jd_id':'a','text':'Python'},{'jd_id':'a','text':'SQL'}],path)
    assert not path.exists()
