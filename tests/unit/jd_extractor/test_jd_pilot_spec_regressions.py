"""Six frozen README pilot scenarios, not the unavailable full pilot documents.

Development regression only; not an independent evaluation set or taxonomy input.
"""


def test_jd_ba(extract):
    result = extract('Responsibilities\nTham gia xây dựng User Story và Use Case\nNice-to-have tools\nPython\nRequirements\nCó ít nhất 3 năm kinh nghiệm BA trong B2B SaaS')
    assert result.requirement_clauses[0].requiredness == 'RESPONSIBILITY'
    assert result.requirement_clauses[1].requiredness == 'PREFERRED'
    exp = result.requirement_atoms[-1].experience_constraint
    assert exp.duration.value == 3 and exp.duration.comparator == 'GTE'
    assert exp.role_mention_id and exp.industry_mention_id


def test_jd_qa(extract):
    result = extract('Requirements\ntrên 2 năm kinh nghiệm\nkhả năng truy vấn cơ sở dữ liệu\nIELTS > 5.5 preferred')
    assert result.requirement_atoms[0].experience_constraint.duration.comparator == 'GT'
    assert result.requirement_atoms[-1].numeric_constraint.comparator == 'GT'
    assert result.requirement_clauses[-1].requiredness == 'PREFERRED'
    assert not {'SQL', 'ISTQB'}.intersection(m.canonical_name for m in result.mentions)


def test_jd_fs(extract):
    result = extract('Requirements\nTOEIC 600 OR IELTS 5.5\nRedis / Kafka preferred')
    assert result.requirement_clauses[0].expression.type == 'ANY_OF'
    assert result.requirement_clauses[1].requiredness == 'PREFERRED'


def test_jd_da(extract):
    result = extract('Requirements\nPower BI OR Tableau\nSQL, R hoặc Python')
    assert result.requirement_clauses[0].expression.type == 'ANY_OF'
    assert result.requirement_clauses[1].expression.type == 'ANY_OF'
    assert not any('AMBIGUOUS' in r.message and r.mandatory for r in result.review_items)


def test_jd_be(extract):
    assert extract('Requirements\nNode.js / NestJS / hoặc công nghệ tương đương').requirement_tree.type == 'OPEN_ANY_OF'


def test_jd_fe(extract):
    result = extract('Requirements\n1–2 years')
    duration = result.requirement_atoms[0].experience_constraint.duration
    assert (duration.comparator, duration.value, duration.upper_value) == ('BETWEEN', 1, 2)

