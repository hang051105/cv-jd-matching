from scripts.rjdb_parallel_system import partition


def test_partition_keeps_each_pending_query_once():
    rows = [{'query_id': str(i), 'source_row': i} for i in range(10)]
    groups = partition(rows, {'1', '3'}, 2)
    flattened = [key for group in groups for key in group]
    assert len(flattened) == len(set(flattened)) == 8
    assert set(flattened) == {str(i) for i in range(10)} - {'1', '3'}
