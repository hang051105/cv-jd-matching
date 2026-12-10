"""Title-only normalization and bounded inventory aggregation."""

import bisect
import unicodedata

from .errors import PipelineError

DASHES = str.maketrans({char: "-" for char in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"})
MAX_EXAMPLES = 5


def normalize_title(raw):
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise PipelineError(f"Title must be a string or null, got {type(raw).__name__}")
    return " ".join(unicodedata.normalize("NFKC", raw).casefold().translate(DASHES).split())


class TitleInventory:
    def __init__(self, source_ids):
        self.source_ids = tuple(source_ids)
        self.titles = {}
        self.raw_titles = set()
        self.raw_by_source = {source: set() for source in source_ids}
        self.normalized_by_source = {source: set() for source in source_ids}
        self.source_counts = {source: {"total_rows": 0, "rows_with_title": 0, "missing_title_rows": 0} for source in source_ids}

    def add(self, record):
        source = record["source_id"]
        raw = record["title_raw"]
        normalized = record["title_normalized"]
        counts = self.source_counts[source]
        counts["total_rows"] += 1
        if not normalized:
            counts["missing_title_rows"] += 1
            return
        counts["rows_with_title"] += 1
        self.raw_titles.add(raw)
        self.raw_by_source[source].add(raw)
        self.normalized_by_source[source].add(normalized)
        if normalized not in self.titles:
            self.titles[normalized] = {"title_normalized": normalized, "total_count": 0,
                                       "source_counts": dict.fromkeys(self.source_ids, 0), "raw_title_examples": []}
        item = self.titles[normalized]
        item["total_count"] += 1
        item["source_counts"][source] += 1
        examples = item["raw_title_examples"]
        if raw not in examples:
            bisect.insort(examples, raw)
            if len(examples) > MAX_EXAMPLES:
                examples.pop()

    def ordered(self):
        return sorted(self.titles.values(), key=lambda item: (-item["total_count"], item["title_normalized"]))

    def statistics(self):
        sources = {source: {**counts, "unique_raw_titles": len(self.raw_by_source[source]),
                            "unique_normalized_titles": len(self.normalized_by_source[source])}
                   for source, counts in self.source_counts.items()}
        return {"total_source_rows": sum(s["total_rows"] for s in sources.values()),
                "rows_with_title": sum(s["rows_with_title"] for s in sources.values()),
                "missing_title_rows": sum(s["missing_title_rows"] for s in sources.values()),
                "unique_raw_titles": len(self.raw_titles), "unique_normalized_titles": len(self.titles),
                "sources": sources}
