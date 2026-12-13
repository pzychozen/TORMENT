"""Original qualified Standard host preserves its full and shared routes."""
import pytest
from test_collective_publication_native_recovery import runtime, request
from torment_service.public_runtime import close_public_runtime, create_public_runtime
from torment_service.spine import SpineRequest, submit_task
from torment_service.request_context import RequestContext


@pytest.fixture
def admitted(runtime, monkeypatch):
    root, rt, cfg = runtime
    close_public_runtime(root)
    monkeypatch.setenv('TORMENT_NUMERICAL_CONTINUATION', '1')
    rt = create_public_runtime(root, cfg)
    try:
        yield rt
    finally:
        close_public_runtime(root)


def test_standard_full_spine_uses_declared_policy(admitted):
    with admitted._qualified_host.operation():
        assert admitted._live_session.execution_policy == 'standard'
        response = submit_task(SpineRequest(workspace_id='repair_hive', agent_id='researcher',
            operation='query_memory', payload={'query':'copper cable'}, mode='full'), admitted,
            RequestContext(workspace_id='repair_hive', agent_id='researcher',
                trust_tier=.6, client_id='standard-policy-regression'))
        assert response.ok and response.path == 'full', response.to_dict()


def test_standard_shared_write_and_exact_retry(admitted):
    q = request('researcher', 'standard-shared-policy', step=1)
    q.update(scope='shared', domain_id='research')
    result = admitted.ingest(**q)
    assert 'stored' in result
    assert admitted.ingest(**q) == result
