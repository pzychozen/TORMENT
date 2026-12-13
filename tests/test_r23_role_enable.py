"""Existing R21/R11 engineering fixture; actual public ingest, no model or persona."""
import copy
import math
import numpy as np
import pytest
from test_r21_lifecycle import setup, reopen, ingest, snapshot, save, DIM
from torment_service.substrate.local_policy import local_request
from torment_service.substrate.native_public_ingest_executor import NativePublicIngestInterruption
from torment_service.roles import dominant_role, role_multipliers
from torment_service.config_view import build_config_view


def vec(i):
    v=np.zeros(DIM,dtype=np.float32);v[0]=.9;v[i]=math.sqrt(.19);return v


def fabric(rt,route):
    return rt.cognition_fabric if route=='native' else rt


@pytest.mark.parametrize('route',['native','legacy'])
@pytest.mark.parametrize('setting,enabled',[(None,True),('1',True),('true',True),('yes',True),('ON',True),
                                         ('0',False),('false',False),('no',False),('off',False)])
def test_declared_inference_switch_at_public_ingest(tmp_path,monkeypatch,route,setting,enabled):
    if setting is None:monkeypatch.delenv('TORMENT_ROLE_ENABLE',raising=False)
    else:monkeypatch.setenv('TORMENT_ROLE_ENABLE',setting)
    root,rt,cfg=setup(tmp_path,route);f=fabric(rt,route)
    try:
      with local_request(root,'fast-solo' if route=='native' else 'standard'):
        before=f.role_store.load('workspace','agent');expected=copy.deepcopy(before)
        text='Simple short concise minimal observation.'
        if enabled:
            # Independent closed-form one-sample update from original alpha/defaults.
            expected.scores={k:.82*v+.18*(k=='minimalist') for k,v in before.scores.items()}
            expected.samples+=1
        outcome=ingest(rt,1,vec(1),key='r23-first',text=text)
        after=f.role_store.load('workspace','agent')
        assert after.samples==expected.samples
        assert after.scores==pytest.approx(expected.scores,rel=0,abs=1e-15)
        result=rt.query('workspace','agent','observation',top_k=8)
        assert result['results']
        assert result['role_context']['samples']==expected.samples
        assert result['role_context']['dominant_role']==dominant_role(after)
        view=build_config_view(active_profile=None,profile_applied={},profile_known=False,data_dir=str(root))
        assert view['effective']['TORMENT_ROLE_ENABLE']['value']==('1' if setting is None else setting)
        save(tmp_path/'roles.json',dict(setting=setting,enabled=enabled,before=before.to_dict(),after=after.to_dict(),outcome=outcome,query=result,config=view))
    finally:rt.close()


@pytest.mark.parametrize('route',['native','legacy'])
def test_disabling_preserves_learned_state_and_reenabling_continues(tmp_path,monkeypatch,route):
    monkeypatch.setenv('TORMENT_ROLE_ENABLE','1');root,rt,cfg=setup(tmp_path,route)
    try:
      with local_request(root,'fast-solo' if route=='native' else 'standard'):
        ingest(rt,1,vec(1),text='plan schedule roadmap')
        store=fabric(rt,route).role_store;before=store.load('workspace','agent')
        path=store._path('workspace','agent');raw=open(path,'rb').read()
        monkeypatch.setenv('TORMENT_ROLE_ENABLE','0')
        ingest(rt,2,vec(2),text='why meaning purpose')
        assert open(path,'rb').read()==raw
        rt.close();rt=reopen(root,cfg)
        ingest(rt,3,vec(3),text='why meaning purpose')
        assert open(path,'rb').read()==raw
        monkeypatch.setenv('TORMENT_ROLE_ENABLE','1')
        ingest(rt,4,vec(4),text='why meaning purpose')
        after=fabric(rt,route).role_store.load('workspace','agent')
        assert after.samples==before.samples+1
        expected={k:.82*v+.18*(k=='reflector') for k,v in before.scores.items()}
        assert after.scores==pytest.approx(expected,rel=0,abs=1e-15)
        save(tmp_path/'transition.json',dict(before=before.to_dict(),after=after.to_dict()))
    finally:rt.close()


@pytest.mark.parametrize('enabled',[False,True])
def test_prepared_retry_preserves_original_role_decision(tmp_path,monkeypatch,enabled):
    monkeypatch.setenv('TORMENT_ROLE_ENABLE','1' if enabled else '0')
    root,rt,cfg=setup(tmp_path,'native');seen=[]
    try:
      with local_request(root,'fast-solo'):
        execute=rt._executor.execute
        def interrupt(request,**kw):return execute(request,_test_interrupt_after='PREPARED',**kw)
        monkeypatch.setattr(rt._executor,'execute',interrupt)
        with pytest.raises(NativePublicIngestInterruption):ingest(rt,1,vec(1),key='r23-prepared',text='Simple short minimal')
        before=rt.cognition_fabric.role_store.load('workspace','agent')
        assert before.samples==int(enabled)
        rt.close();rt=reopen(root,cfg)
        configuration=rt._executor._post_write_configuration
        def observe(p):
            value=configuration(p);seen.append(dict(value.derived_runtime_template.role_multiplier));return value
        monkeypatch.setattr(rt._executor,'_post_write_configuration',observe)
        monkeypatch.setenv('TORMENT_ROLE_ENABLE','0' if enabled else '1')
        result=ingest(rt,1,vec(1),key='r23-prepared',text='Simple short minimal')
        assert seen==[role_multipliers(dominant_role(before))]
        assert rt.cognition_fabric.role_store.load('workspace','agent').to_dict()==before.to_dict()
        state=snapshot(rt,'native')
        assert ingest(rt,1,vec(1),key='r23-prepared',text='Simple short minimal')==result
        assert snapshot(rt,'native')==state
        assert rt.cognition_fabric.role_store.load('workspace','agent').to_dict()==before.to_dict()
        save(tmp_path/'recovery.json',dict(enabled=enabled,roles=before.to_dict(),captured=seen,result=result,state=state))
    finally:rt.close()


@pytest.mark.parametrize('route',['native','legacy'])
@pytest.mark.parametrize('enabled',[False,True])
def test_inference_option_reaches_existing_anchor_cadence(tmp_path,monkeypatch,route,enabled):
    monkeypatch.setenv('TORMENT_ROLE_ENABLE','1' if enabled else '0')
    root,rt,cfg=setup(tmp_path,route);counts=[]
    try:
      with local_request(root,'fast-solo' if route=='native' else 'standard'):
        for i,step in enumerate([1,2,3,4,5,53,54,73,74],1):
            ingest(rt,step,vec(i),key=f'r23-cadence-{i}',text=f'Simple short concise minimal observation {i}.')
            state=snapshot(rt,route)
            payloads=[v['payload'] if route=='native' else v for v in state['sources'].values()]
            counts.append(sum(p.get('type')=='identity_anchor' for p in payloads))
        # Default explorer cadence is 3/48; inferred minimalist is 4/70.
        assert counts==([0,0,0,1,1,1,1,1,2] if enabled else [0,0,1,1,1,2,2,2,2])
        assert fabric(rt,route).role_store.load('workspace','agent').samples==(9 if enabled else 0)
        save(tmp_path/'cadence.json',dict(enabled=enabled,counts=counts,state=state))
    finally:rt.close()
