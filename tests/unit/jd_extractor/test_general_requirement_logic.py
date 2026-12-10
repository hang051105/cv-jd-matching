"""Syntax invariants over interchangeable names; not a BA/FULLSTACK patch."""
import itertools
import pytest
from app.domain.document import ParsedDocument
from app.domain.requirement import RequirementAtom
from app.services.jd_extractor import JDExtractor
from app.services.jd_extractor.constraints import qualifier
from app.services.jd_extractor.expressions import build_expression
from app.services.document_parser import DocumentParserService
from app.services.semantic.suggestions import ConceptSuggestions
from app.domain.entity import EntityMention


def nodes(node):
    return [node, *[n for c in node.children for n in nodes(c)]]


def expression(text, terms):
    ranges = [(text.index(t), text.index(t)+len(t)) for t in terms]
    atoms = [RequirementAtom(id=f'a{i}', category='technical', mention_ids=[f'm{i}'],
        qualifier=qualifier(text, a, 'TECHNICAL_SKILL', b, t),
        evidence=[dict(document_id='doc', text=t, start=a, end=b)])
        for i, ((a,b),t) in enumerate(zip(ranges,terms))]
    return build_expression(text, atoms, ranges)


@pytest.mark.parametrize('terms', list(itertools.permutations(['Python','Docker','SQL'])))
@pytest.mark.parametrize('shape', [
    '{a}, {b} hoặc các công cụ {c} tương đương',
    '{a}/{b} hoặc công nghệ {c} tương đương',
    '{a}, {b} or other tools {c} equivalent',
    '{a}/{b}/{c} hoặc các nền tảng tương đương',
    '{a}, {b}, {c} or equivalent tools',
])
def test_equivalent_suffix_opens_entire_coordinated_list(terms, shape):
    source = shape.format(a=terms[0],b=terms[1],c=terms[2])
    root = expression(source, terms)
    assert root.type == 'OPEN_ANY_OF'
    assert [n.atom_id for n in root.children] == ['a0','a1','a2']
    assert root.source_text == source


@pytest.mark.parametrize('source', [
    'Python và Docker hoặc tương đương',
    'Python and Docker or equivalent',
    'Python, Docker (or equivalent), SQL',
    'Python (Docker hoặc tương đương), SQL',
])
def test_local_equivalence_never_opens_independent_peers(source):
    terms = [t for t in ['Python','Docker','SQL'] if t in source]
    root = expression(source,terms)
    opened = [n for n in nodes(root) if n.type == 'OPEN_ANY_OF']
    assert opened
    for group in opened:
        assert {n.atom_id for n in nodes(group) if n.type == 'ATOM'} == {'a1'}
    assert {n.atom_id for n in nodes(root) if n.type == 'ATOM'} == {f'a{i}' for i in range(len(terms))}


@pytest.mark.parametrize('source', [
    'Git và Python/Docker hoặc các công cụ tương đương',
    'Git and Python, Docker or equivalent',
])
def test_open_sublist_retains_outer_mandatory_condition(source):
    root = expression(source, ['Git','Python','Docker'])
    assert root.type == 'ALL_OF'
    assert root.children[0].atom_id == 'a0'
    assert root.children[1].type == 'OPEN_ANY_OF'
    assert [c.atom_id for c in root.children[1].children] == ['a1','a2']


@pytest.mark.parametrize('separator', ['\n', '; ', '.\n', '\n- '])
@pytest.mark.parametrize('capability', [
    'có tư duy xử lý và tổ chức dữ liệu',
    'Có khả năng thiết kế và tối ưu quy trình nghiệp vụ',
    'Ability to design and automate internal business processes',
])
def test_independent_predicate_survives_text_parser_paragraph_wrapping(taxonomy,separator,capability):
    source = 'Yêu cầu\nSử dụng Python/Docker'+separator+capability+'.'
    doc = DocumentParserService().parse_text(source).document
    result = JDExtractor(taxonomy).extract(doc,document_id='doc')
    assert len([c for c in result.requirement_clauses if c.requiredness=='REQUIRED']) >= 2
    owned = [m for m in result.mentions if m.entity_type=='CAPABILITY']
    assert owned and any(('xử lý và tổ chức dữ liệu' in m.surface or 'thiết kế và tối ưu' in m.surface or 'design and automate' in m.surface) for m in owned)
    assert all(doc.canonical_text[m.evidence.start:m.evidence.end] == m.surface for m in result.mentions)


