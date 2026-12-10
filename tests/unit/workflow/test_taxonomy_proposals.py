import asyncio
from types import SimpleNamespace

import pytest

from app.core.exceptions import WorkflowError
from app.schemas.taxonomy_admin import ProposalReview, ConceptEdit
from app.services.workflow.access import Actor
from app.services.workflow.taxonomy_proposals import TaxonomyProposalService
from tests.unit.repositories.test_taxonomy_admin_lifecycle import setup
from tests.unit.repositories.test_taxonomy_release_repository import Collection


def test_review_is_admin_only_and_changes_draft_not_published_taxonomy():
    async def run():
        repo = await setup()
        inbox = Collection()
        repo.database['taxonomy_proposals'] = inbox
        service = TaxonomyProposalService(repo.database, repo)
        admin = Actor('a' * 24, 'ADMIN', None)
        recruiter = Actor('b' * 24, 'RECRUITER', 'c' * 24)
        await inbox.insert_one({'_id': 'new', 'term': 'Zig', 'status': 'PENDING'})
        payload = ProposalReview(action='ACCEPT', version='1.1.0',
            concept=ConceptEdit(entity_type='TECHNICAL_SKILL', canonical='Zig'))
        with pytest.raises(WorkflowError):
            await service.review(recruiter, 'new', payload)
        with pytest.raises(WorkflowError):
            await service.listing(recruiter)
        with pytest.raises(WorkflowError):
            await service.review(admin, 'new', payload)
        assert (await inbox.find_one({'_id': 'new'}))['status'] == 'PENDING'
        await repo.clone('1.1.0', '1.0.0', admin.id, 'Review JD proposals')
        result = await service.review(admin, 'new', payload)
        assert result['status'] == 'STAGED'
        assert any(c['canonical'] == 'Zig' for c in await repo.snapshot('1.1.0'))
        assert not any(c['canonical'] == 'Zig' for c in await repo.snapshot('1.0.0'))
        assert (await repo.get_version('1.1.0'))['status'] == 'DRAFT'
        with pytest.raises(WorkflowError):
            await service.review(admin, 'new', payload)
        await inbox.insert_one({'_id': 'alias', 'term': 'Python programming', 'status': 'PENDING'})
        target = (await repo.snapshot('1.0.0'))[0]['concept_id']
        await service.review(admin, 'alias', ProposalReview(action='ACCEPT', version='1.1.0', target_concept_id=target))
        assert 'Python programming' in next(c for c in await repo.snapshot('1.1.0') if c['concept_id'] == target)['aliases']
        await inbox.insert_one({'_id': 'reject', 'term': 'unclear', 'status': 'PENDING'})
        assert (await service.review(admin, 'reject', ProposalReview(action='REJECT')))['status'] == 'REJECTED'
    asyncio.run(run())


def test_case_only_alias_is_not_a_second_name():
    payload = ConceptEdit(entity_type='SOFT_SKILL', canonical='Chia sẻ kiến thức',
        aliases=['chia sẻ kiến thức', 'Knowledge sharing', 'KNOWLEDGE SHARING'])
    assert payload.aliases == ['Knowledge sharing']


def test_shared_jd_cv_queue_preserves_sources_and_deduplicates_replays():
    from app.domain.entity import EntityType
    from app.domain.evidence import Evidence
    class Inbox:
        def __init__(self): self.rows={}
        async def update_one(self,query,update,upsert=False):
            row=self.rows.setdefault(query['_id'],dict(update.get('$setOnInsert',{})))
            row.update(update.get('$set',{}))
            for key,value in update.get('$addToSet',{}).items():
                items=row.setdefault(key,[])
                if value not in items:items.append(value)
    async def run():
        inbox=Inbox();service=TaxonomyProposalService({'taxonomy_proposals':inbox},None)
        def mention(surface,doc):
            ev=Evidence(document_id=doc,text=surface,start=0,end=len(surface),section='SKILLS',page=2)
            return SimpleNamespace(surface=surface,concept_id=None,entity_type=EntityType.CAPABILITY,evidence=ev,assertion='STATED')
        jm=mention('kỹ năng điều phối','jd');cm=mention('kĩ năng điều phối','cv')
        version=SimpleNamespace(mentions=[jm],requirement_clauses=[SimpleNamespace(requiredness='REQUIRED',evidence=[jm.evidence])],job_id='a'*24,version_number=1,source_document_id='jd')
        cv=SimpleNamespace(mentions=[cm],document_id='cv',candidate_id='b'*24)
        await service.collect(version);await service.collect_cv(cv);await service.collect_cv(cv)
        assert len(inbox.rows)==1
        row=next(iter(inbox.rows.values()))
        assert row['status']=='PENDING'
        assert len(row['sources'])==2
        assert {s['source_type'] for s in row['sources']}=={'JD','CV'}
        assert {s['document_id'] for s in row['sources']}=={'jd','cv'}
        assert row['sources'][1]['text']=='kĩ năng điều phối'
        assert row['sources'][1]['page']==2
    asyncio.run(run())


