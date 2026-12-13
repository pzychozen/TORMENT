"""Explicit collective delivery stays on its native mutation path in AUTO.

Routing unit checks supplement actual CPU BGE/Claude HTTP and hard-restart
evidence under diagnostics/FUNCTIONAL_17_ORIGINAL_COLLECTIVE_20261212.
"""
from types import SimpleNamespace
import pytest
from torment_service import spine
from torment_service.request_context import RequestContext


@pytest.fixture
def fabric():
    state = SimpleNamespace(drift_score=0., drift_direction='stable', relational_count=0)
    return SimpleNamespace(native_mode=True, get_character_state=lambda *_: state, state=state)


def route(fabric, trust=1., mode='auto', operation='collective_reingest', **payload):
    request = spine.SpineRequest('w', 'researcher', operation, {'event_id': 'original-event', **payload}, mode=mode)
    context = RequestContext('operator', trust, 'w', 'researcher')
    return spine.preview_route_decision(request, fabric, context), context


@pytest.mark.parametrize('trust', [.9, .95, 1.])
def test_metadata_auto_preserves_explicit_collective_operation(fabric, trust):
    decision, context = route(fabric, trust)
    assert decision.ok and decision.allowed
    # Historical preview flag describes ingest only, not all mutating handlers.
    # Actual compound publication is verified through the HTTP application.
    assert not decision.write_capable
    assert decision.predicted_path == spine.PATH_FAST and not decision.would_escalate
    # Keep the original diagnostic arithmetic, including 1.0 - 0.9 rounding.
    reasons = spine.escalation_reasons('collective_reingest', {'event_id': 'original-event'}, context)
    assert decision.escalation_reasons == reasons
    assert decision.escalation_suppressed == bool(reasons)
    assert not spine.should_escalate('collective_reingest', {}, context)


@pytest.mark.parametrize('trust', [0., .89, .899999])
@pytest.mark.parametrize('mode', ['auto', 'fast', 'full'])
def test_insufficient_authority_still_refused(fabric, trust, mode):
    decision, _ = route(fabric, trust, mode)
    assert not decision.allowed and decision.would_refuse
    assert decision.decision_code == spine.DECISION_BLOCKED_TRUST
    assert not decision.write_capable


def test_diagnostics_do_not_replace_requested_mutation_with_cognition(fabric):
    fabric.state.drift_score = -.3
    decision, _ = route(fabric, protected=True, text='Character identity')
    assert decision.predicted_path == spine.PATH_FAST and decision.escalation_suppressed
    assert set(decision.escalation_reasons) >= {
        spine.ESCALATION_HIGH_DRIFT, spine.ESCALATION_PROTECTED_MEMORY,
        spine.ESCALATION_IDENTITY_SENSITIVE, spine.ESCALATION_BORDERLINE_TRUST}


@pytest.mark.parametrize('mode,expected', [('fast', spine.PATH_FAST), ('full', spine.PATH_FULL)])
def test_explicit_path_is_unchanged(fabric, mode, expected):
    decision, _ = route(fabric, mode=mode)
    assert decision.predicted_path == expected and not decision.would_escalate
    assert not decision.escalation_suppressed


def test_unrelated_read_escalation_and_unknown_operation_unchanged(fabric):
    decision, _ = route(fabric, operation='query_memory', text='Who am I?')
    assert decision.predicted_path == spine.PATH_FULL and decision.would_escalate
    assert not decision.write_capable
    unknown, _ = route(fabric, operation='not-an-operation')
    assert not unknown.allowed and unknown.would_refuse


def test_original_explicit_ingest_exception_preserved(fabric):
    decision, _ = route(fabric, operation='ingest', text='Character identity')
    assert decision.predicted_path == spine.PATH_FAST and decision.escalation_suppressed
