"""R19 publication faults through the admitted R04 public application fixture."""
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace
import json,time
import pytest
from _proposal_identity_fixture import setup,open_runtime,request,identity_path,proposals,public
from test_proposal_publication_recovery import call,plans,raw_identity,dump,isolate_factory
from torment_service.substrate import native_general_proposal as gp
from torment_service import atomic_publication as atomic
from torment_service.proposals import ProposalRegistry

@pytest.mark.parametrize('target',['identity.json','proposals.jsonl'])
@pytest.mark.parametrize('when',['before','after'])
def test_physical_replacement_interruption(tmp_path,monkeypatch,target,when):
    home,cfg,_=setup(tmp_path);rt=open_runtime(home,cfg);q=request()
    registry=ProposalRegistry(str(home),'workspace','personal')
    Path(registry.path).write_bytes(b'\n')
    original=identity_path(home).read_bytes();actual=atomic.os.replace;hit=[]
    def cut(src,dst):
        if Path(dst).name==target:
            hit.append(str(dst))
            if when=='after':actual(src,dst)
            raise OSError('physical publication interruption')
        return actual(src,dst)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(atomic.os,'replace',cut)
            with pytest.raises(OSError,match='physical publication'):call(home,rt,'standard',q)
        assert hit
        frozen=plans(rt)[0];at_cut=raw_identity(home)
        expected=(target=='identity.json' and when=='after')
        assert ('auto_propose_window_count' in at_cut['overlay'])==expected
        if not expected:assert identity_path(home).read_bytes()==original
    finally:public.close_public_runtime(home)
    rt=open_runtime(home,cfg)
    try:
        result=call(home,rt,'standard',q)
        assert result['proposal_id']==frozen['proposal_id'] and len(registry.apply_events())==1
        assert raw_identity(home)['overlay']['auto_propose_window_count']==1
        assert Path(registry.path).read_bytes().startswith(b'\n')
        dump(tmp_path,'physical',dict(target=target,when=when,plan=frozen,cut=at_cut,final=raw_identity(home),result=result))
    finally:public.close_public_runtime(home)

def test_declared_domains_and_independent_owner_counters(tmp_path,monkeypatch):
    from test_h2b_native_genesis_v2 import roster_payload,run_driver
    from torment_service.substrate.genesis_onboarding import NativeGenesisOnboardingRequest,prepare_intent_plan
    from torment_service.substrate.genesis_recovery import recover_active_native_genesis
    from torment_service.domain_policy_setup import prepare_policy_setup,execute_policy_setup
    from torment_service.identity import IdentityStore
    # Existing Character-disabled v2 engineering roster; unmodified research
    # fallback policy for its two declared domains (zeta and alpha).
    home=tmp_path/'root';value=roster_payload(home,modes=(False,False))
    for agent in value['agents']:agent['identity_seed']['coupling_mode']='propose'
    path=tmp_path/'intent.json'
    intent=prepare_intent_plan(NativeGenesisOnboardingRequest.from_payload(value),intent_path=path)
    run_driver(intent,path)
    policy=dict(data_root=home,workspace_id='workspace',posture='hivemind_initial_v1',request_path=tmp_path/'policy.json')
    prepare_policy_setup(**policy);execute_policy_setup(**policy)
    cfg=public.PublicRuntimeConfiguration(recover_active_native_genesis(data_root=home).completion.qualified_deployment_profile)
    rt=open_runtime(home,cfg)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(gp,'_stage',lambda name,p:(_ for _ in ()).throw(RuntimeError('cut')) if name=='REGISTRY' else None)
            with pytest.raises(RuntimeError,match='cut'):call(home,rt,'standard',dict(request('zeta'),agent_id='agent-0',domain_id='zeta'))
        frozen=plans(rt)[0]
        remaining=frozen['after']['auto_propose_last_ts']+10-time.time()
        if remaining>0:time.sleep(remaining+.03)
        # One native private motif domain is admitted per agent. Preserve that
        # existing boundary rather than manufacture an unsupported cross-domain
        # general-proposal operation to satisfy the provisional design matrix.
        with pytest.raises(Exception,match='private ingest domain differs'):
            call(home,rt,'standard',dict(request('alpha'),agent_id='agent-0',domain_id='alpha',supplied_embedding=[0.,1.,0.]))
        result=call(home,rt,'standard',dict(request('zeta-next'),agent_id='agent-0',domain_id='zeta',supplied_embedding=[0.,1.,0.]))
        assert result['proposal_id'] and result['proposal_id']!=frozen['proposal_id']
        identity=IdentityStore(str(home)).load('workspace','agent-0')
        assert identity.overlay['auto_propose_window_count']==2
        assert len(ProposalRegistry(str(home),'workspace','zeta').apply_events())==2
        assert len(ProposalRegistry(str(home),'workspace','alpha').apply_events())==0
        independent=call(home,rt,'standard',dict(request('owner-1'),agent_id='agent-1',domain_id='alpha'))
        assert independent['proposal_id'] and IdentityStore(str(home)).load('workspace','agent-1').overlay['auto_propose_window_count']==1
        assert IdentityStore(str(home)).load('workspace','agent-0').overlay['auto_propose_window_count']==2
        dump(tmp_path,'two_domains',dict(result=result,independent=independent,plans=plans(rt),identity=identity.overlay))
    finally:public.close_public_runtime(home)

