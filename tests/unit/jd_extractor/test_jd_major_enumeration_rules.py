"""23/11/2026: general extraction causes found while reviewing the 9 live JDs."""
import asyncio
from functools import lru_cache
from pathlib import Path

import pytest

from app.services.skill_candidate_policy import soft_skill_describes_person
from app.services.source_candidates import candidates, colon_enumeration


@lru_cache(maxsize=1)
def _extractor():
    from scripts.benchmark_extraction import taxonomy_from
    from app.services.jd_extractor import JDExtractor
    return JDExtractor(asyncio.run(taxonomy_from(Path('data/taxonomy_runtime/taxonomy_v4.3.0.json'))))


def _trees(text):
    from scripts.evaluation_integrity import text_document
    version = _extractor().extract(text_document(text), document_id='t')
    mentions = {m.id: m for m in version.mentions}
    atoms = {a.id: a for a in version.requirement_atoms}

    def tree(node):
        if node.type == 'ATOM':
            atom = atoms[node.atom_id]
            return atom.category.value + ':' + '+'.join(mentions[i].surface for i in atom.mention_ids)
        return node.type + '(' + ', '.join(tree(c) for c in node.children) + ')'
    return [tree(c.expression) for c in version.requirement_clauses]


# 1. A major's initials after a degree word; a related-field tail opens the list.
def test_major_initials_after_degree_word():
    assert _trees('Yêu cầu ứng viên\nTốt nghiệp Cao đẳng/Đại học CNTT hoặc liên quan.\n') == [
        'ALL_OF(ANY_OF(education:Cao đẳng, education:Đại học), OPEN_ANY_OF(education:CNTT))']


def test_related_field_tail_opens_whole_major_list():
    assert _trees('Yêu cầu\nSinh viên năm 3, năm 4 hoặc mới tốt nghiệp ngành Công nghệ thông tin, '
                  'Kỹ thuật phần mềm hay ngành liên quan.\n') == [
        'OPEN_ANY_OF(education:Công nghệ thông tin, education:Kỹ thuật phần mềm)']


# 2. A soft-skill word qualifying a product or a technical action.
@pytest.mark.parametrize('text,word,expected', [
    ('Experience translating business requirements into analytical solutions.', 'analytical', False),
    ('Experience utilizing AI tools in day-to-day analytical work:', 'analytical', False),
    ("SQL: You're confident with joins, aggregations", 'confident', False),
    ('Write complex SQL independently', 'independently', False),
    ('Good analytical and problem-solving skills.', 'analytical', True),
    ('Analytical mindset', 'Analytical', True),
    ('Able to work independently and in a team', 'independently', True),
    ('Learn new technologies quickly and independently', 'independently', True),
    ('Confident in public speaking', 'Confident', True),
    ('Comfortable with ambiguity', 'Comfortable', True),
])
def test_soft_skill_qualifier(text, word, expected):
    start = text.index(word)
    assert soft_skill_describes_person(text, start, start + len(word)) is expected


# 3. 'Parent: a, b, c' members; a slash inside intervening prose is not a choice.
@pytest.mark.parametrize('text,members', [
    ('Hiểu cơ bản về Large Language Model (LLM): prompt, context window, token, temperature.',
     ['prompt', 'context window', 'token', 'temperature']),
    ("SQL: You're confident with joins, aggregations, CTEs and window functions.",
     ['joins', 'aggregations', 'CTEs', 'window functions']),
    ('Có kinh nghiệm với VueJS: components, props, events, lifecycle.', ['components', 'props', 'events', 'lifecycle']),
    ('Thành thạo Python cơ bản: đọc/ghi file, gọi API, xử lý JSON, vòng lặp, hàm.',
     ['đọc/ghi file', 'gọi API', 'xử lý JSON', 'vòng lặp', 'hàm']),
    ('Kỹ năng: Java, SQL/NoSQL, Git', ['Java', 'SQL', 'NoSQL', 'Git']),
])
def test_colon_enumeration_members(text, members):
    assert [text[c.start:c.end] for c in candidates(text)] == members


def test_field_label_is_not_an_enumeration():
    assert colon_enumeration('Location: Hanoi, Vietnam') is None
    assert candidates('Location: Hanoi, Vietnam') == []
    # SkillSpan v25: a field label at the end of the head ('Experience level').
    assert candidates('Experience level: Junior Mid-Level Senior') == []


def test_prose_slash_does_not_make_named_items_alternatives():
    tree = _trees('Yêu cầu\nThành thạo Python cơ bản: đọc/ghi file, gọi API, xử lý JSON, vòng lặp, hàm.\n')[0]
    assert tree.startswith('ALL_OF(technical:Python')
    assert 'ANY_OF' not in tree


def test_rag_mechanics_anchor_the_acronym():
    tree = _trees('Yêu cầu\nBiết khái niệm RAG: chunking, embedding, vector search là gì và tại sao dùng.\n')[0]
    assert tree == 'ALL_OF(technical:RAG, technical:chunking, technical:embedding, technical:vector search)'
