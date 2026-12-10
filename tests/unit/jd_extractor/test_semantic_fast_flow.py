import numpy as np
from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider
from app.services.semantic.suggestions import ConceptSuggestions
from app.domain.entity import EntityMention
from app.domain.document import ParsedDocument,DocumentBlock
from app.services.cv_extractor.structure import lines
from app.services.jd_extractor import JDExtractor


def test_public_index_survives_process_restart_without_private_query_disk_cache(tmp_path,monkeypatch):
    calls=[]
    class Model:
        def encode(self,texts,**kwargs):
            calls.append(list(texts));return np.array([[1.,0.] for _ in texts])
    labels=['Python','Communication']
    for query in ['private CV one','private CV two']:
        provider=SentenceTransformerProvider(cache_dir=tmp_path,offline=True)
        provider.model_revision='pinned-model'
        monkeypatch.setattr(provider,'_load_model',lambda:Model())
        assert provider.rank_many([query,query+' context'],labels,cache_key=('v1','skills')) is not None
    assert calls.count(labels)==1
    metadata=next((tmp_path/'semantic-indexes').glob('*.json')).read_text()
    assert 'private CV' not in metadata


def test_corrupt_index_is_rebuilt_not_used(tmp_path,monkeypatch):
    calls=[]
    class Model:
        def encode(self,texts,**kwargs):calls.append(list(texts));return np.ones((len(texts),2))
    def provider():
        p=SentenceTransformerProvider(cache_dir=tmp_path);p.model_revision='pinned'
        monkeypatch.setattr(p,'_load_model',lambda:Model());return p
    labels=['Python']
    provider().rank_many(['query'],labels,cache_key='v1')
    next((tmp_path/'semantic-indexes').glob('*.npy')).write_bytes(b'broken')
    provider().rank_many(['query'],labels,cache_key='v1')
    assert calls.count(labels)==2


def mention(surface):
    return EntityMention(id='m',entity_type='CAPABILITY',surface=surface,normalization_method='UNRESOLVED',
        evidence=dict(document_id='doc',text=surface,start=0,end=len(surface)))


def test_auto_concept_keeps_original_source_and_requires_clear_margin(taxonomy):
    class Provider:
        model_name='fixture';model_revision='r'
        def rank_many(self,queries,labels,**kwargs):
            return [[.98 if label=='Communication' else .1 for label in labels] for q in queries]
    m=mention('communication skills');ev=m.evidence.model_dump()
    ConceptSuggestions(taxonomy,Provider()).normalize_mentions([m])
    assert m.canonical_name=='Communication' and m.normalization_method=='SEMANTIC'
    assert m.evidence.model_dump()==ev and not m.semantic_suggestions


def test_nonsense_cannot_become_specific_technology_even_with_high_cosine(taxonomy):
    class Provider:
        model_name='fixture'
        def rank_many(self,queries,labels,**kwargs):
            assert all(q.strip()!='và' for q in queries)
            return [[.99 if label=='Python' else .1 for label in labels] for q in queries]
    garbage=mention('và');unknown=mention('NebulaForge')
    ConceptSuggestions(taxonomy,Provider()).normalize_mentions([garbage,unknown])
    assert garbage.concept_id is None and unknown.concept_id is None


def test_column_section_continues_across_page_without_sidebar_bleed():
    specs=[('Kỹ năng',1,0),('Python',1,0),('Hoạt động',1,1),('Tham gia tình nguyện',1,1),
           ('Kỹ năng ngoại ngữ',2,0),('Hỗ trợ thu gom rác',2,1)]
    chunks=[];blocks=[];offset=0
    for i,(text,page,column) in enumerate(specs):
        if i:chunks.append('\n\n');offset+=2
        blocks.append(DocumentBlock(id=str(i),text=text,start=offset,end=offset+len(text),page=page,column=column))
        chunks.append(text);offset+=len(text)
    doc=ParsedDocument(canonical_text=''.join(chunks),blocks=blocks,parsing_method='PDF_LAYOUT')
    assert next(l for l in lines(doc) if l.text=='Hỗ trợ thu gom rác').section=='PROJECTS'


def test_tester_branches_are_scoped_and_plus_is_optional(taxonomy):
    text='Candidate Requirements\nFor Manual Tester:\n- Python\nFor Automation Tester:\n- Docker is a plus.'
    r=JDExtractor(taxonomy).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id='jd')
    assert not any(c.expression.type=='AMBIGUOUS' for c in r.requirement_clauses)
    assert {c.scope for c in r.requirement_clauses}=={'manual','automation'}
    item=next(i for i in r.review_items if i.message.startswith('BRANCH_SCOPE_REQUIRED:'))
    auto=next(c for c in r.requirement_clauses if c.scope=='automation')
    assert item.details['original_requiredness'][auto.id]=='PREFERRED'
    assert all(c.requiredness=='INFORMATIONAL' for c in r.requirement_clauses)


def test_jd_tabular_label_and_value_share_one_requirement(taxonomy):
    r=JDExtractor(taxonomy).extract(ParsedDocument(canonical_text='Yêu cầu\tPython\nKỹ năng\tDocker',parsing_method='TEXT'),document_id='jd')
    assert {m.canonical_name for m in r.mentions}=={'Python','Docker'}
    assert all(c.requiredness=='REQUIRED' for c in r.requirement_clauses)


