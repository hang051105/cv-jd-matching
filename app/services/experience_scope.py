"""Structural experience scopes, independent of wording, taxonomy aliases and CVs."""
from itertools import product


def leaf_ids(node):
    return [node.atom_id] if node.type == 'ATOM' else [i for c in node.children for i in leaf_ids(c)]


def industry_groups(node, atoms, mentions):
    """Return AND-of-OR mention groups only for a pure industry expression."""
    if node.type == 'ATOM':
        atom = atoms.get(node.atom_id)
        if not atom or atom.experience_constraint or not atom.mention_ids:
            return None
        if not all(mentions[i].entity_type == 'INDUSTRY' for i in atom.mention_ids):
            return None
        return [[i] for i in atom.mention_ids]
    if not node.children or node.type not in ('ALL_OF', 'ANY_OF', 'OPEN_ANY_OF'):
        return None
    parts = [industry_groups(c, atoms, mentions) for c in node.children]
    if any(p is None for p in parts):
        return None
    if node.type == 'ALL_OF':
        return [g for p in parts for g in p]
    size = 1
    for p in parts:
        size *= len(p)
    if size > 64:
        raise ValueError('Experience industry scope is too complex')
    return [sorted({i for g in combination for i in g}) for combination in product(*parts)]


def mixed_experience_choice(node, atoms, mentions):
    """A duration cannot be an alternative to a bare role/industry qualifier.

    Complete branches (3 years in A OR 5 years in B) remain valid alternatives.
    """
    if node.type not in ('ANY_OF', 'OPEN_ANY_OF'):
        return False
    def kind(child):
        rows = [atoms[i] for i in leaf_ids(child) if i in atoms]
        if rows and all(a.experience_constraint for a in rows):
            return 'duration'
        if rows and all(not a.experience_constraint and a.mention_ids and
                all(mentions[i].entity_type in ('ROLE', 'INDUSTRY') for i in a.mention_ids) for a in rows):
            return 'scope'
        return 'other'
    kinds = {kind(c) for c in node.children}
    return 'duration' in kinds and 'scope' in kinds
