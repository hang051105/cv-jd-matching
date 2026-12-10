"""Deterministic geometry-only MVP: gutter columns separated by spanning bands."""

from dataclasses import dataclass, replace
from math import isfinite

from .constants import ParserWarning
from .types import SourceBlock


@dataclass(frozen=True)
class PageOrder:
    blocks: tuple[SourceBlock, ...]
    column_count: int
    warnings: tuple[str, ...] = ()


def _vertical_key(block: SourceBlock):
    x0, y0, _, _ = block.bbox
    return y0, x0, block.source_index


def _valid_box(block: SourceBlock) -> bool:
    return (block.bbox is not None and all(isfinite(n) for n in block.bbox)
            and block.bbox[2] > block.bbox[0] and block.bbox[3] > block.bbox[1])


def _vertical_overlap(left: list[SourceBlock], right: list[SourceBlock]) -> bool:
    return min(max(b.bbox[3] for b in left), max(b.bbox[3] for b in right)) > max(
        min(b.bbox[1] for b in left), min(b.bbox[1] for b in right))


def _has_extra_gutter(blocks: list[SourceBlock], minimum_gap: float) -> bool:
    """Flag a possible third column; this MVP does not claim arbitrary layouts."""
    ordered = sorted(blocks, key=lambda b: b.bbox[0])
    if len(ordered) < 2:
        return False
    right_edge = ordered[0].bbox[2]
    for block in ordered[1:]:
        if block.bbox[0] - right_edge >= minimum_gap:
            return True
        right_edge = max(right_edge, block.bbox[2])
    return False


def order_page_blocks(blocks: list[SourceBlock], page_width: float) -> PageOrder:
    blocks = [block for block in blocks if block.text.strip()]
    if not blocks:
        return PageOrder((), 1)
    uncertain = ParserWarning.LAYOUT_UNCERTAIN.value
    if not isfinite(page_width) or page_width <= 0 or not all(_valid_box(b) for b in blocks):
        return PageOrder(tuple(sorted(blocks, key=lambda b: b.source_index)), 1, (uncertain,))
    gap_minimum = max(12.0, page_width * .025)
    edges = sorted({coordinate for b in blocks for coordinate in (b.bbox[0], b.bbox[2])})
    candidates = []
    for first, second in zip(edges, edges[1:]):
        cut = (first + second) / 2
        if not .20 * page_width <= cut <= .80 * page_width:
            continue
        left = [b for b in blocks if b.bbox[2] <= cut]
        right = [b for b in blocks if b.bbox[0] >= cut]
        if not left or not right or not _vertical_overlap(left, right):
            continue
        gutter = min(b.bbox[0] for b in right) - max(b.bbox[2] for b in left)
        if gutter < gap_minimum:
            continue
        spanning = [b for b in blocks if b.bbox[0] < cut < b.bbox[2]]
        # Prefer support on both sides, then coverage and a wide stable gutter.
        score = (min(len(left), len(right)), len(left) + len(right), gutter, -abs(cut - page_width / 2))
        candidates.append((score, left, right, spanning))
    if not candidates:
        # This is the single-column path, not a two-column row-interleaving rule.
        ordered = tuple(sorted(blocks, key=_vertical_key))
        warnings = ()
        if any(a.bbox[1] < b.bbox[3] and b.bbox[1] < a.bbox[3]
               for i, a in enumerate(ordered) for b in ordered[i + 1:]):
            warnings = (uncertain,)
        return PageOrder(ordered, 1, warnings)
    _, left, right, spanning = max(candidates, key=lambda item: item[0])
    # Key/value requirements tables must be read row-wise, not as independent
    # newspaper columns. Only accept short, recognizable field labels.
    import re
    label_pattern=r'(?i)\s*(?:requirements?|qualifications?|skills?|experience|education|languages?|yêu cầu|kỹ năng|kinh nghiệm|học vấn|ngoại ngữ|chứng chỉ)\s*[:：]?\s*'
    labels=[b for b in left if re.fullmatch(label_pattern,b.text.strip())]
    if len(labels)>=2 and len(labels)/len(left)>=.6 and not spanning:
        pairs=[];used=set()
        for label in sorted(labels,key=_vertical_key):
            matches=[b for b in right if b.source_index not in used and abs(b.bbox[1]-label.bbox[1])<max(15,label.bbox[3]-label.bbox[1])]
            if matches:
                value=min(matches,key=lambda b:abs(b.bbox[1]-label.bbox[1]));used.add(value.source_index)
                pairs.append(replace(label,text=label.text.strip()+'\t'+value.text.strip(),column=None,
                    bbox=(min(label.bbox[0],value.bbox[0]),min(label.bbox[1],value.bbox[1]),
                          max(label.bbox[2],value.bbox[2]),max(label.bbox[3],value.bbox[3]))))
        if len(pairs)==len(labels) and len(used)==len(right) and len(labels)==len(left):
            return PageOrder(tuple(pairs),1)
    warnings = []
    if min(len(left), len(right)) < 2 or _has_extra_gutter(left, gap_minimum) or _has_extra_gutter(right, gap_minimum):
        warnings.append(uncertain)
    ordered = []
    remaining_left, remaining_right = list(left), list(right)
    # A full-width header/footer/intermediate heading separates vertical bands.
    # Within each band finish the left column before starting the right column.
    for separator in sorted(spanning, key=_vertical_key):
        y = separator.bbox[1]
        for remaining in (remaining_left, remaining_right):
            before = [b for b in remaining if b.bbox[1] < y]
            if any(b.bbox[1] < separator.bbox[3] and b.bbox[3] > y for b in remaining):
                warnings.append(uncertain)
            ordered.extend(sorted(before, key=_vertical_key))
            remaining[:] = [b for b in remaining if b not in before]
        ordered.append(separator)
    ordered.extend(sorted(remaining_left, key=_vertical_key))
    ordered.extend(sorted(remaining_right, key=_vertical_key))
    return PageOrder(tuple(replace(b, column=0 if b in left else 1 if b in right else None)
                           for b in ordered), 2, tuple(dict.fromkeys(warnings)))
