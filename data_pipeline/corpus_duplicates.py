"""Exact canonicalization and report-only sparse TF-IDF similarity."""

from collections import defaultdict

from .corpus_text import FIELDS
from .role_discovery import GROUPS

NEAR_THRESHOLD = 0.90


def canonical_key(row):
    texts = [row[field + '_clean'] or '' for field in FIELDS]
    return (-sum(bool(text) for text in texts), -sum(map(len, texts)), row['source_id'], row['source_row_index'])


def exact_dedup(rows, role_groups=GROUPS):
    groups = defaultdict(list)
    for row in rows:
        groups[row['content_hash']].append(row)
    canonical, mapping = [], []
    for content_hash, members in sorted(groups.items()):
        if len({m['dedup_text'] for m in members}) != 1:
            raise ValueError('SHA-256 collision or inconsistent dedup representation')
        winner = min(members, key=canonical_key)
        job_id = 'jd_' + content_hash
        union = {group for member in members for group in member['role_groups']}
        if union - set(role_groups):
            raise ValueError('Unknown occupational group during deduplication')
        canonical.append({**winner, 'job_id': job_id, 'role_groups': [g for g in role_groups if g in union], 'duplicate_count': len(members)})
        for member in sorted(members, key=lambda m: (m['source_id'], m['source_row_index'])):
            mapping.append({'content_hash': content_hash, 'canonical_job_id': job_id,
                            'member_source_id': member['source_id'], 'member_source_row_index': member['source_row_index'],
                            'member_source_record_id': member['source_record_id'], 'is_canonical': member is winner,
                            'duplicate_group_size': len(members),
                            'member_role_groups': member['role_groups'], 'member_selection_source': member['selection_source'],
                            'member_selection_reason': member['selection_reason']})
    return canonical, mapping


def near_duplicates(rows, threshold=NEAR_THRESHOLD, progress=lambda message: None):
    from sklearn.feature_extraction.text import TfidfVectorizer

    if not 0 < threshold <= 1:
        raise ValueError('Near-duplicate threshold must be in (0, 1]')
    ordered = sorted(rows, key=lambda r: r['job_id'])
    if len(ordered) < 2:
        return []
    # Character n-grams preserve technical punctuation and mixed-language text.
    matrix = TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 5), lowercase=False,
                             norm='l2', sublinear_tf=True).fit_transform([r['dedup_text'] for r in ordered])
    pairs = []
    for start in range(0, len(ordered), 64):
        similarities = (matrix[start:start + 64] @ matrix.T).tocoo()
        for local, right, value in zip(similarities.row, similarities.col, similarities.data):
            left = start + int(local)
            right = int(right)
            if left >= right or value < threshold:
                continue
            a, b = ordered[left], ordered[right]
            pairs.append({'job_id_a': a['job_id'], 'job_id_b': b['job_id'], 'similarity': min(1.0, float(value)),
                          'source_id_a': a['source_id'], 'source_id_b': b['source_id'],
                          'title_a': a['title_clean'], 'title_b': b['title_clean']})
        progress(f'[4C] near-duplicate comparison: {min(start + 64, len(ordered)):,}/{len(ordered):,}')
    return sorted(pairs, key=lambda p: (-p['similarity'], p['job_id_a'], p['job_id_b']))
