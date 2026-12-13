"""R04 owner connection; existing proposal behavior, not new admission policy."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import pytest
from torment_service.identity import IdentityStore
from torment_service.external_owner_json import ExternalOwnerConflict,owner_bytes
from torment_service.substrate.genesis_recovery import recover_active_native_genesis
from torment_service.substrate.admitted_runtime import owner_operation
from torment_service.substrate.errors import SubstrateConfigurationError
from torment_service.substrate.native_public_ingest_executor import NativePublicIngestRequest
from torment_service.substrate.native_public_mutation_receipts import PublicMutationReceiptError
from test_native_genesis_external_owners import expected_identity
from _proposal_identity_fixture import setup,open_runtime,request,identity_path,proposals,local_request,public

KEYS=('auto_propose_window_start_ts','auto_propose_window_count','auto_propose_last_ts')
COUNTERS=dict(zip(KEYS,(1000,2,1005)))
def save(tmp,name,value):
    (tmp/(name+'.json')).write_text(json.dumps(value,indent=2,default=lambda v:v.tolist() if hasattr(v,'tolist') else str(v))+'\n',encoding='utf-8')
def call(home,rt,mode,q):
    with local_request(home,mode):return rt.ingest(**q)

@pytest.mark.parametrize('mode',['standard','fast-solo'])
@pytest.mark.parametrize('coupling',['read_only','propose','sync'])
def test_public_proposal_counters_query_and_followup(tmp_path,mode,coupling):
    home,cfg,intent=setup(tmp_path,mode=mode,coupling=coupling);rt=open_runtime(home,cfg,mode)
    original=json.loads(identity_path(home).read_text());q=request()
    try:
        first=call(home,rt,mode,q);assert first['stored']
        after=json.loads(identity_path(home).read_text());rows=proposals(home)
        assert IdentityStore.stable_identity_projection(IdentityStore.identity_from_strict_json(owner_bytes(after),allow_runtime_overlay=True))=={k:original[k] for k in ('workspace_id','agent_id','seed','created_ts')}
        if coupling=='read_only':assert not rows and not(set(KEYS)&set(after['overlay']))
        else:
            assert len(rows)==1 and first['proposal_id']==rows[0]['proposal_id']
            assert after['overlay']['auto_propose_window_count']==1
            assert after['overlay']['auto_propose_window_start_ts']==after['overlay']['auto_propose_last_ts']
        persisted=identity_path(home).read_bytes()
        assert call(home,rt,mode,q)==first and identity_path(home).read_bytes()==persisted
        followup=call(home,rt,mode,request('followup','A related follow-up observation was recorded.'))
        with local_request(home,mode):answer=rt.query('workspace','agent','research observation')
        assert answer['results']
        save(tmp_path,'public',dict(original=original,first=first,followup=followup,query=answer,identity=after,proposals=rows))
    finally:public.close_public_runtime(home)
    with local_request(home,mode):assert recover_active_native_genesis(data_root=home) is not None

@pytest.mark.parametrize('values',[{},COUNTERS,{k:float(v) for k,v in COUNTERS.items()},{KEYS[1]:0}])
def test_closed_runtime_fields_and_exact_initialization(tmp_path,values):
    ident=expected_identity();raw=ident.to_dict();raw['overlay'].update(values)
    result=IdentityStore.identity_from_strict_json(owner_bytes(raw),allow_runtime_overlay=True)
    assert result.to_dict()==raw
    store=IdentityStore(str(tmp_path));store.create_or_verify_for_onboarding(ident)
    path=Path(store._path(ident.workspace_id,ident.agent_id));path.write_bytes(owner_bytes(raw))
    before=path.read_bytes();assert store.verify_stable_for_onboarding(ident).to_dict()==raw
    if values:
        with pytest.raises(ExternalOwnerConflict):store.create_or_verify_for_onboarding(result)
        with pytest.raises(ExternalOwnerConflict):IdentityStore.identity_from_strict_json(owner_bytes(raw))
    assert path.read_bytes()==before

@pytest.mark.parametrize('key',KEYS)
@pytest.mark.parametrize('bad',[-1,1.25,True,'2',None,float('nan'),float('inf')])
def test_malformed_counters_refused(key,bad):
    raw=expected_identity().to_dict();raw['overlay'][key]=bad
    with pytest.raises(ExternalOwnerConflict):IdentityStore.identity_from_strict_json(json.dumps(raw).encode(),allow_runtime_overlay=True)

@pytest.mark.parametrize('change',['unknown','missing','bool_initial'])
def test_runtime_overlay_remains_closed(change):
    raw=expected_identity().to_dict()
    if change=='unknown':raw['overlay']['unimplemented_counter']=1
    elif change=='missing':raw['overlay'].pop('decay_scale')
    else:raw['overlay']['decay_scale']=True
    with pytest.raises(ExternalOwnerConflict):IdentityStore.identity_from_strict_json(owner_bytes(raw),allow_runtime_overlay=True)

def test_live_identity_write_validation_and_owner_isolation(tmp_path):
    home,cfg,intent=setup(tmp_path,mode='fast-solo');rt=open_runtime(home,cfg,'fast-solo')
    try:
        call(home,rt,'fast-solo',request());store=rt.cognition_fabric.ident_store
        loaded=store.load('workspace','agent');assert type(loaded.overlay[KEYS[1]]) is float
        with local_request(home,'fast-solo'),owner_operation(rt.native_owner,'workspace','agent',kind='write'):
            store.save(loaded) # Existing loader's integral floats remain lawful.
            before=identity_path(home).read_bytes()
            mutations=[]
            bad=deepcopy(loaded);bad.overlay[KEYS[1]]=0.5;mutations.append((store,bad))
            bad=deepcopy(loaded);bad.overlay['unrecognized']=1;mutations.append((store,bad))
            bad=deepcopy(loaded);bad.seed['coupling_mode']='read_only';mutations.append((store,bad))
            bad=deepcopy(loaded);bad.agent_id='other-agent';mutations.append((store,bad))
            other=IdentityStore(str(tmp_path/'other-home'));mutations.append((other,deepcopy(loaded)))
            for selected,bad in mutations:
                with pytest.raises((ExternalOwnerConflict,SubstrateConfigurationError)):selected.save(bad)
                assert identity_path(home).read_bytes()==before
            assert not list((tmp_path/'other-home').rglob('identity.json'))
    finally:public.close_public_runtime(home)

@pytest.mark.parametrize('field',['seed','workspace_id','agent_id','created_ts'])
def test_recovery_refuses_unauthorized_stable_changes(tmp_path,field):
    home,cfg,intent=setup(tmp_path);rt=open_runtime(home,cfg)
    try:call(home,rt,'standard',request())
    finally:public.close_public_runtime(home)
    raw=json.loads(identity_path(home).read_text())
    if field=='seed':raw[field]['coupling_mode']='sync'
    elif field=='created_ts':raw[field]+=1
    else:raw[field]='other'
    identity_path(home).write_bytes(owner_bytes(raw));before=identity_path(home).read_bytes()
    with pytest.raises(Exception):recover_active_native_genesis(data_root=home)
    assert identity_path(home).read_bytes()==before

@pytest.mark.parametrize('mode',['standard','fast-solo'])
@pytest.mark.parametrize('where',['before_append','after_append_before_save'])
def test_interrupted_publication_keeps_separate_recovery_gap(tmp_path,monkeypatch,mode,where):
    # R19 enrolls only new public operations. Keep every original R04 gap
    # assertion against the explicit historical reservation contract.
    from torment_service.substrate.native_public_mutation_receipts import NativePublicMutationReceiptStore
    reserve = NativePublicMutationReceiptStore.reserve
    def historical(self, **kwargs):
        kwargs['general_proposal_recovery'] = False
        return reserve(self, **kwargs)
    monkeypatch.setattr(NativePublicMutationReceiptStore, 'reserve', historical)
    from torment_service.proposals import ProposalRegistry
    home,cfg,intent=setup(tmp_path,mode=mode);rt=open_runtime(home,cfg,mode);q=request()
    original_submit=ProposalRegistry.submit;original_save=IdentityStore.save
    def fail_submit(self,*a,**kw):raise RuntimeError('R04 injected before registry append')
    def fail_save(self,ident):
        if KEYS[1] in ident.overlay:raise RuntimeError('R04 injected after registry append before identity save')
        return original_save(self,ident)
    try:
        with monkeypatch.context() as patch:
            if where=='before_append':patch.setattr(ProposalRegistry,'submit',fail_submit)
            else:patch.setattr(IdentityStore,'save',fail_save)
            with pytest.raises(RuntimeError):call(home,rt,mode,q)
        pending=proposals(home);identity_before=json.loads(identity_path(home).read_text())
        assert len(pending)==(0 if where=='before_append' else 1)
        assert not(set(KEYS)&set(identity_before['overlay']))
    finally:public.close_public_runtime(home)
    rt=open_runtime(home,cfg,mode)
    try:
        result=call(home,rt,mode,q);rows=proposals(home)
        # Preserve the separate existing publication gap rather than adding
        # operation IDs/deduplication/transactions in this identity repair.
        assert len(rows)==(1 if where=='before_append' else 2)
        assert result['proposal_id']==rows[-1]['proposal_id']
        assert json.loads(identity_path(home).read_text())['overlay'][KEYS[1]]==1
        before=identity_path(home).read_bytes();assert call(home,rt,mode,q)==result
        assert proposals(home)==rows and identity_path(home).read_bytes()==before
        save(tmp_path,'interrupted',dict(where=where,identity_before=identity_before,pending=pending,after=rows,result=result))
    finally:public.close_public_runtime(home)

def test_original_rate_window_gap_and_domain_override(monkeypatch):
    from torment_service import fabric
    from torment_service.domain_policies import DEFAULT_DOMAIN_POLICIES
    policy=dict(DEFAULT_DOMAIN_POLICIES['personal']);ident=expected_identity();clock=[1000]
    monkeypatch.setattr(fabric,'_now_ts',lambda:clock[0])
    def allowed(p=policy,created='motif',promotion=1.,strength=1.,confidence=1.,tri=None):
        return fabric._proposal_allowed(ident,p,created,promotion,strength,confidence,tri)
    assert allowed();before=dict(ident.overlay);clock[0]=1004;assert not allowed() and ident.overlay==before
    clock[0]=1005;assert allowed()
    for i in range(2,12):clock[0]=1000+5*i;assert allowed()
    assert ident.overlay[KEYS[1]]==12;before=dict(ident.overlay)
    clock[0]=1600;assert not allowed() and ident.overlay==before # strict >600, not >=600
    clock[0]=1601;assert allowed() and ident.overlay[KEYS[1]]==1 and ident.overlay[KEYS[0]]==1601
    # Domain override remains authoritative; no production policy is changed.
    ident=expected_identity();override=dict(policy,auto_propose_max_per_window=2,auto_propose_min_gap_s=7)
    clock[0]=2000;assert allowed(override);clock[0]=2006;assert not allowed(override)
    clock[0]=2007;assert allowed(override);clock[0]=2014;assert not allowed(override)

def test_original_novelty_signal_and_tri_modulation(monkeypatch):
    from torment_service import fabric
    from torment_service.domain_policies import DEFAULT_DOMAIN_POLICIES
    monkeypatch.setattr(fabric,'_now_ts',lambda:1000)
    p=dict(DEFAULT_DOMAIN_POLICIES['personal'])
    def allowed(policy=p,created='motif',promotion=0.,strength=0.,confidence=0.,mult=1.,novelty=.5):
        ident=expected_identity();ident.overlay['novelty_bias']=novelty
        return fabric._proposal_allowed(ident,policy,created,promotion,strength,confidence,{'proposal_mult':mult})
    assert not allowed(created=None,promotion=.879) and allowed(created=None,promotion=.88)
    assert not allowed(policy=dict(p,auto_propose_require_novelty=True),created=None,promotion=1.)
    assert allowed(policy=dict(p,auto_propose_require_novelty=True),created=None,promotion=1.,novelty=.55)
    assert allowed(promotion=.7) and not allowed(promotion=.699)
    assert allowed(strength=.75,confidence=.55) and not allowed(strength=.75,confidence=.549)
    assert not allowed(promotion=.7,mult=1.1) and allowed(promotion=.7,mult=.9)
    assert allowed(promotion=.63,mult=-9)==allowed(promotion=.63,mult=.9)
    assert allowed(promotion=.77,mult=9)==allowed(promotion=.77,mult=1.1)
