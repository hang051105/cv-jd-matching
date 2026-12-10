"""B03: JD-N01–N07, JD-H01–H04 scope/false-positive regression targets."""
import pytest


def active_skills(result):
    active = {c.id for c in result.requirement_clauses if c.requiredness in ('REQUIRED', 'PREFERRED')}
    atoms = [a for a in result.requirement_atoms if any(e.source_parent_id in active for e in a.evidence)]
    mids = {mid for a in atoms for mid in a.mention_ids}
    return {m.surface for m in result.mentions if m.id in mids}

@pytest.mark.parametrize('text', [
    'Không cần biết Docker', 'No experience with Docker required',
    'Không yêu cầu kinh nghiệm Python', 'Docker is not required',
    'Không yêu cầu kinh nghiệm, được đào tạo', 'No experience required',
])
def test_n01_n03_n05_n07_exemptions_and_positive_control(extract, text):
    result = extract('Requirements\n'+text)
    assert not active_skills(result)
    assert result.requirement_tree is None
    assert any(r.message.startswith('REQUIREMENT_EXEMPTION:') and r.resolved for r in result.review_items)
    assert not any(r.message.startswith('AMBIGUOUS_INTERPRETATION:') for r in result.review_items)
    assert not any(a.experience_constraint for a in result.requirement_atoms)
    assert active_skills(extract('Requirements\nExperience with Docker required')) == {'Docker'}

@pytest.mark.parametrize('text,skill', [
    ('Không cần thạo Python, chỉ cần biết SQL', 'SQL'),
    ('Không yêu cầu kinh nghiệm Python, nhưng cần Docker', 'Docker'),
])
def test_n02_n06_contrast_scopes(extract, text, skill):
    result = extract('Requirements\n'+text)
    assert active_skills(result) == {skill}
    assert any(r.message.startswith('REQUIREMENT_EXEMPTION:') for r in result.review_items)


def test_n04_n06_preferred_does_not_leak(extract):
    result = extract('Requirements\nKhông yêu cầu kinh nghiệm\nBiết Python là lợi thế\nSQL required; Docker optional')
    modes = {m.surface: c.requiredness.value for c in result.requirement_clauses for a in result.requirement_atoms
        if any(e.source_parent_id == c.id for e in a.evidence) for m in result.mentions if m.id in a.mention_ids}
    assert modes == {'Python':'PREFERRED', 'SQL':'REQUIRED', 'Docker':'PREFERRED'}

@pytest.mark.parametrize('negative,positive,skill', [
    ('Go the extra mile', 'Experience with Go', 'Go'),
    ('C-level executives', 'Programming in C', 'C'),
    ('Express your ideas', 'Experience with Express framework', 'Express'),
])
def test_h01_h03_contextual_names(extract, negative, positive, skill):
    assert skill not in {m.surface for m in extract('Requirements\n'+negative).mentions}
    assert skill in {m.surface for m in extract('Requirements\n'+positive).mentions}


def test_h04_duplicate_resolved_skill_preserves_evidence(extract):
    result = extract('Requirements\nPython\nExperience with Python')
    atoms = [a for a in result.requirement_atoms if any(m.surface == 'Python' and m.id in a.mention_ids for m in result.mentions)]
    assert len(atoms) == 1
    assert len(atoms[0].evidence) == 2
