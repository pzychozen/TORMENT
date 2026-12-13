"""R19 actual admitted general-proposal path; existing R04 engineering fixture."""
from pathlib import Path
import base64,copy,json,sqlite3,time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pytest
from _proposal_identity_fixture import setup,open_runtime,request,identity_path,proposals,local_request,public
from torment_service.identity import IdentityStore
from torment_service.proposals import ProposalRegistry
from torment_service.post_write_runtime import LegacyFabricPostWriteAdapter
from torment_service.substrate import native_general_proposal as gp
from torment_service.substrate.native_public_mutation_receipts import _decode_payload

@pytest.fixture(autouse=True)
def isolate_factory(monkeypatch):
    monkeypatch.setattr(public,'TormentFabric',public.TormentFabric)

def call(home,rt,mode,q):
    with local_request(home,mode):return rt.ingest(**q)

def ledger(rt):
    with sqlite3.connect(str(rt.native_owner.authority_facts.core_database_path)) as c:
        return c.execute('SELECT idempotency_key,canonical_intent_json FROM operations ORDER BY idempotency_key').fetchall()

def plans(rt):return [_decode_payload(v) for k,v in ledger(rt) if k.startswith(gp.PREFIX+':PLAN:')]
def raw_identity(home):return json.loads(identity_path(home).read_text())
def dump(tmp,name,value):
    (tmp/(name+'.json')).write_text(json.dumps(value,indent=2,default=lambda x:x.tolist() if hasattr(x,'tolist') else str(x))+'\n')

@pytest.mark.parametrize('mode',['standard','fast-solo'])
@pytest.mark.parametrize('stage',['BEFORE_PLAN','PLAN','REGISTRY','COUNTERS','APPLIED','BRIDGE','COMPLETE'])
def test_interrupted_original_publication(tmp_path,monkeypatch,mode,stage):
    home,cfg,_=setup(tmp_path,mode=mode);rt=open_runtime(home,cfg,mode);q=request('r19-e\u0301','A native e\u0301 observation and é sign.')
    original=raw_identity(home);original_write=gp.NativeGeneralProposalRecovery._write
    def fail(name,plan):
        if name==stage:raise RuntimeError('R19 interruption '+stage)
    def before(self,value):
        if value['stage']=='PLAN':raise RuntimeError('R19 interruption BEFORE_PLAN')
        return original_write(self,value)
    try:
        with monkeypatch.context() as patch:
            if stage=='BEFORE_PLAN':patch.setattr(gp.NativeGeneralProposalRecovery,'_write',before)
            elif stage=='BRIDGE':patch.setattr(LegacyFabricPostWriteAdapter,'_run_bridges',lambda *a:(_ for _ in ()).throw(RuntimeError('R19 interruption BRIDGE')))
            else:patch.setattr(gp,'_stage',fail)
            if stage=='COMPLETE':first=call(home,rt,mode,q)
            else:
                with pytest.raises(RuntimeError,match='R19 interruption'):call(home,rt,mode,q)
        frozen=plans(rt);rows_before=proposals(home)
        assert len(rows_before)==(0 if stage in ('BEFORE_PLAN','PLAN') else 1)
    finally:public.close_public_runtime(home)
    rt=open_runtime(home,cfg,mode)
    try:
        with monkeypatch.context() as patch:
            if stage!='BEFORE_PLAN':
                patch.setattr(gp.NativeGeneralProposalRecovery,'_write',lambda self,v:original_write(self,v) if v['stage']=='APPLIED' else (_ for _ in ()).throw(AssertionError('replanned')))
            result=call(home,rt,mode,q)
        ps=plans(rt);assert len(ps)==1 and ps[0]['proposal_id']==result['proposal_id']
        if frozen:assert ps==frozen
        assert len(proposals(home))==1 and proposals(home)[0]['proposal_id']==result['proposal_id']
        after=raw_identity(home);assert after['overlay']['auto_propose_window_count']==1
        assert {k:v for k,v in after['overlay'].items() if k not in gp._PROPOSAL_RUNTIME_KEYS}==original['overlay']
        assert after['overlay']['auto_propose_last_ts']==ps[0]['after']['auto_propose_last_ts']
        evidence=ledger(rt);identity_bytes=identity_path(home).read_bytes()
        assert call(home,rt,mode,q)==result and ledger(rt)==evidence and identity_path(home).read_bytes()==identity_bytes
        with local_request(home,mode):assert rt.query('workspace','agent','native observation')['results']
        dump(tmp_path,'recovery',dict(stage=stage,mode=mode,original=original,identity=after,proposals=proposals(home),result=result,plans=ps,ledger=evidence))
    finally:public.close_public_runtime(home)

