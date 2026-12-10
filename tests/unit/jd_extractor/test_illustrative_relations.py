"""Explicit examples are evidence, not independently mandatory criteria."""


def test_known_head_keeps_examples_without_scoring_them_individually(extract):
    jd=extract('Requirements:\nCloud Computing such as AWS or GCP.')
    head=next(m for m in jd.mentions if m.surface=='Cloud Computing')
    assert {'Cloud Computing','AWS','GCP'}<={m.surface for m in jd.mentions}
    assert len(jd.requirement_atoms)==1
    assert jd.requirement_atoms[0].mention_ids==[head.id]
    assert jd.requirement_clauses[0].expression.type=='ATOM'


def test_explicit_choice_still_uses_named_alternatives(extract):
    jd=extract('Requirements:\nAt least one of Cloud Computing such as AWS or GCP.')
    by_id={m.id:m.surface for m in jd.mentions}
    assert {by_id[mid] for a in jd.requirement_atoms for mid in a.mention_ids}=={'AWS','GCP'}
    assert jd.requirement_clauses[0].expression.type=='ANY_OF'


def test_without_example_cue_unknown_sibling_remains_requirement(extract):
    jd=extract('Requirements:\nPython and AlienTool.')
    m=next(m for m in jd.mentions if m.surface=='AlienTool')
    assert any(m.id in a.mention_ids for a in jd.requirement_atoms)


def test_unknown_head_is_not_silently_substituted_by_its_examples(extract):
    jd=extract('Requirements:\nNebulaOps such as Python or Docker.')
    assert not any('ILLUSTRATIVE_ARGUMENT' in m.detection_reasons for m in jd.mentions)


def test_independent_predicate_after_examples_is_not_discarded(extract):
    jd=extract('Requirements:\nCloud Computing such as AWS or GCP and experience with SQL.')
    sql=next(m for m in jd.mentions if m.surface=='SQL')
    assert any(sql.id in a.mention_ids for a in jd.requirement_atoms)