@pytest.mark.parametrize('source', ['Yêu cầu\nSử dụng\nPython và Docker', 'Yêu cầu\nPython,\nDocker và SQL'])
def test_genuine_wrapped_requirement_remains_one_clause(taxonomy,source):
    doc = DocumentParserService().parse_text(source).document
    result = JDExtractor(taxonomy).extract(doc,document_id='doc')
    assert len(result.requirement_clauses)==1
    assert {'Python','Docker'} <= {m.surface for m in result.mentions}


class Provider:
    model_name='fixture';model_revision='fixture-v1'
    def __init__(self): self.calls=[]
    def rank_many(self,queries,labels,**kw):
        self.calls.append(list(queries))
        return [[.99 if label=='Communication' else .1 for label in labels] for q in queries]


@pytest.mark.parametrize('surface', ['logic hệ thống', 'tư duy xử lý và tổ chức dữ liệu',
    'biến yêu cầu nghiệp vụ thành giải pháp và công cụ có thể sử dụng thực tế'])
def test_owned_compound_has_suggestions_without_semantic_retyping(taxonomy,surface):
    m=EntityMention(id='m',entity_type='CAPABILITY',surface=surface,normalization_method='UNRESOLVED',
        evidence=dict(document_id='doc',text=surface,start=0,end=len(surface)),detection_reasons=['CAPABILITY_OWNER'])
    provider=Provider();ConceptSuggestions(taxonomy,provider).normalize_mentions([m],preserve_source=True)
    assert len(provider.calls)==1
    assert m.concept_id is None and m.entity_type=='CAPABILITY' and m.surface==surface
    assert m.semantic_suggestions and m.semantic_suggestions[0].canonical=='Communication'


def test_unexplained_source_gets_batched_suggestions_without_entering_tree(taxonomy):
    source='Yêu cầu\nMột điều kiện đặc thù chưa phân loại'
    provider=Provider()
    result=JDExtractor(taxonomy,semantic=provider).extract(ParsedDocument(canonical_text=source,parsing_method='TEXT'),document_id='doc')
    reviews=[r for r in result.review_items if r.message.startswith('UNEXPLAINED_SPAN:')]
    assert any(r.details.get('suggestions') for r in reviews)
    assert not result.requirement_atoms
    assert all(source[r.details['evidence']['start']:r.details['evidence']['end']]==r.details['evidence']['text'] for r in reviews)


@pytest.mark.parametrize('heading', ['Ưu tiên ứng viên có kiến thức sau:', 'Preferred skills include the following:'])
def test_preferred_list_context_is_inherited_until_next_heading(taxonomy,heading):
    source='Yêu cầu\nPython\n'+heading+'\nDocker\nSQL\nBắt buộc\nGit'
    result=JDExtractor(taxonomy).extract(DocumentParserService().parse_text(source).document,document_id='doc')
    modes={m.surface:c.requiredness for c in result.requirement_clauses for m in result.mentions
        if any(e.start<=m.evidence.start<m.evidence.end<=e.end for e in c.evidence)}
    assert modes['Python']=='REQUIRED' and modes['Docker']=='PREFERRED' and modes['SQL']=='PREFERRED' and modes['Git']=='REQUIRED'