def test_removed_needs_fix_action_is_rejected():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ProposalReview(action='NEEDS_FIX')


def test_recruiter_selection_keeps_original_term_and_whole_clause():
    from app.domain.entity import EntityType
    from app.domain.evidence import Evidence
    from app.services.workflow.taxonomy_proposals import candidates
    text = 'Experience with a learning management system such as LMS.'
    ev = Evidence(document_id='doc', text=text, start=0, end=len(text), section='requirements')
    start=text.index('LMS')
    mention=SimpleNamespace(surface='LMS', entity_type=EntityType.TECHNICAL_SKILL,
        concept_id='skill_lms', canonical_name='Learning Management System', normalization_method='RECRUITER_SELECTED',
        evidence=Evidence(document_id='doc',text='LMS',start=start,end=start+3,section='requirements'))
    version=SimpleNamespace(mentions=[mention],requirement_clauses=[SimpleNamespace(requiredness='REQUIRED',evidence=[ev])])
    items=list(candidates(version))
    assert len(items)==1
    assert items[0][0]=='LMS'
    assert items[0][2][0].text==text


def test_short_update_codes_accept_typing_variations_and_keep_old_tokens():
    from app.services.applications.capabilities import issue, issue_update_code, valid
    token, hashed=issue_update_code()
    assert len(token)==14 and len(token.split('-'))==3
    assert all(len(part)==4 for part in token.split('-'))
    assert valid(token.lower().replace('-', ' '),hashed)
    assert valid(token.replace('-', ''),hashed)
    assert not valid('2222-2222-2222' if token!='2222-2222-2222' else '3333-3333-3333',hashed)
    old,old_hash=issue()
    assert valid(old,old_hash)
    assert not valid(old+'x',old_hash)


def test_sources_are_sentences_and_same_jd_versions_are_collapsed():
    from app.services.workflow.proposal_evidence import source_sentence, unique_sources
    text='Mô tả công việc. Xây dựng hệ thống. Kỹ năng phân tích phản biện, tư duy logic tốt. Ngoại ngữ tốt.'
    a=text.index('phản biện')
    context=source_sentence(text,0,len(text),'phản biện')
    assert context=='Kỹ năng phân tích phản biện, tư duy logic tốt.'
    assert source_sentence(text,a,a+len('phản biện'),'phản biện')==context
    sources=[{'source_type':'JD','job_id':'job1','document_id':f'doc{i}','version_number':i,'context':context,'selected_concept_id':'critical'} for i in (1,2,3)]
    result=unique_sources(sources)
    assert len(result)==1
    assert result[0]['version_numbers']==[3,2,1]
    assert len(unique_sources(sources+[dict(sources[0],job_id='job2')]))==2


def test_narratives_produce_literal_terms_without_action_fragments():
    from app.services.workflow.proposal_evidence import compact_candidates
    text='Triển khai inference real-time trên server bằng TensorRT và ONNX, giúp'
    assert {text[a:b] for a,b in compact_candidates(text)}=={'TensorRT','ONNX'}
    text='Tham gia quy trình CI/CD với GitHub Actions, viết unit test bằng Jest'
    assert {text[a:b] for a,b in compact_candidates(text)}=={'CI/CD','GitHub Actions','Jest'}
    assert compact_candidates('Viết báo cáo kỹ thuật định kỳ, trình bày kết quả thử nghiệm và đề xuất')==[]


def test_approval_can_create_relations_and_group_in_one_draft_write():
    async def run():
        repo=await setup(); inbox=Collection(); repo.database['taxonomy_proposals']=inbox
        service=TaxonomyProposalService(repo.database,repo)
        admin=Actor('a'*24,'ADMIN',None)
        await repo.clone('1.1.0','1.0.0',admin.id,'')
        target=(await repo.snapshot('1.0.0'))[0]['concept_id']
        await inbox.insert_one({'_id':'newrel','term':'New tool','status':'PENDING'})
        payload=ProposalReview(action='ACCEPT',version='1.1.0',concept=ConceptEdit(entity_type='TECHNICAL_SKILL',canonical='New tool',group='Programming',relations=[{'type':'RELATED_TO','target_concept_id':target}]))
        result=await service.review(admin,'newrel',payload)
        row=next(c for c in await repo.snapshot('1.1.0') if c['concept_id']==result['concept_id'])
        assert row['group']=='Programming'
        assert row['relations']==[{'type':'RELATED_TO','target_concept_id':target}]
        assert len(await repo.snapshot('1.0.0'))==1
    asyncio.run(run())


