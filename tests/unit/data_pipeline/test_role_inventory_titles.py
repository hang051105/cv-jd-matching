import pytest

from data_pipeline.role_titles import TitleInventory, normalize_title


@pytest.mark.parametrize("raw,expected", [
    ("  ＢＡＣＫＥＮＤ\tDeveloper\n", "backend developer"),
    ("Senior BACK–END Developer", "senior back-end developer"),
    ("Lập trình viên FRONT—END", "lập trình viên front-end"),
    ("C++ C# .NET Node.js ASP.NET QA/QC CI/CD", "c++ c# .net node.js asp.net qa/qc ci/cd"),
    ("Straße Developer", "strasse developer"), (None, None), (" \t\r\n", "")])
def test_title_normalization(raw, expected):
    assert normalize_title(raw) == expected


def test_seniority_is_not_removed():
    titles = [normalize_title(raw) for raw in ("Junior Backend Developer", "Senior Backend Developer", "Backend Developer")]
    assert len(set(titles)) == 3
    for term in ("intern", "internship", "fresher", "junior", "middle", "mid", "senior", "lead", "principal", "manager", "head"):
        assert normalize_title(term + " Developer").startswith(term + " ")


def test_inventory_counts_examples_and_order_are_deterministic():
    sources = ["vietjobs", "it_job_posting", "tinix"]
    records = [{"source_id": source, "title_raw": raw, "title_normalized": normalize_title(raw)}
               for source, raw in [("vietjobs", "Backend Developer"), ("tinix", "BACKEND DEVELOPER"),
                                   ("it_job_posting", "Backend Developer"), ("tinix", None),
                                   ("vietjobs", "Frontend Developer")]]
    first, second = TitleInventory(sources), TitleInventory(sources)
    for record in records:
        first.add(record)
    for record in reversed(records):
        second.add(record)
    assert first.ordered() == second.ordered()
    assert first.ordered()[0] == {"title_normalized": "backend developer", "total_count": 3,
                                  "source_counts": dict.fromkeys(sources, 1),
                                  "raw_title_examples": ["BACKEND DEVELOPER", "Backend Developer"]}
    assert first.statistics()["missing_title_rows"] == 1
    assert first.statistics()["total_source_rows"] == 5
    assert first.statistics()["unique_raw_titles"] == 3


def test_raw_examples_are_distinct_bounded_and_not_input_order_dependent():
    values = [" " * n + "Backend" for n in range(10)]
    inventories = []
    for sequence in (values, list(reversed(values))):
        inventory = TitleInventory(["tinix"])
        for raw in sequence * 2:
            inventory.add({"source_id": "tinix", "title_raw": raw, "title_normalized": normalize_title(raw)})
        inventories.append(inventory.ordered())
    assert inventories[0] == inventories[1]
    assert inventories[0][0]["raw_title_examples"] == sorted(values)[:5]