@pytest.mark.parametrize('unit,amount', [('năm',3),('tháng',18),('years',5),('months',24)])
def test_duration_stays_mandatory_outside_domain_choices(taxonomy,unit,amount):
    source=f'Yêu cầu\nTừ {amount} {unit} kinh nghiệm trong ngành Tài chính hoặc Giáo dục, Tài chính.'
    doc=DocumentParserService().parse_text(source).document
    result=JDExtractor(taxonomy).extract(doc,document_id='doc')
    durations=[a for a in result.requirement_atoms if a.experience_constraint]
    assert len(durations)==1 and durations[0].experience_constraint.duration.value==amount
    root=result.requirement_tree
    assert root.type=='ALL_OF'
    assert any(c.type=='ATOM' and c.atom_id==durations[0].id for c in root.children)
    domain_ids=[a.mention_ids[0] for a in result.requirement_atoms if a.category=='experience' and not a.experience_constraint]
    names=[next(m.canonical_name for m in result.mentions if m.id==mid) for mid in domain_ids]
    assert len(names)==len(set(names))


@pytest.mark.parametrize('prefix', ['', 'Sử dụng ', 'Có khả năng sử dụng ', 'Knowledge of '])
@pytest.mark.parametrize('body', [
    'Python, Docker hoặc các công cụ SQL tương đương',
    'Python/Docker hoặc công nghệ SQL tương đương',
    'Python, Docker or other tools SQL equivalent',
    'Python/Docker/SQL hoặc các nền tảng tương đương',
    'Python, Docker, SQL or equivalent tools',
])
def test_list_scope_end_to_end_is_independent_of_ability_prefix(taxonomy,prefix,body):
    source='Yêu cầu\n'+prefix+body
    doc=DocumentParserService().parse_text(source).document
    result=JDExtractor(taxonomy).extract(doc,document_id='doc')
    assert result.requirement_tree.type=='OPEN_ANY_OF'
    assert len(result.requirement_tree.children)==3
    used={n.atom_id for n in nodes(result.requirement_tree) if n.type=='ATOM'}
    mids={mid for a in result.requirement_atoms if a.id in used for mid in a.mention_ids}
    assert {m.surface for m in result.mentions if m.id in mids}=={'Python','Docker','SQL'}


@pytest.mark.parametrize('size', range(2,7))
@pytest.mark.parametrize('separator', ['/', ', '])
def test_open_list_accepts_arbitrary_length_and_unseen_identifiers(size,separator):
    terms=[f'UnknownSystem{i}' for i in range(size)]
    source=separator.join(terms)+' or other equivalent tools'
    root=expression(source,terms)
    assert root.type=='OPEN_ANY_OF' and len(root.children)==size


def test_optional_semantic_failure_preserves_source_requirements(taxonomy):
    class BrokenProvider:
        model_name='fixture'
        def rank_many(self,*args,**kwargs):raise RuntimeError('model unavailable')
    source='Yêu cầu\nCó khả năng thiết kế và tối ưu quy trình nghiệp vụ.'
    result=JDExtractor(taxonomy,semantic=BrokenProvider()).extract(
        DocumentParserService().parse_text(source).document,document_id='doc')
    assert result.requirement_atoms and result.requirement_tree
    assert any(m.surface=='thiết kế và tối ưu quy trình nghiệp vụ' for m in result.mentions)
    assert any(i.message.startswith('SEMANTIC_UNAVAILABLE:') for i in result.review_items)



def test_neighbour_tool_family_cannot_hide_owned_capability_suggestion(taxonomy):
    for concept in taxonomy.by_id.values():
        concept['group']='neighbour' if concept['canonical']=='Python' else 'own-meaning'
    class FamilyProvider:
        model_name='fixture'
        def rank_many(self,queries,labels,**kw):
            return [[.99 if label=='Communication' else .60 if label=='Python' else .1 for label in labels] for q in queries]
    text='tư duy điều phối hệ thống'
    m=EntityMention(id='m',entity_type='CAPABILITY',surface=text,normalization_method='UNRESOLVED',
        evidence=dict(document_id='doc',text=text,start=0,end=len(text)),detection_reasons=['CAPABILITY_OWNER'])
    ConceptSuggestions(taxonomy,FamilyProvider()).normalize_mentions([m],anchor_groups={'m':{'neighbour'}},preserve_source=True)
    assert m.concept_id is None
    assert m.semantic_suggestions[0].canonical=='Communication'
