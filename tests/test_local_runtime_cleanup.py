"""Real-resource and multi-holder cleanup regressions (accepted 6D proofs)."""
from pathlib import Path
from uuid import uuid4
import ctypes,json,subprocess,sys,threading
import os
import numpy as np
import pytest
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Local ownership is qualified on Windows only")
from local_runtime_fixtures import home, legacy, ReleaseSwitch
from torment_service import public_runtime as public
from torment_service.resource_cleanup import ResourceCloseError
from torment_service.substrate import home_ownership as ho,local_policy as policy,live_session
from torment_service.substrate.live_cleanup import LiveCleanupError

def exclusive_child(root):
    source = Path(public.__file__).resolve().parents[1]
    script = Path(__file__).resolve().parent / 'helpers' / 'local_runtime_lock_probe.py'
    # The current interpreter is the activated test environment. No research
    # launcher, copied database, alternate package root or model is imported.
    return subprocess.run(
        [sys.executable, '-B', str(script), str(source), str(root)],
        capture_output=True, text=True, timeout=30,
    )

def test_real_index_thread_affinity_quarantine_and_retry(tmp_path,record_property):
    root,rt=legacy(tmp_path);index=rt.cognition_fabric._get_sqlite_index('preexisting','agent')
    conn=index._conn;assert conn is not None
    for _ in range(2):
        errors=[]
        def close():
            try:public.close_public_runtime(root)
            except BaseException as error:errors.append(error)
        t=threading.Thread(target=close);t.start();t.join()
        assert len(errors)==1 and isinstance(errors[0],LiveCleanupError)
        assert index._conn is conn and conn.execute('SELECT 1').fetchone()==(1,)
        assert public._RUNTIME_CACHE[root] is rt and rt._live_home_lock.handle is not None
        ho.retry_home_lock_cleanup(root)  # never releases the live-resource owner
        with pytest.raises(public.PublicRuntimeStartupRefused):public.create_public_runtime(root)
        assert exclusive_child(root).returncode==23
    public.close_public_runtime(root)
    assert index._conn is None and rt._live_home_lock.handle is None
    with pytest.raises(__import__('sqlite3').ProgrammingError):conn.execute('SELECT 1')
    assert exclusive_child(root).returncode==0
    record_property('proof',{'wrong_thread_attempts':2,'same_connection_retained':True,'independent_exclusive_after_owner_thread_retry':True})

@pytest.mark.parametrize('kind',['graph','deep'])
def test_real_shard_owners_retain_mmaps_attempt_siblings(tmp_path,kind,monkeypatch):
    root,rt=legacy(tmp_path)
    if kind=='graph':
        from torment_service.memory_graph import MemoryGraph
        obj=MemoryGraph(str(root/'graph'));rt.cognition_fabric.private_graphs['proof']=obj
    else:
        from torment_service.deep_memory import DeepMemoryStore
        obj=DeepMemoryStore(root/'deep');rt.cognition_fabric._deep_stores['proof']=obj
    writer,reader=obj._shard_writer,obj._shard_reader
    ref=writer.append(np.ones(writer.dim,dtype=np.float32),eid=1)
    reader.load_one(ref);reader._load_map(ref['shard'])
    wa=writer._active_mmap;ra=reader._shard_cache[ref['shard']]
    wm,rm=wa._mmap,ra._mmap;wv,rv=memoryview(wm),memoryview(rm)
    for _ in range(2):
        with pytest.raises(LiveCleanupError):public.close_public_runtime(root)
        assert writer._active_mmap is wa and reader._shard_cache[ref['shard']] is ra
        assert not wm.closed and not rm.closed and rt._live_home_lock.handle is not None
    wv.release()
    with pytest.raises(LiveCleanupError):public.close_public_runtime(root)
    assert wm.closed and writer._active_mmap is None and not rm.closed
    monkeypatch.setattr(writer,'close_checked',lambda:pytest.fail('released writer reclosed'))
    rv.release();public.close_public_runtime(root)
    assert rm.closed and reader._shard_cache=={} and reader._map_cache=={}
    assert rt._live_home_lock.handle is None