@pytest.mark.parametrize('mode',['standard','fast-solo'])
def test_pending_settled_before_independent_experience(tmp_path,monkeypatch,mode):
    home,cfg,_=setup(tmp_path,mode=mode);rt=open_runtime(home,cfg,mode);q=request('first')
    try:
        with monkeypatch.context() as patch:
            patch.setattr(gp,'_stage',lambda name,p:(_ for _ in ()).throw(RuntimeError('cut')) if name=='REGISTRY' else None)
            with pytest.raises(RuntimeError,match='cut'):call(home,rt,mode,q)
        first=plans(rt)[0]
    finally:public.close_public_runtime(home)
    # Real time, original personal policy's five-second gap; no clock substitution.
    remaining=first['after']['auto_propose_last_ts']+5-time.time()
    if remaining>0:time.sleep(remaining+.03)
    rt=open_runtime(home,cfg,mode)
    try:
        # A new memory leaves the older source intact for the original world
        # registration contract. Interleaved reinforcement is recorded separately.
        second=call(home,rt,mode,dict(request('second'),supplied_embedding=[0.,1.,0.]))
        assert second['proposal_id'] and second['proposal_id']!=first['proposal_id']
        assert len(proposals(home))==2 and raw_identity(home)['overlay']['auto_propose_window_count']==2
        before=identity_path(home).read_bytes();rows=ledger(rt)
        original=call(home,rt,mode,q)
        assert original['proposal_id']==first['proposal_id'] and identity_path(home).read_bytes()==before
        assert len(proposals(home))==2 and raw_identity(home)['overlay']['auto_propose_window_count']==2
        # Completing the older parent may append its missing COMPLETE, not a new child.
        assert len(plans(rt))==2
        dump(tmp_path,'independent',dict(first=first,second=second,original=original,proposals=proposals(home),identity=raw_identity(home),ledger=ledger(rt)))
    finally:public.close_public_runtime(home)

@pytest.mark.parametrize('conflict',[False,True])
def test_preserve_other_identity_fields_and_status(tmp_path,monkeypatch,conflict):
    home,cfg,_=setup(tmp_path);rt=open_runtime(home,cfg);q=request()
    try:
        with monkeypatch.context() as patch:
            patch.setattr(gp,'_stage',lambda name,p:(_ for _ in ()).throw(RuntimeError('cut')) if name=='REGISTRY' else None)
            with pytest.raises(RuntimeError,match='cut'):call(home,rt,'standard',q)
        plan=plans(rt)[0]
    finally:public.close_public_runtime(home)
    store=IdentityStore(str(home));ident=store.load('workspace','agent')
    ident.overlay['shared_trust']=.625  # isolated ordinary overlay change, not a gate/rate change
    if conflict:ident.overlay['auto_propose_window_count']=9
    store.save(ident)
    reg=ProposalRegistry(str(home),'workspace','personal');reg.mark(plan['proposal_id'],'approved','Existing approval remains')
    events=Path(reg.events_path).read_bytes();before=identity_path(home).read_bytes()
    rt=open_runtime(home,cfg)
    try:
        if conflict:
            with pytest.raises(Exception,match='counter predecessor'):call(home,rt,'standard',q)
            assert identity_path(home).read_bytes()==before
        else:
            result=call(home,rt,'standard',q);assert result['proposal_id']==plan['proposal_id']
            assert raw_identity(home)['overlay']['shared_trust']==.625
            assert raw_identity(home)['overlay']['auto_propose_window_count']==1
        assert len(proposals(home))==1 and Path(reg.events_path).read_bytes()==events
        assert reg.apply_events()[plan['proposal_id']].status=='approved'
    finally:public.close_public_runtime(home)

