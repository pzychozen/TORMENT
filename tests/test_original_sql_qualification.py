"""Re-exercise F24 lifetimes with both exact SQL extensions installed."""
import pytest
from test_original_sql_storage import continued,runtime,request,both
from torment_service.public_runtime import close_public_runtime,create_public_runtime
import test_original_qualification_lifetime as original

@pytest.fixture
def sql_home(continued):
    root,rt,cfg=continued;close_public_runtime(root);both(root,cfg)
    return root,create_public_runtime(root,cfg),cfg

def test_reused_epoch_and_independent_owners(sql_home,monkeypatch):
    original.test_epoch_scope_and_reused_structure(sql_home,monkeypatch)

@pytest.mark.parametrize('change',['connection','schema','authority','identity'])
def test_invalidation(sql_home,change):
    original.test_changed_qualified_facts_are_detected(sql_home,change)

def test_concurrent_owner_operations(sql_home):
    original.test_concurrent_owners_and_status_share_outer_gate(sql_home)

def test_terminal_damage_detected(sql_home):
    original.test_actual_host_terminal_detects_raw_page_damage(sql_home)
