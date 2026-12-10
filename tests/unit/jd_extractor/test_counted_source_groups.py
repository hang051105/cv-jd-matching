"""Counts apply to source list members, not names inside their attachments."""
from app.domain.requirement import RequirementAtom
from app.services.jd_extractor.expressions import build_expression


def parse(text,names):
    ranges=[(text.index(n),text.index(n)+len(n)) for n in names]
    atoms=[RequirementAtom(id=n,category='technical',mention_ids=[n],
           evidence=[{'document_id':'source','text':n,'start':a,'end':b}])
           for n,(a,b) in zip(names,ranges)]
    return build_expression(text,atoms,ranges)


def leaves(node):
    return [node.atom_id] if node.type=='ATOM' else [a for c in node.children for a in leaves(c)]


def test_count_does_not_select_first_parenthetical_examples():
    text='At least 2 of these areas: Alpha (ToolOne, ToolTwo), Beta (ToolThree, ToolFour), Gamma, Delta'
    names=['Alpha','ToolOne','ToolTwo','Beta','ToolThree','ToolFour','Gamma','Delta']
    root=parse(text,names)
    assert root.type=='AT_LEAST_N' and root.min_count==2
    assert len(root.children)==4
    assert [set(leaves(c)) for c in root.children]==[
        {'Alpha','ToolOne','ToolTwo'},{'Beta','ToolThree','ToolFour'},{'Gamma'},{'Delta'}]
    # User approved used examples as alternative evidence of one owning field.
    assert root.children[0].type=='ANY_OF'


def test_vietnamese_count_retains_outer_scope_and_every_entity():
    text='Kinh nghiệm ít nhất 2 trong số: Alpha (One, Two), Beta, Gamma'
    names=['Alpha','One','Two','Beta','Gamma']
    root=parse(text,names)
    assert root.type=='AT_LEAST_N' and len(root.children)==3
    assert set(leaves(root))==set(names)


def test_flat_count_and_duration_keep_existing_semantics():
    assert parse('At least 2 of Python, Docker, SQL',['Python','Docker','SQL']).type=='AT_LEAST_N'
    assert parse('At least 2 years Python (Docker, SQL)',['Python','Docker','SQL']).type!='AT_LEAST_N'