@pytest.mark.parametrize('fault',['policy','registry_missing','registry_failure'])
def test_failure_or_frozen_missing_registry(tmp_path,monkeypatch,fault):
    home,cfg,_=setup(tmp_path);rt=open_runtime(home,cfg);q=request();run=gp.NativeGeneralProposalRecovery._run
    def fail(*a,**kw):raise OSError('controlled '+fault)
    def wrapped(self,context,deps,legacy):
        if fault=='policy':deps=replace(deps,proposal_allowed=fail)
        if fault=='registry_missing':
            deps=replace(deps,workspace=SimpleNamespace(proposals={},domain_policies=deps.workspace.domain_policies))
        return run(self,context,deps,legacy)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(gp.NativeGeneralProposalRecovery,'_run',wrapped)
            if fault=='registry_failure':patch.setattr(ProposalRegistry,'publish_prepared',fail)
            if fault=='registry_missing':
                patch.setattr(gp,'_stage',lambda name,p:fail() if name=='PLAN' else None)
            with pytest.raises(OSError,match='controlled'):call(home,rt,'standard',q)
        frozen=plans(rt)
        assert bool(frozen)==(fault!='policy') and not proposals(home)
        assert 'auto_propose_window_count' not in raw_identity(home)['overlay']
    finally:public.close_public_runtime(home)
    rt=open_runtime(home,cfg)
    try:
        result=call(home,rt,'standard',q)
        if fault=='registry_missing':
            assert result['proposal_id'] is None and not proposals(home)
            assert plans(rt)==frozen and frozen[0]['reason']=='NO_REGISTRY'
            assert 'auto_propose_window_count' not in raw_identity(home)['overlay']
        else:
            assert len(proposals(home))==1
            if frozen:assert result['proposal_id']==frozen[0]['proposal_id']
    finally:public.close_public_runtime(home)

def test_registry_conflicting_uuid_preserves_evidence(tmp_path,monkeypatch):
    home,cfg,_=setup(tmp_path);rt=open_runtime(home,cfg);q=request()
    try:
        with monkeypatch.context() as patch:
            patch.setattr(gp,'_stage',lambda name,p:(_ for _ in ()).throw(RuntimeError('cut')) if name=='REGISTRY' else None)
            with pytest.raises(RuntimeError,match='cut'):call(home,rt,'standard',q)
    finally:public.close_public_runtime(home)
    reg=ProposalRegistry(str(home),'workspace','personal');p=Path(reg.path)
    value=json.loads(p.read_text());value['summary']='Conflicting external row'
    p.write_text(json.dumps(value)+'\n');before=p.read_bytes();identity=identity_path(home).read_bytes()
    rt=open_runtime(home,cfg)
    try:
        with pytest.raises(atomic.PublicationConflict,match='identity differs'):call(home,rt,'standard',q)
        assert p.read_bytes()==before and identity_path(home).read_bytes()==identity
    finally:public.close_public_runtime(home)

def test_interleaved_source_reinforcement_recovers_without_republication(tmp_path,monkeypatch):
    # R25 repairs the failure retained verbatim in the external R19 evidence.
    from test_native_world_operation_recovery import snapshot
    home,cfg,_=setup(tmp_path);rt=open_runtime(home,cfg);q=request('first')
    try:
        with monkeypatch.context() as patch:
            patch.setattr(gp,'_stage',lambda name,p:(_ for _ in ()).throw(RuntimeError('cut')) if name=='REGISTRY' else None)
            with pytest.raises(RuntimeError,match='cut'):call(home,rt,'standard',q)
        first=plans(rt)[0]
        remaining=first['after']['auto_propose_last_ts']+5-time.time()
        if remaining>0:time.sleep(remaining+.03)
        second=call(home,rt,'standard',request('second'))
        assert second['reinforced'] and len(proposals(home))==2
        before=identity_path(home).read_bytes()
        world=snapshot(rt.native_owner);registry=proposals(home)
        recovered=call(home,rt,'standard',q)
        assert recovered['proposal_id']==first['proposal_id']
        assert snapshot(rt.native_owner)==world and proposals(home)==registry
        assert identity_path(home).read_bytes()==before and len(proposals(home))==2
        dump(tmp_path,'recovered_world_interleaving',dict(first=first,second=second,recovered=recovered,world=world,plans=plans(rt)))
    finally:public.close_public_runtime(home)