def test_writer_flush_error_reports_released_handle(tmp_path,monkeypatch):
    from torment_service.embedding_store import EmbeddingShardWriter
    writer=EmbeddingShardWriter(str(tmp_path/'emb'),dim=3);arr=writer._active_mmap;mm=arr._mmap
    def fail():raise OSError('controlled flush failure')
    monkeypatch.setattr(arr,'flush',fail)
    with pytest.raises(ResourceCloseError,match='memmap flush') as error:writer.close_checked()
    assert error.value.resources_released and mm.closed and writer._active_mmap is None
    writer.close_checked()  # resource-only retry does not turn failed flush into success

class FileBoundary:
    def __init__(self,handle):self.handle=handle;self.fail=True;self.calls=0;self.releases=0
    def __getattr__(self,k):return getattr(self.handle,k)
    def close(self):
        self.calls+=1
        if self.fail:raise OSError('controlled file close failure')
        assert not self.handle.closed
        self.handle.close();self.releases+=1

def trajectory(writer):
    assert writer.write_step([],step=1).ok
    boundary=FileBoundary(writer._chunk_handle);writer._chunk_handle=boundary
    return boundary

@pytest.mark.parametrize('kind',['graph','native'])
def test_real_trajectory_owner_retains_file_and_retries(tmp_path,home,kind):
    if kind=='native':
        root,cfg=home;rt=public.create_public_runtime(root,cfg)
        state=rt.native_owner._private_trajectory_evidence_process_state
        key=(uuid4(),uuid4())
        runtime=state.acquire(core_id=key[0],legacy_source_namespace_id=key[1],root_dir=str(root/'trajectory-proof'),trajectory_format='v2')
        writer=runtime._writer
        sibling=state.acquire(core_id=uuid4(),legacy_source_namespace_id=uuid4(),root_dir=str(root/'trajectory-good'),trajectory_format='v2')
        assert sibling._writer.write_step([],step=1).ok
    else:
        root,rt=legacy(tmp_path)
        from torment_service.memory_graph import MemoryGraph
        graph=MemoryGraph(str(root/'graph'));rt.cognition_fabric.private_graphs['proof']=graph
        writer=graph.traj
    boundary=trajectory(writer)
    for _ in range(2):
        with pytest.raises(LiveCleanupError):public.close_public_runtime(root)
        assert writer._chunk_handle is boundary and not boundary.closed
        assert rt._live_home_lock.handle is not None
        if kind=='native':
            assert state.runtime_for_testing(core_id=key[0],legacy_source_namespace_id=key[1]) is runtime
            assert len(state._runtimes)==1 and sibling._writer._chunk_handle is None
    boundary.fail=False;public.close_public_runtime(root)
    assert boundary.closed and boundary.releases==1 and writer._chunk_handle is None
    public.close_public_runtime(root);assert boundary.releases==1
    assert rt._live_home_lock.handle is None

def test_optional_seal_failure_is_not_release_failure(tmp_path,monkeypatch):
    from torment_service.kernel import trajectory_v2 as tv
    writer=tv.TrajectoryV2Writer(str(tmp_path/'trajectory'));assert writer.write_step([],step=1).ok
    handle=writer._chunk_handle
    monkeypatch.setattr(tv.os,'fsync',lambda fd:(_ for _ in ()).throw(OSError('controlled fsync failure')))
    result=writer.close_checked()
    assert not result.ok and 'fsync failure' in result.detail
    assert handle.closed and writer._chunk_handle is None
    assert not list(writer.paths.chunks.rglob('*.trj2'))

