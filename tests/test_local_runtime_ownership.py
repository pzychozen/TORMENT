"""Supported local entry, shared/exclusive ownership and namespace regression."""
from pathlib import Path
import ctypes, os
import pytest
from torment_service import public_runtime as public
from torment_service.local import open_local_runtime, submit_local
from torment_service.spine import SpineRequest
from torment_service.request_context import RequestContext
from torment_service.substrate.home_ownership import HomeLock, HomeOwnershipError, HomeOwnershipBusy
from torment_service.substrate import home_ownership as ho, local_policy as policy
from torment_service.substrate.genesis_administration import root_onboarding_lock
from local_runtime_fixtures import home

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Local ownership is qualified on Windows only')


def test_writable_home_does_not_require_parent_file_creation(tmp_path, monkeypatch):
    """Model Win32 error 5 for sibling writes, without changing machine ACLs.

    The real namespace handles, public startup and close still execute. The
    original denied-parent failure is preserved as separate release evidence.
    """
    root = tmp_path / 'legacy'
    workspace = root / 'workspaces' / 'preexisting'
    workspace.mkdir(parents=True)
    (workspace / 'workspace_meta.json').write_text('{"workspace_id":"preexisting"}')
    original_api = ho._kernel32
    denied = []

    class ParentDenied:
        def __init__(self):
            self.api = original_api()

        def __getattr__(self, name):
            return getattr(self.api, name)

        def CreateFileW(self, path, access, *args):
            if Path(path).resolve().parent == root.parent and access & 0x40000000:
                denied.append(str(path))
                ctypes.set_last_error(5)
                return ctypes.c_void_p(-1).value
            return self.api.CreateFileW(path, access, *args)

    monkeypatch.setattr(ho, '_kernel32', ParentDenied)
    api = ParentDenied()
    # Establish that the old sibling-file location really is denied by this
    # controlled boundary; this creates no file and changes no permissions.
    result = api.CreateFileW(str(root.parent / '.torment-runtime-probe.lock'),
                             0x80000000 | 0x40000000, 3, None, 4, 0x80, None)
    assert result == ctypes.c_void_p(-1).value and ctypes.get_last_error() == 5
    runtime = public.create_public_runtime(root)
    try:
        assert not runtime.native_mode
        assert runtime._live_home_lock.path.parent != root.parent
        assert len(denied) == 1
    finally:
        public.close_public_runtime(root)
    assert runtime._live_home_lock.handle is None

def test_empty_absent_and_legacy_inventory_unchanged(tmp_path):
    for name in ['absent','empty','legacy']:
        root=tmp_path/name
        if name!='absent':root.mkdir()
        if name=='legacy':(root/'workspaces').mkdir()
        before=list(root.rglob('*')) if root.exists() else None
        lock=HomeLock(root,exclusive=False)
        try:assert (list(root.rglob('*')) if root.exists() else None)==before
        finally:lock.close()
    missing=tmp_path/'not-created'
    with pytest.raises(public.PublicRuntimeStartupRefused,match='fresh-root'):
        public.create_public_runtime(missing)
    assert not missing.exists()
    assert missing not in public._RUNTIME_CACHE


def test_shared_and_exclusive_both_orders_and_homes(tmp_path):
    root=tmp_path/'a';a=HomeLock(root,exclusive=False);b=HomeLock(root,exclusive=False)
    try:
        with pytest.raises(HomeOwnershipBusy):HomeLock(root,exclusive=True)
        with policy.administrative_access(root):
            with policy.administrative_access(root):pass
    finally:a.close();b.close()
    a=HomeLock(root,exclusive=True)
    try:
        for exclusive in [False,True]:
            with pytest.raises(HomeOwnershipBusy):HomeLock(root,exclusive=exclusive)
        with pytest.raises(HomeOwnershipBusy):
            with policy.administrative_access(root):pytest.fail('entered')
        with pytest.raises(HomeOwnershipBusy):
            with root_onboarding_lock(data_root=root):pytest.fail('entered')
        assert not root.exists()
        other=HomeLock(tmp_path/'b',exclusive=True);other.close()
    finally:a.close()


def test_access_error_is_not_contention_and_no_fallback(tmp_path,monkeypatch):
    def fail():raise ctypes.WinError(5)
    monkeypatch.setattr(ho,'_local_appdata',fail)
    with pytest.raises(HomeOwnershipError,match='Win32 5') as error:HomeLock(tmp_path/'home',exclusive=False)
    assert not isinstance(error.value,HomeOwnershipBusy)
    assert not (tmp_path/'home').exists()


def test_legacy_actual_entry_and_shared_admin(tmp_path):
    root=tmp_path/'legacy';(root/'workspaces/preexisting').mkdir(parents=True)
    (root/'workspaces/preexisting/workspace_meta.json').write_text('{"workspace_id":"preexisting"}')
    rt=public.create_public_runtime(root)
    method=rt.get_workspace
    try:
        assert not rt.native_mode and public.create_public_runtime(root) is rt
        with policy.administrative_access(root):pass
        with pytest.raises(HomeOwnershipBusy):HomeLock(root,exclusive=True)
    finally:public.close_public_runtime(root)
    with pytest.raises(public.PublicRuntimeStartupRefused):rt.get_workspace('preexisting')
    with pytest.raises(public.PublicRuntimeStartupRefused):method('preexisting')

def test_fast_does_not_authorize_another_character_or_shared_write(home):
    root,cfg=home
    with open_local_runtime(root,cfg,mode='fast-solo') as rt:
        ctx=RequestContext('local-test',.6,'workspace','agent')
        for agent,operation,payload in [('other','query_memory',{'query':'private'}),('agent','ingest',{'text':'shared','scope':'shared'}),('agent','debug_metrics',{})]:
            with pytest.raises(Exception,match='supports this owner'):
                submit_local(rt,SpineRequest(workspace_id='workspace',agent_id=agent,operation=operation,payload=payload),ctx)
        assert not rt._live_session.failure