def test_pdf_key_value_table_is_read_by_row_not_by_column():
    from app.services.document_parser.types import SourceBlock
    from app.services.document_parser.reading_order import order_page_blocks
    blocks=[SourceBlock('Yêu cầu',0,1,(10,10,80,25)),SourceBlock('Kỹ năng',1,1,(10,40,80,55)),
            SourceBlock('Python',2,1,(130,10,190,25)),SourceBlock('Docker',3,1,(130,40,190,55))]
    rows=order_page_blocks(blocks,220)
    assert [b.text for b in rows.blocks]==['Yêu cầu\tPython','Kỹ năng\tDocker']


def test_strong_translation_is_not_diluted_by_long_source_context(taxonomy):
    class Provider:
        model_name='fixture';model_revision='r'
        def rank_many(self,queries,labels,**kwargs):
            return [[(.90 if i==0 else .30) if label=='Communication' else .10 for label in labels] for i,q in enumerate(queries)]
    m=mention('giao tiếp')
    ConceptSuggestions(taxonomy,Provider()).normalize_mentions([m],contexts={'m':'Long surrounding requirement text'})
    assert m.canonical_name=='Communication' and m.normalization_method=='SEMANTIC'
    assert m.detection_metadata['policy']=='AUTO_CONCEPT_V4'


def test_context_cannot_promote_a_weak_surface_translation(taxonomy):
    class Provider:
        model_name='fixture'
        def rank_many(self,queries,labels,**kwargs):
            return [[(.70 if i==0 else .99) if label=='Communication' else .1 for label in labels] for i,q in enumerate(queries)]
    m=mention('unknown phrase')
    ConceptSuggestions(taxonomy,Provider()).normalize_mentions([m],contexts={'m':'Communication'})
    assert m.concept_id is None


def test_rejected_auto_mapping_keeps_four_unique_suggestions_in_one_batch(taxonomy):
    class Provider:
        model_name='fixture';model_revision='r';calls=0
        def rank_many(self,queries,labels,**kwargs):
            self.calls+=1
            return [[.72 for _ in labels] for _ in queries]
    provider=Provider();m=mention('cụm thuật ngữ mới')
    ConceptSuggestions(taxonomy,provider).normalize_mentions([m])
    assert provider.calls==1 and m.concept_id is None
    assert len(m.semantic_suggestions)==4
    assert len({s.concept_id for s in m.semantic_suggestions})==4
    assert all(s.taxonomy_version==taxonomy.version for s in m.semantic_suggestions)


def test_context_groups_keep_unrelated_families_out_of_review_suggestions(taxonomy):
    for i,c in enumerate(taxonomy.by_id.values()):c['group']='family-a' if i%2 else 'family-b'
    class Provider:
        model_name='fixture'
        def rank_many(self,queries,labels,**kwargs):return [[.72 for _ in labels] for _ in queries]
    m=mention('cụm thuật ngữ mới')
    ConceptSuggestions(taxonomy,Provider()).normalize_mentions([m],anchor_groups={'m':{'family-a'}})
    assert m.semantic_suggestions
    assert all(taxonomy.by_id[s.concept_id]['group']=='family-a' for s in m.semantic_suggestions)


def test_credentials_can_be_suggested_but_are_never_automatically_assigned(taxonomy):
    from app.domain.entity import EntityType
    class Provider:
        model_name='fixture'
        def rank_many(self,queries,labels,**kwargs):return [[.99 for _ in labels] for _ in queries]
    m=mention('bằng cấp ngoài danh mục');m.entity_type=EntityType.DEGREE
    ConceptSuggestions(taxonomy,Provider()).normalize_mentions([m],include_typed=True)
    assert m.concept_id is None and m.semantic_suggestions
    assert all(s.entity_type=='DEGREE' for s in m.semantic_suggestions)


def test_query_embeddings_are_reused_in_ram_without_reusing_label_scores(monkeypatch):
    calls=[]
    class Model:
        def encode(self,texts,**kwargs):
            calls.append(list(texts))
            return np.array([[len(t)+1.,sum(map(ord,t))%17+1.] for t in texts])
    provider=SentenceTransformerProvider(offline=True)
    monkeypatch.setattr(provider,'_load_model',lambda:Model())
    first=provider.rank_many(['private query','other'],['Python','Java'],cache_key='one')
    second=provider.rank_many(['other','private query','private query'],['Python','Java'],cache_key='one')
    assert second==[first[1],first[0],first[0]]
    assert calls.count(['private query','other'])==1
    changed=provider.rank_many(['private query'],['Rust'],cache_key='two')
    assert len(changed[0])==1
    assert calls==[['Python','Java'],['private query','other'],['Rust']]


def test_private_query_cache_has_bounded_lru_capacity(monkeypatch):
    calls=[]
    class Model:
        def encode(self,texts,**kwargs):calls.append(list(texts));return np.ones((len(texts),2))
    provider=SentenceTransformerProvider(offline=True)
    monkeypatch.setattr(provider,'_load_model',lambda:Model())
    queries=[f'private-{i}' for i in range(513)]
    assert provider.rank_many(queries,['public label'],cache_key='index') is not None
    assert len(provider._query_embeddings)==512 and 'private-0' not in provider._query_embeddings
    provider.rank_many(['private-0'],['public label'],cache_key='index')
    assert calls[-1]==['private-0']