def test_two_actual_shared_holders_partial_retry_and_exclusion(tmp_path,monkeypatch,record_property):
    root,rt=legacy(tmp_path);a=rt._live_home_lock;a.api=ReleaseSwitch(a.api)
    captured=[];real=ho.HomeLock
    def capture(*args,**kwargs):
        b=real(*args,**kwargs);b.api=ReleaseSwitch(b.api);captured.append(b);return b
    monkeypatch.setattr(live_session,'HomeLock',capture)
    with pytest.raises(LiveCleanupError):
        with policy.administrative_access(root):pass
    b=captured[0]
    with pytest.raises(LiveCleanupError):public.close_public_runtime(root)
    assert set(ho._FAILED_LOCKS[root].values())=={a,b}
    a.api.fail=False
    with pytest.raises(LiveCleanupError):public.close_public_runtime(root)
    assert a.handle is None and b.handle is not None and list(ho._FAILED_LOCKS[root].values())==[b]
    with pytest.raises(ho.HomeOwnershipError,match='cleanup pending'):real(root,exclusive=False)
    assert exclusive_child(root).returncode==23
    count=len(a.api.calls);b.api.fail=False;public.close_public_runtime(root)
    assert a.handle is b.handle is None and root not in ho._FAILED_LOCKS
    assert len(a.api.calls)==count and exclusive_child(root).returncode==0
    record_property('proof',{'both_holders_retained':True,'partial_retry_retains_sibling':True,'independent_exclusive_reopens_without_process_exit':True})

def test_registry_interleaving_and_owner_gate(tmp_path):
    root=tmp_path/'home';a=ho.HomeLock(root,exclusive=False);b=ho.HomeLock(root,exclusive=False)
    a.api=ReleaseSwitch(a.api);b.api=ReleaseSwitch(b.api)
    with pytest.raises(LiveCleanupError):a.close()
    started=threading.Event();resume=threading.Event();real=a.api.api
    released=[]
    class Paused:
        def CloseHandle(self,h):
            started.set();assert resume.wait(10)
            assert h not in released
            result=real.CloseHandle(h)
            if result:released.append(h)
            return result
    a.api=Paused();errors=[]
    def retry():
        try:ho.retry_home_lock_cleanup(root)
        except BaseException as error:errors.append(error)
    t=threading.Thread(target=retry);t.start();assert started.wait(10)
    with pytest.raises(LiveCleanupError):b.close()
    resume.set();t.join(10);assert not t.is_alive()
    assert len(errors)==1 and a.handle is None and list(ho._FAILED_LOCKS[root].values())==[b]
    b.require_owner_release();b.api.fail=False
    with pytest.raises(LiveCleanupError):ho.retry_home_lock_cleanup(root)
    assert b.handle is not None
    b.allow_owner_release();ho.retry_home_lock_cleanup(root)
    assert b.handle is None and root not in ho._FAILED_LOCKS

def test_partial_acquisition_keeps_actual_directory_handle(tmp_path,monkeypatch):
    original=ho.HomeLock._directory;captured=[]
    def fail_after_open(lock,path):
        original(lock,path)
        lock.api=ReleaseSwitch(lock.api);captured.append(lock)
        raise OSError('controlled namespace setup failure')
    monkeypatch.setattr(ho.HomeLock,'_directory',fail_after_open)
    root=tmp_path/'partial'
    with pytest.raises(LiveCleanupError):ho.HomeLock(root,exclusive=False)
    lock=captured[0]
    assert lock._lock_handle is None and lock._handles and list(ho._FAILED_LOCKS[root].values())==[lock]
    with pytest.raises(LiveCleanupError):ho.retry_home_lock_cleanup(root)
    lock.api.fail=False;ho.retry_home_lock_cleanup(root)
    assert not lock._handles and root not in ho._FAILED_LOCKS

def test_public_close_preserves_confirmed_release_error(home,monkeypatch):
    root,cfg=home
    with policy.local_request(root,'fast-solo'):
        rt=public.create_public_runtime(root,cfg)
    from torment_service.substrate import schema
    def fail(connection):raise RuntimeError('controlled terminal scan failure')
    monkeypatch.setattr(schema,'validate_schema',fail)
    with pytest.raises(LiveCleanupError) as error:public.close_public_runtime(root)
    assert rt._live_session._closed and rt._live_home_lock.handle is None
    assert root not in public._RUNTIME_CACHE
    assert error.value.resources_released
