"""Sidecar request workers and shutdown use distinct real threads."""
from concurrent.futures import ThreadPoolExecutor
from torment_service.sqlite_index import IndexManager


def test_parallel_requests_and_shutdown_release_one_sidecar_connection(tmp_path):
    index=IndexManager(str(tmp_path/'index'))
    assert index.available
    with ThreadPoolExecutor(max_workers=4) as workers:
        results=list(workers.map(lambda eid:index.index_node(eid,dict(summary='record '+str(eid),strength=.5)),range(40)))
        assert all(results)
        assert len(index.get_recent_memories(limit=100))==40
        workers.submit(index.close_checked).result()
    assert not index.available
    index.close_checked()
    reopened=IndexManager(str(tmp_path/'index'))
    try:assert len(reopened.get_recent_memories(limit=100))==40
    finally:reopened.close_checked()
