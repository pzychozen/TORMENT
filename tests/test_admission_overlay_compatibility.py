"""Existing optional admission configuration through native owners and R19."""
from copy import deepcopy
from pathlib import Path
import json,math
import pytest
from torment_service.identity import IdentityStore,DEFAULT_AGENT_OVERLAY
from torment_service.external_owner_json import ExternalOwnerConflict,owner_bytes
from torment_service.substrate.admitted_runtime import owner_operation
from torment_service.substrate.genesis_recovery import recover_active_native_genesis
from torment_service.substrate import native_general_proposal as gp
from _proposal_identity_fixture import setup,open_runtime,request,identity_path,proposals,local_request,public
from test_native_genesis_external_owners import expected_identity
from test_proposal_publication_recovery import call,plans,ledger,raw_identity,dump,isolate_factory

def change_overlay(home,rt,mode,**values):
    store=rt.cognition_fabric.ident_store;identity=store.load('workspace','agent')
    identity.overlay.update(values)
    with local_request(home,mode),owner_operation(rt.native_owner,'workspace','agent',kind='write'):
        store.save(identity)

@pytest.mark.parametrize('band',[None,-.1,0,.08,1.5])
def test_existing_optional_runtime_schema_and_unchanged_initial_contract(tmp_path,band):
    identity=expected_identity();original=identity.to_dict();raw=deepcopy(original)
    raw['overlay']['write_threshold']=1.0
    if band is not None:raw['overlay']['write_band']=band
    decoded=IdentityStore.identity_from_strict_json(owner_bytes(raw),allow_runtime_overlay=True)
    assert decoded.to_dict()==raw
    assert DEFAULT_AGENT_OVERLAY['write_threshold']==.45 and 'write_band' not in DEFAULT_AGENT_OVERLAY
    if band is None:assert IdentityStore.identity_from_strict_json(owner_bytes(raw)).to_dict()==raw
    else:
        with pytest.raises(ExternalOwnerConflict):IdentityStore.identity_from_strict_json(owner_bytes(raw))
        with pytest.raises(ValueError):IdentityStore(str(tmp_path/'new')).create('workspace','agent',initial_overlay={'write_band':band})
    store=IdentityStore(str(tmp_path));store.create_or_verify_for_onboarding(identity)
    path=Path(store._path(identity.workspace_id,identity.agent_id))
    path.write_bytes(owner_bytes(raw));before=path.read_bytes()
    assert store.verify_stable_for_onboarding(identity).to_dict()==raw and path.read_bytes()==before

@pytest.mark.parametrize('key',['write_threshold','write_band'])
@pytest.mark.parametrize('bad',[True,'0.08',None,{},float('nan'),float('inf')])
def test_invalid_admission_overrides_remain_rejected(key,bad):
    raw=expected_identity().to_dict();raw['overlay'][key]=bad
    with pytest.raises(ExternalOwnerConflict):IdentityStore.identity_from_strict_json(json.dumps(raw).encode(),allow_runtime_overlay=True)