def test_cv_collector_skips_known_names_and_retains_exact_unknown_spans():
    from app.domain.entity import EntityType
    class Inbox:
        def __init__(self): self.rows={}
        async def update_one(self,query,update,upsert=False):
            row=self.rows.setdefault(query['_id'],dict(update.get('$setOnInsert',{})))
            row.update(update.get('$set',{}))
            for key,value in update.get('$addToSet',{}).items():
                values=row.setdefault(key,[])
                if value not in values: values.append(value)
    async def run():
        inbox=Inbox(); service=TaxonomyProposalService({'taxonomy_proposals':inbox},None)
        text='Triển khai inference real-time trên server bằng TensorRT và ONNX, giúp xử lý nhanh.'
        ev=SimpleNamespace(text=text,start=0,end=len(text),section='PROJECTS',page=1)
        m=SimpleNamespace(surface=text,concept_id=None,assertion='USED',entity_type=EntityType.CAPABILITY,evidence=ev)
        extraction=SimpleNamespace(mentions=[m],document_id='doc',candidate_id='candidate')
        await service.collect_cv(extraction,SimpleNamespace(canonical_text=text),known_term_names={'onnx'})
        assert len(inbox.rows)==1
        row=next(iter(inbox.rows.values()))
        assert row['term']=='TensorRT'
        assert row['suggested_entity_type']=='TECHNICAL_SKILL'
        source=row['sources'][0]
        assert text[source['start']:source['end']]=='TensorRT'
        assert source['context']==text
    asyncio.run(run())



def test_jd_missing_terms_are_persisted_and_known_aliases_are_not_duplicated():
    from app.domain.entity import EntityType
    from app.domain.evidence import Evidence
    class Inbox:
        def __init__(self):self.rows={}
        async def update_one(self,query,update,upsert=False):
            row=self.rows.setdefault(query['_id'],dict(update.get('$setOnInsert',{})))
            row.update(update.get('$set',{}))
            for key,value in update.get('$addToSet',{}).items():
                values=row.setdefault(key,[])
                if value not in values:values.append(value)
    class Taxonomy:
        async def snapshot(self,version):
            assert version=='pinned-release'
            return [dict(entity_type='TECHNICAL_SKILL',canonical='Unit Testing',aliases=['unit test'])]
    async def run():
        inbox=Inbox();service=TaxonomyProposalService({'taxonomy_proposals':inbox},Taxonomy())
        text='Tools: NebulaProbe, unit test'
        ev=Evidence(document_id='jd',text=text,start=0,end=len(text),section='requirements')
        mentions=[]
        for term in ['NebulaProbe','unit test']:
            a=text.index(term)
            mentions.append(SimpleNamespace(surface=term,concept_id=None,entity_type=EntityType.TECHNICAL_SKILL,
                evidence=Evidence(document_id='jd',text=term,start=a,end=a+len(term),section='requirements')))
        version=SimpleNamespace(mentions=mentions,requirement_clauses=[SimpleNamespace(requiredness='REQUIRED',evidence=[ev])],
            taxonomy_version='pinned-release',job_id='a'*24,version_number=1,source_document_id='jd')
        await service.collect(version);await service.collect(version)
        assert len(inbox.rows)==1
        row=next(iter(inbox.rows.values()))
        assert row['term']=='NebulaProbe' and row['status']=='PENDING'
        assert len(row['sources'])==1
        source=row['sources'][0]
        assert text[source['start']:source['end']]=='NebulaProbe'
    asyncio.run(run())


@pytest.mark.parametrize('term', ['2 năm lập trình web', '2-3 năm ở vị trí tương đương',
    '… là một lợi thế', '1 ngôn ngữ lập trình Nơi làm việc', 'building scalable', 'phát triển trò chơi Có khả năng làm'])
def test_vocabulary_inbox_rejects_quantities_modality_and_sentence_fragments(term):
    from app.services.workflow.proposal_evidence import atomic_term
    assert not atomic_term(term)


@pytest.mark.parametrize('term', ['3D web', 'Auth.js', 'A2A', 'Unit Testing', 'phân tích yêu cầu'])
def test_vocabulary_inbox_retains_identifiers_and_nontechnical_capabilities(term):
    from app.services.workflow.proposal_evidence import atomic_term
    assert atomic_term(term)
