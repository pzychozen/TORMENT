"""Original R04/R19 public-ingestion fixtures; exact proposal recovery."""
from pathlib import Path
from dataclasses import replace
import json,uuid
import numpy as np
import pytest
from torment_service import proposal_storage
from torment_service.proposals import ProposalRegistry
from torment_service.substrate.proposal_sql import discover
@pytest.fixture(autouse=True)
def restore_factory(monkeypatch):
    from torment_service import public_runtime
    monkeypatch.setattr(public_runtime,'TormentFabric',public_runtime.TormentFabric)
def install_fixture(root,cfg,mode='standard'):
    return proposal_storage.migrate(root,profile=cfg.effective_profile,workspace='workspace',confirm_offline=True)
@pytest.mark.parametrize('mode',['standard','fast-solo'])
@pytest.mark.parametrize('boundary',['PLAN','REGISTRY','COUNTERS','APPLIED'])
def test_r19_actual_ingestion_restart_replay(tmp_path,monkeypatch,mode,boundary):
    from _proposal_identity_fixture import setup as r04,open_runtime,request as query,public,local_request,identity_path
    from torment_service.substrate import native_general_proposal as gp
    root,cfg,_=r04(tmp_path,mode=mode);install_fixture(root,cfg,mode)
    q=query('source-e\u0301','An e\u0301 source with exact attribution.')
    rt=open_runtime(root,cfg,mode)
    frozen=[]
    def stop(name,plan):
        if name==boundary:frozen.append(plan);raise RuntimeError('cut proposal')
    try:
        with monkeypatch.context() as m:
            m.setattr(gp,'_stage',stop)
            with local_request(root,mode),pytest.raises(RuntimeError,match='cut proposal'):rt.ingest(**q)
    finally:public.close_public_runtime(root)

    rt=open_runtime(root,cfg,mode)
    try:
        with local_request(root,mode):result=rt.ingest(**q)
        reg=ProposalRegistry(str(root),'workspace','personal')
        assert len(reg.apply_events())==1 and result['proposal_id']==frozen[0]['proposal_id']
        assert json.loads(identity_path(root).read_text())['overlay']['auto_propose_window_count']==1
        with local_request(root,mode):assert rt.ingest(**q)==result
        backend=discover(root,'workspace')
        with backend.opened() as c:
            assert c.execute('SELECT COUNT(*) FROM pr_payload').fetchone()[0]==1
            assert c.execute('SELECT COUNT(*) FROM pr_registry').fetchone()[0]==1
            assert c.execute('SELECT COUNT(*) FROM pr_recovery WHERE applied=0').fetchone()[0]==0
            from torment_service.substrate.native_public_mutation_receipts import _decode_payload
            plan=_decode_payload(c.execute("SELECT canonical_intent_json FROM operations WHERE operation_kind=?",(gp.PREFIX+'_PLAN',)).fetchone()[0])
            assert 'row_utf8' not in plan and 'embedding' not in plan['binding']
    finally:public.close_public_runtime(root)

def test_concurrent_independent_publication_and_status(tmp_path):
    from _proposal_identity_fixture import setup as r04
    from concurrent.futures import ThreadPoolExecutor
    root,cfg,_=r04(tmp_path);install_fixture(root,cfg)
    reg=ProposalRegistry(str(root),'workspace','personal')
    common=reg.prepare(agent_id='agent',summary='same e\u0301',embedding=np.array([1.,0.,0.]),mtype='belief',confidence=.91,strength=.8)
    def publish(i):
        own=replace(common,proposal_id=str(uuid.uuid4()))
        reg.publish_prepared(common);reg.publish_prepared(own)
        reg.mark(own.proposal_id,'rejected',str(i))
        return own.proposal_id
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids=list(pool.map(publish,range(12)))
    assert len(set(ids))==12 and len(reg.apply_events())==13
    assert reg.list_pending()==[common]
    assert all(p.status=='rejected' for p in reg.get_many(ids).values())
    backend=discover(root,'workspace')
    with backend.opened() as c:
        assert c.execute('SELECT COUNT(*) FROM pr_payload').fetchone()[0]==13
        assert c.execute('SELECT COUNT(*) FROM pr_event').fetchone()[0]==12
        assert 'pr_pending' in str(c.execute("EXPLAIN QUERY PLAN SELECT * FROM pr_registry WHERE workspace=? AND domain_id=? AND effective_status='pending' ORDER BY created_ts,append_order LIMIT 4",('workspace','personal')).fetchall())
        assert 'pr_recovery_order' in str(c.execute('EXPLAIN QUERY PLAN SELECT COALESCE(MAX(plan_order),0)+1 FROM pr_recovery WHERE namespace=?',(bytes(16),)).fetchall())
        assert 'pr_recovery_pending' in str(c.execute('EXPLAIN QUERY PLAN SELECT operation_key FROM pr_recovery INDEXED BY pr_recovery_pending WHERE namespace=? AND applied=0 ORDER BY plan_order',(bytes(16),)).fetchall())

def test_original_completed_r19_cutover_preserves_receipt_bytes(tmp_path,monkeypatch):
    import sqlite3
    from _proposal_identity_fixture import setup,open_runtime,request,public,identity_path
    root,cfg,_=setup(tmp_path);rt=open_runtime(root,cfg)
    q=request('historical-e\u0301');result=rt.ingest(**q);assert result['proposal_id']
    path=rt.native_owner.authority_facts.core_database_path
    reg=ProposalRegistry(str(root),'workspace','personal');before=reg.apply_events();identity=identity_path(root).read_bytes()
    public.close_public_runtime(root)
    with sqlite3.connect(path) as c:receipts=c.execute('SELECT idempotency_namespace_id,idempotency_key,canonical_intent_json FROM operations ORDER BY rowid').fetchall()
    migration=install_fixture(root,cfg);assert migration['counts']['historical_plans']>=1
    with sqlite3.connect(path) as c:assert c.execute('SELECT idempotency_namespace_id,idempotency_key,canonical_intent_json FROM operations ORDER BY rowid').fetchall()==receipts
    rt=open_runtime(root,cfg)
    try:
        assert rt.ingest(**q)==result and reg.apply_events()==before and identity_path(root).read_bytes()==identity
        assert rt.ingest(**dict(request('legitimate-new'),step=8,supplied_embedding=[0.,1.,0.],text='A different signal reaches the copper detector.'))['stored']
    finally:public.close_public_runtime(root)
