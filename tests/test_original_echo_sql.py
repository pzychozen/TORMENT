"""F26: original kernel, admitted Researcher/Builder, compound echo ownership."""
import json,sqlite3
from copy import deepcopy
import pytest
from test_collective_publication_native_recovery import runtime,request
from test_original_numerical_continuity import continued
from torment_service.public_runtime import close_public_runtime,create_public_runtime
from torment_service.numerical_continuity import snapshot
from torment_service import collective_storage,proposal_storage,echo_storage
from torment_service.substrate.echo_sql import discover,archive_paths
from torment_service.substrate.native_collective_delivery import deliveries,NativeCollectiveDelivery
from torment_service.collective_policy import ReingestTracker

WS='repair_hive';AGENTS=('researcher','builder')
def options(root,cfg):return dict(home=root,profile=cfg.effective_profile,workspace=WS,confirm_offline=True)
def states(rt):return {a:snapshot(rt.cognition_fabric,WS,a) for a in AGENTS}
def select(root,cfg,mode='full'):
    close_public_runtime(root)
    if mode!='file':collective_storage.migrate(**options(root,cfg))
    if mode=='full':proposal_storage.migrate(**options(root,cfg))
    if mode in ('partial','full'):echo_storage.migrate(**options(root,cfg))
    return create_public_runtime(root,cfg)
def sources(rt):
    rt.ingest(**request('researcher','source-r',step=5))
    rt.ingest(**request('builder','source-b',step=8))
    return rt._get_collective_field(WS).recent_events()[0]
def capture(rt):
    result={}
    from torment_service.substrate.admitted_runtime import owner_operation
    host=rt._qualified_host
    with host.operation():
        for a in AGENTS:
            with owner_operation(rt.native_owner,WS,a,kind='receipt'):
                result[a]={d.key:{n:d._read(n) for n in ('accepted','ingested','successor','patched','complete')} for d in deliveries(rt,WS,a)}
    return result

@pytest.mark.parametrize('mode',['file','partial','full'])
def test_delivery_restart_ownership_and_continued_evolution(continued,mode):
    root,rt,cfg=continued;rt=select(root,cfg,mode);event=sources(rt)
    peer=states(rt)['builder']
    out=rt.reingest_convergence(WS,'researcher',event['event_id']);assert out['eligible'],out
    stable=states(rt);assert stable['builder']==peer and stable['researcher']['model']['step']==2
    assert rt._numerical_continuity.states['researcher']['request']['step']==0
    assert rt._numerical_continuity.states['researcher']['host_step']==5
    evidence=capture(rt)
    assert not rt.reingest_convergence(WS,'researcher',event['event_id'],echo_strength_override=.1)['eligible']
    assert states(rt)==stable
    close_public_runtime(root);rt=create_public_runtime(root,cfg)
    assert states(rt)==stable and capture(rt)==evidence
    assert rt.query(workspace_id=WS,agent_id='researcher',query_text='copper cable')['results']
    assert rt.reingest_convergence(WS,'builder',event['event_id'])['eligible']
    assert states(rt)['researcher']==stable['researcher']
    assert ReingestTracker(str(root),WS).count_recent('researcher',3600)==1
    rt.ingest(**request('researcher','after',step=6))
    final=states(rt);close_public_runtime(root);rt=create_public_runtime(root,cfg);assert states(rt)==final

def test_migration_projection_rollback_export(continued,tmp_path):
    root,rt,cfg=continued;event=sources(rt)
    for a in AGENTS:assert rt.reingest_convergence(WS,a,event['event_id'])['eligible']
    before=states(rt);evidence=capture(rt);files={p:p.read_bytes() for p in archive_paths(root,WS)}
    close_public_runtime(root)
    with pytest.raises(ValueError,match='collective SQL'):echo_storage.migrate(**options(root,cfg))
    collective_storage.migrate(**options(root,cfg))
    def cut(stage):
        if stage=='BEFORE_COMMIT':raise RuntimeError('cutover interruption')
    with pytest.raises(RuntimeError,match='cutover interruption'):echo_storage.migrate(**options(root,cfg),_boundary=cut)
    assert discover(root,WS) is None
    done=echo_storage.migrate(**options(root,cfg));assert done['deliveries']==2
    assert echo_storage.migrate(**options(root,cfg))['status']=='ALREADY_MIGRATED'
    echo_storage.rollback(done['backup'],confirm_offline=True);assert discover(root,WS) is None
    done=echo_storage.migrate(**options(root,cfg));rt=create_public_runtime(root,cfg)
    assert states(rt)==before and capture(rt)==evidence
    with discover(root,WS).opened() as c:
        assert c.execute("SELECT COUNT(*) FROM he_stage WHERE stage IN ('ingested','successor') AND payload_json IS NOT NULL").fetchone()[0]==0
        assert c.execute('SELECT COUNT(*) FROM he_delivery').fetchone()[0]==2
    rt.ingest(**request('researcher','later',step=6));close_public_runtime(root)
    with pytest.raises(ValueError,match='discard later'):echo_storage.rollback(done['backup'],confirm_offline=True)
    target=tmp_path/'export';echo_storage.export(destination=target,**options(root,cfg))
    for agent,entries in evidence.items():
        for key,stages in entries.items():
            for stage,value in stages.items():
                assert json.loads((target/agent/key.split(':')[1]/(stage+'.json')).read_bytes())==value
    assert {p:p.read_bytes() for p in files}==files

