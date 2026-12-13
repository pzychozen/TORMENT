"""F24 lifetime guarantees with all three F26 optional SQL extensions."""
import pytest
from test_original_echo_sql import continued,runtime,select
import test_original_qualification_lifetime as original

@pytest.fixture
def echo_home(continued):
    root,rt,cfg=continued
    return root,select(root,cfg),cfg

def test_scope_and_owner_reuse(echo_home,monkeypatch):
    original.test_epoch_scope_and_reused_structure(echo_home,monkeypatch)

@pytest.mark.parametrize('change',['connection','schema','authority','identity'])
def test_current_qualification(echo_home,change):
    original.test_changed_qualified_facts_are_detected(echo_home,change)

def test_owner_lock_order(echo_home):
    original.test_concurrent_owners_and_status_share_outer_gate(echo_home)

def test_fresh_terminal_check(echo_home):
    original.test_actual_host_terminal_detects_raw_page_damage(echo_home)

def test_standard_host_preflight_uses_declared_execution_policy(echo_home):
    root,rt,cfg=echo_home
    with rt._numerical_continuity.access('repair_hive','researcher'):
        assert rt._live_session.execution_policy=='standard'
        rt.preflight_spine_operation('collective_reingest',path='fast')

def test_actual_fast_solo_keeps_existing_preflight_restriction(tmp_path,monkeypatch):
    from torment_service.public_runtime import NativePublicTormentRuntime
    from test_original_numerical_continuity import test_authorized_researcher_fast_solo as run_solo
    original_preflight=NativePublicTormentRuntime.preflight_spine_operation;observed=[]
    def checked(self,operation,**kwargs):
        session=vars(self).get('_live_session')
        if session is not None:
            assert session.execution_policy=='fast-solo'
            with pytest.raises(Exception,match='fast-solo supports private ingest'):
                original_preflight(self,'collective_reingest',path='fast')
            original_preflight(self,'query_memory',path='fast');observed.append(operation)
        return original_preflight(self,operation,**kwargs)
    monkeypatch.setattr(NativePublicTormentRuntime,'preflight_spine_operation',checked)
    run_solo(tmp_path,monkeypatch)
    assert observed