@pytest.mark.parametrize('mode',['standard','fast-solo'])
@pytest.mark.parametrize('accept',[True,False])
def test_actual_probability_and_frozen_admission_survive_publication_recovery(tmp_path,monkeypatch,mode,accept):
    import _proposal_identity_fixture as fixture
    declaration=fixture.request_payload
    def explicit_initial_override(*a,**kw):
        value=declaration(*a,**kw);value['agent']['initial_overlay']['write_threshold']=1.0;return value
    monkeypatch.setattr(fixture,'request_payload',explicit_initial_override)
    home,cfg,_=setup(tmp_path,mode=mode);rt=open_runtime(home,cfg,mode);q=request('original-e\u0301')
    original=raw_identity(home);prepared=[];draws=[]
    assert original['overlay']['write_threshold']==1.0 and 'write_band' not in original['overlay']
    try:
        change_overlay(home,rt,mode,write_band=.1)
        prepare=rt._executor._prepare
        def capture(req):
            value=prepare(req);prepared.append(value);return value
        def draw(p):draws.append(p);return accept
        def cut(stage,plan):
            if stage==('REGISTRY' if accept else 'PLAN'):raise RuntimeError('overlay publication cut')
        with monkeypatch.context() as patch:
            patch.setattr(rt._executor,'_prepare',capture)
            patch.setattr('torment_service.fabric.random_chance',draw)
            patch.setattr(gp,'_stage',cut)
            with pytest.raises(RuntimeError,match='overlay publication cut'):call(home,rt,mode,q)
        assert len(prepared)==len(draws)==1
        p=prepared[0];threshold=float(p.tri_mod.get('write_mult',1.0))
        assert p.write_intent and threshold-.1<=p.strength<threshold
        expected=((p.strength-(threshold-.1))/.1)*(1+.20*math.tanh(float(p.tri_mod.get('survival_steps',0))/80))*(1-.30*float(p.tri_mod.get('tearing_risk',0)))
        assert math.isclose(draws[0],min(1.,max(0.,expected)),rel_tol=0,abs_tol=2e-15)
        assert p.allow_write is accept
        frozen=plans(rt);rows=proposals(home)
        assert len(frozen)==1 and len(rows)==int(accept)
    finally:public.close_public_runtime(home)
    # A legitimate later overlay edit is not part of the frozen proposal
    # counter transition. Recovery must preserve it and not rerun admission.
    store=IdentityStore(str(home));identity=store.load('workspace','agent')
    identity.overlay.update(write_threshold=1.1,write_band=.2);store.save(identity)
    rt=open_runtime(home,cfg,mode)
    try:
        with monkeypatch.context() as patch:
            def forbidden(*a,**kw):raise AssertionError('recovery repeated preparation or randomness')
            patch.setattr(rt.cognition_fabric.kernel,'process',forbidden)
            patch.setattr('torment_service.fabric.random_chance',forbidden)
            recovered=call(home,rt,mode,q)
        after=raw_identity(home)
        assert after['overlay']['write_threshold']==1.1 and after['overlay']['write_band']==.2
        assert {k:after[k] for k in ['workspace_id','agent_id','seed','created_ts']}=={k:original[k] for k in ['workspace_id','agent_id','seed','created_ts']}
        assert recovered['stored'] is accept and plans(rt)==frozen and proposals(home)==rows
        if accept:
            assert recovered['proposal_id']==frozen[0]['proposal_id']
            for k,v in frozen[0]['after'].items():assert after['overlay'][k]==v
        else:assert recovered['proposal_id'] is None
        before=identity_path(home).read_bytes();receipts=ledger(rt)
        assert call(home,rt,mode,q)==recovered and ledger(rt)==receipts and identity_path(home).read_bytes()==before
        with local_request(home,mode):
            query=rt.query('workspace','agent','research observation')
            assert bool(query['results']) is accept
        dump(tmp_path,'admission',dict(mode=mode,accepted=accept,strength=p.strength,tri_mod=dict(p.tri_mod),probability=draws[0],independent_probability=expected,original=original,identity=after,plan=frozen,result=recovered,query=query))
    finally:public.close_public_runtime(home)
    with local_request(home,mode):assert recover_active_native_genesis(data_root=home)

def test_live_runtime_write_keeps_unknown_fields_and_owner_changes_rejected(tmp_path):
    home,cfg,_=setup(tmp_path,mode='fast-solo');rt=open_runtime(home,cfg,'fast-solo')
    try:
        change_overlay(home,rt,'fast-solo',write_threshold=1.0,write_band=.1)
        store=rt.cognition_fabric.ident_store;good=store.load('workspace','agent');before=identity_path(home).read_bytes()
        with local_request(home,'fast-solo'),owner_operation(rt.native_owner,'workspace','agent',kind='write'):
            for field,value in [('write_band',True),('unrecognized_band',.2)]:
                bad=deepcopy(good);bad.overlay[field]=value
                with pytest.raises(ExternalOwnerConflict):store.save(bad)
                assert identity_path(home).read_bytes()==before
        assert IdentityStore.stable_identity_projection(good)==IdentityStore.stable_identity_projection(store.read_strict_for_onboarding('workspace','agent',allow_runtime_overlay=True))
    finally:public.close_public_runtime(home)

@pytest.mark.parametrize('mode',['standard','fast-solo'])
def test_cold_process_recovery_and_completed_replay(tmp_path,mode):
    import sys,os,subprocess,torment_service
    helper=Path(__file__).with_name('_admission_overlay_restart.py')
    env=dict(os.environ,PYTHONPATH=os.pathsep.join([str(Path(torment_service.__file__).parents[1]),str(helper.parent)]),PYTHONDONTWRITEBYTECODE='1')
    for phase,expected in [('prepare',73),('recover',0),('replay',0)]:
        child=subprocess.run([sys.executable,str(helper),phase,str(tmp_path),mode],env=env,capture_output=True,text=True,timeout=120)
        (tmp_path/(phase+'.stdout.txt')).write_text(child.stdout);(tmp_path/(phase+'.stderr.txt')).write_text(child.stderr)
        assert child.returncode==expected,child.stdout+'\n'+child.stderr
    pids=[json.loads((tmp_path/(phase+'.json')).read_text())['pid'] for phase in ['prepared','recover','replay']]
    assert len(set(pids))==3 and os.getpid() not in pids