@pytest.mark.parametrize('cut',['accepted','ingest_returned','ingested','before_commit','after_commit','patched','tracked'])
def test_compound_recovery(continued,monkeypatch,cut):
    root,rt,cfg=continued;rt=select(root,cfg);event=sources(rt);peer=states(rt)['builder']
    class Interrupted(BaseException):pass
    def stop(name):
        if name==cut:
            if cut=='before_commit':raise RuntimeError('echo injected before_commit')
            raise Interrupted(cut)
    if cut=='before_commit':
        # Semantic transaction rollback handles ordinary failures. A hard exit
        # before COMMIT is separately exercised with os._exit, not BaseException
        # unwinding an intentionally open borrowed SQLite transaction.
        try:
            answer=rt.reingest_convergence(WS,'researcher',event['event_id'],_test_boundary=stop)
            assert answer.get('partial_failure'),answer
        except Exception as error:
            assert 'echo injected before_commit' in str(error) or 'semantic phase failed: write' in str(error)
    else:
        with pytest.raises(Interrupted):rt.reingest_convergence(WS,'researcher',event['event_id'],_test_boundary=stop)
    saved=states(rt);close_public_runtime(root)
    from torment_service.substrate.native_public_ingest_executor import NativePublicIngestExecutor
    with monkeypatch.context() as m:
        if cut!='accepted':m.setattr(NativePublicIngestExecutor,'_prepare',lambda *a,**k:pytest.fail('repeated cognition'))
        rt=create_public_runtime(root,cfg)
    assert states(rt)['builder']==peer
    if cut!='accepted':assert states(rt)==saved
    assert states(rt)['researcher']['model']['step']==2
    assert ReingestTracker(str(root),WS).count_recent('researcher',3600)==1
    stable=states(rt)
    assert not rt.reingest_convergence(WS,'researcher',event['event_id'])['eligible']
    assert states(rt)==stable
    rt.ingest(**request('researcher','continued',step=6))

def test_completed_access_and_fresh_authority(continued,monkeypatch):
    root,rt,cfg=continued;rt=select(root,cfg);event=sources(rt)
    assert rt.reingest_convergence(WS,'researcher',event['event_id'])['eligible']
    d=NativeCollectiveDelivery(rt,WS,'researcher',event['event_id'],None)
    with monkeypatch.context() as m:
        m.setattr(d.backend,'_plan',lambda *a,**k:pytest.fail('completed event reconstructed'))
        assert d.pending() is False
    from torment_service.substrate import genesis_character_administration as a
    path=root/a._agent_owner_paths(rt.native_owner._genesis_completion.expanded_intent,'researcher')[2]
    original=path.read_bytes()
    try:
        path.write_bytes(b'{}')
        with pytest.raises(Exception):rt.reingest_convergence(WS,'researcher',event['event_id'])
    finally:path.write_bytes(original)

def test_source_reference_owner_and_archive_conflicts(continued):
    root,rt,cfg=continued;rt=select(root,cfg);event=sources(rt)
    for a in AGENTS:assert rt.reingest_convergence(WS,a,event['event_id'])['eligible']
    a,b=[NativeCollectiveDelivery(rt,WS,owner,event['event_id'],None) for owner in AGENTS]
    value=a._read('ingested')
    with pytest.raises(Exception,match='stage changed'):a._save('ingested',dict(value,eid=999))
    with pytest.raises(Exception,match='recipient'):a.backend.read(dict(a.binding,agent_id=b.agent),a.key,'accepted')
    ns=a.scope.runtime_scope.legacy_source_namespace_id.bytes
    with a.backend.opened() as c:
        peer=c.execute("SELECT operation_id FROM he_stage WHERE namespace=? AND stage='ingested'",(b.scope.runtime_scope.legacy_source_namespace_id.bytes,)).fetchone()[0]
        original=c.execute("SELECT operation_id FROM he_stage WHERE namespace=? AND stage='ingested'",(ns,)).fetchone()[0]
        c.execute("UPDATE he_stage SET operation_id=? WHERE namespace=? AND stage='ingested'",(peer,ns))
        try:
            with pytest.raises(Exception,match='another recipient'):a._read('ingested')
        finally:c.execute("UPDATE he_stage SET operation_id=? WHERE namespace=? AND stage='ingested'",(original,ns))
    assert a._read('ingested')==value
    close_public_runtime(root)
    tracker=root/'workspaces'/WS/'collective/reingest_log.jsonl';tracker.write_text('{}\n')
    with pytest.raises(Exception,match='file set changed'):create_public_runtime(root,cfg)

def test_prepared_compound_lookup_owns_its_read_phase(continued,monkeypatch):
    root,rt,cfg=continued;rt=select(root,cfg);event=sources(rt)
    peer=states(rt)['builder'];original=rt._executor._receipts.write_prepared
    class Interrupted(BaseException):pass
    def stop(*args,**kwargs):
        result=original(*args,**kwargs)
        raise Interrupted('committed echo PREPARED')
    with monkeypatch.context() as m:
        m.setattr(rt._executor._receipts,'write_prepared',stop)
        with pytest.raises(Interrupted):rt.reingest_convergence(WS,'researcher',event['event_id'])
    saved=states(rt);close_public_runtime(root)
    from torment_service.substrate.native_public_ingest_executor import NativePublicIngestExecutor
    with monkeypatch.context() as m:
        m.setattr(NativePublicIngestExecutor,'_prepare',lambda *a,**k:pytest.fail('repeated cognition'))
        rt=create_public_runtime(root,cfg)
    assert states(rt)==saved and states(rt)['builder']==peer
    assert not rt.reingest_convergence(WS,'researcher',event['event_id'])['eligible']
    assert states(rt)==saved
    rt.ingest(**request('researcher','after-prepared-echo',step=6))
