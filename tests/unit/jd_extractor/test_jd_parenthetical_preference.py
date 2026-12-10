"""Approved policy: local parenthetical advantage is a separate preference."""
import asyncio
from pathlib import Path
import pytest
from app.services.jd_extractor import JDExtractor
from scripts.benchmark_extraction import taxonomy_from
from scripts.evaluation_integrity import text_document

@pytest.fixture(scope='module')
def engine():return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.2.11.json'))))
def run(engine,text,context='REQUIREMENTS'):
 r=engine.extract(text_document(text),document_id='pref-policy',input_context=context)
 assert all(text[m.evidence.start:m.evidence.end]==m.surface for m in r.mentions)
 return r

def modes(r):
 mm={m.id:m for m in r.mentions};am={a.id:a for a in r.requirement_atoms};out={}
 def leaf(n):return [n.atom_id] if n.type=='ATOM' else [x for c in n.children for x in leaf(c)]
 for c in r.requirement_clauses:
  for aid in leaf(c.expression):
   for mid in am[aid].mention_ids:out.setdefault(mm[mid].surface,set()).add(c.requiredness.value)
 return out

@pytest.mark.parametrize('text',[
 'Thành thạo TypeScript, HTML, CSS (hoặc TailwindCSS là một lợi thế).',
 'Thành thạo TypeScript, HTML, CSS (TailwindCSS là một lợi thế).',
 'Proficient in TypeScript, HTML, CSS (or TailwindCSS is a plus).',
 'Thành thạo Node.js, C#, C++ (hoặc Docker là một lợi thế).',
])
def test_preference_never_downgrades_required_outer_objects(engine,text):
 r=run(engine,text);m=modes(r)
 required={'Node.js','C#','C++'} if 'Node.js' in text else {'TypeScript','HTML','CSS'}
 preferred='Docker' if 'Docker' in text else 'TailwindCSS'
 assert all(m[n]=={'REQUIRED'} for n in required)
 assert m[preferred]=={'PREFERRED'}
 assert len(r.requirement_atoms)==4
 assert not any(i.mandatory and not i.resolved and not i.message.startswith('RECRUITER_CONFIRMATION_REQUIRED:') for i in r.review_items)
 assert all(c.expression.type!='AMBIGUOUS' for c in r.requirement_clauses)


def test_approved_pattern_recovers_auto_paragraph_without_confirmation(engine):
 text='Có ít nhất 2 năm kinh nghiệm với ReactJS.\nThành thạo TypeScript, HTML, CSS (hoặc TailwindCSS là một lợi thế).\nCó kinh nghiệm với RESTful API.'
 r=run(engine,text,'AUTO');m=modes(r)
 assert all(m[n]=={'REQUIRED'} for n in ['TypeScript','HTML','CSS'])
 assert m['TailwindCSS']=={'PREFERRED'}


def test_true_or_without_preference_remains_an_alternative(engine):
 r=run(engine,'Thành thạo CSS hoặc TailwindCSS.')
 assert r.requirement_clauses[0].expression.type=='ANY_OF'
 assert set(modes(r))=={'CSS','TailwindCSS'}
 assert all(x=={'REQUIRED'} for x in modes(r).values())


def test_unknown_preferred_object_is_preserved_for_normalization(engine):
 r=run(engine,'Thành thạo CSS (hoặc SomeNewFramework là một lợi thế).')
 assert modes(r)['CSS']=={'REQUIRED'} and modes(r)['SomeNewFramework']=={'PREFERRED'}
 assert any(m.surface=='SomeNewFramework' and m.concept_id is None for m in r.mentions)


def test_benefit_never_opens_requirements(engine):
 r=run(engine,'Benefits\nThành thạo CSS (hoặc TailwindCSS là một lợi thế).','AUTO')
 assert all(c.requiredness not in ('REQUIRED','PREFERRED') for c in r.requirement_clauses)


def test_parenthetical_or_without_advantage_remains_required(engine):
 r=run(engine,'Thành thạo CSS (hoặc TailwindCSS).')
 assert all(x=={'REQUIRED'} for x in modes(r).values())
 assert not any(c.requiredness=='PREFERRED' for c in r.requirement_clauses)


def test_whole_predicate_advantage_does_not_create_a_second_criterion(engine):
 r=run(engine,'Thành thạo CSS (là một lợi thế).')
 assert modes(r)['CSS']=={'PREFERRED'}
 assert len(r.requirement_atoms)==1