def test_no_proposal_decision_is_frozen(tmp_path,monkeypatch):
    home,cfg,_=setup(tmp_path,coupling='read_only');rt=open_runtime(home,cfg);q=request()
    try:
        with monkeypatch.context() as patch:
            patch.setattr(gp,'_stage',lambda name,p:(_ for _ in ()).throw(RuntimeError('cut')) if name=='PLAN' else None)
            with pytest.raises(RuntimeError,match='cut'):call(home,rt,'standard',q)
        original=plans(rt)
    finally:public.close_public_runtime(home)
    rt=open_runtime(home,cfg)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(gp.NativeGeneralProposalRecovery,'_write',lambda self,v:(_ for _ in ()).throw(AssertionError('replanned')) if v['stage']=='PLAN' else saved(self,v))
            result=call(home,rt,'standard',q)
        assert result['proposal_id'] is None and plans(rt)==original and not proposals(home)
        assert 'auto_propose_window_count' not in raw_identity(home)['overlay']
    finally:public.close_public_runtime(home)

saved=gp.NativeGeneralProposalRecovery._write

def test_distinct_keys_identical_content_and_step(tmp_path):
    home,cfg,_=setup(tmp_path);rt=open_runtime(home,cfg)
    try:
        first=call(home,rt,'standard',request('first'))
        plan=plans(rt)[0];remaining=plan['after']['auto_propose_last_ts']+5-time.time()
        if remaining>0:time.sleep(remaining+.03)
        second=call(home,rt,'standard',request('second'))
        assert second['reinforced'] and second['eid']==first['eid']
        assert first['proposal_id']!=second['proposal_id'] and len(proposals(home))==2
        before=identity_path(home).read_bytes();rows=ledger(rt)
        assert call(home,rt,'standard',request('first'))==first
        assert ledger(rt)==rows and identity_path(home).read_bytes()==before
        dump(tmp_path,'same_content',dict(first=first,second=second,proposals=proposals(home),identity=raw_identity(home)))
    finally:public.close_public_runtime(home)

def test_concurrent_registry_submit_and_recovery(tmp_path):
    registry=ProposalRegistry(str(tmp_path),'workspace','personal')
    p=registry.prepare('agent','Original e\u0301',np.array([1.,0.,0.]),'fact',.9,.9,60.)
    prefix=b'\n';Path(registry.path).write_bytes(prefix)
    def publish(i):
        r=ProposalRegistry(str(tmp_path),'workspace','personal')
        if i%3==0:return r.publish_prepared(p).proposal_id
        return r.submit('other-agent','Distinct '+str(i),np.array([1.,0.,0.]),'fact',.9,.9,60.).proposal_id
    with ThreadPoolExecutor(max_workers=6) as pool:ids=list(pool.map(publish,range(30)))
    rows=[json.loads(x) for x in Path(registry.path).read_text().splitlines() if x.strip()]
    assert len(rows)==21 and len({x['proposal_id'] for x in rows})==21
    assert sum(x['proposal_id']==p.proposal_id for x in rows)==1
    assert Path(registry.path).read_bytes().startswith(prefix)
    registry.mark(p.proposal_id,'rejected','Preserved event');registry.publish_prepared(p)
    assert registry.apply_events()[p.proposal_id].status=='rejected'
