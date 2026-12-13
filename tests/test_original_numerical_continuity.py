"""Original recurrence, admitted public writer, independent authorized owners."""
from copy import deepcopy
import pytest
from test_collective_publication_native_recovery import runtime,request
from torment_service.public_runtime import close_public_runtime,create_public_runtime
from torment_service.numerical_continuity import snapshot

@pytest.fixture
def continued(runtime,monkeypatch):
    root,old,cfg=runtime
    close_public_runtime(root)
    monkeypatch.setenv('TORMENT_NUMERICAL_CONTINUATION','1')
    rt=create_public_runtime(root,cfg)
    return root,rt,cfg

def test_owner_continuation_and_next_evolution(continued):
    root,rt,cfg=continued
    q=request('researcher','first-e\u0301',step=7)
    r=rt.ingest(**q)
    other=snapshot(rt.cognition_fabric,'repair_hive','builder')
    state=snapshot(rt.cognition_fabric,'repair_hive','researcher')
    assert state['model']['step']==1
    assert rt.ingest(**q)==r
    assert snapshot(rt.cognition_fabric,'repair_hive','researcher')==state
    q2=request('researcher','second',step=8,axis=1)
    # Independent original-kernel execution is the numerical reference.
    from torment_service.numerical_continuity import decode
    model,context,timer=decode(state)
    rt.kernel.process(model,q2['text'],runtime_ctx=context)
    from torment_service import checkpoint as cp
    expected=dict(model=cp.serialize_model_state(model),context=cp.serialize_kernel_runtime_context(context))
    close_public_runtime(root);rt=create_public_runtime(root,cfg)
    assert snapshot(rt.cognition_fabric,'repair_hive','researcher')==state
    assert snapshot(rt.cognition_fabric,'repair_hive','builder')==other
    rt.ingest(**q2)
    actual=snapshot(rt.cognition_fabric,'repair_hive','researcher')
    assert {k:actual[k] for k in expected}==expected
    assert snapshot(rt.cognition_fabric,'repair_hive','builder')==other

@pytest.mark.parametrize('cut',['PREPARED','POST_WRITE'])
def test_prepared_restart_without_cognition(continued,monkeypatch,cut):
    root,rt,cfg=continued;q=request('researcher','crash-'+cut,step=10)
    original=rt._executor.execute
    def interrupt(req,**kw):return original(req,_test_interrupt_after=cut,**kw)
    with monkeypatch.context() as m:
        m.setattr(rt._executor,'execute',interrupt)
        with pytest.raises(Exception,match='interrupted'):rt.ingest(**q)
    state=snapshot(rt.cognition_fabric,'repair_hive','researcher')
    close_public_runtime(root)
    from torment_service.substrate.native_public_ingest_executor import NativePublicIngestExecutor
    with monkeypatch.context() as m:
        m.setattr(NativePublicIngestExecutor,'_prepare',lambda *a,**k:pytest.fail('cognition repeated'))
        rt=create_public_runtime(root,cfg)
        assert snapshot(rt.cognition_fabric,'repair_hive','researcher')==state
        rt.ingest(**q)
    rt.ingest(**request('researcher','next-'+cut,step=11))
    assert snapshot(rt.cognition_fabric,'repair_hive','researcher')['model']['step']==2

def test_preparation_uncertainty_refused(continued,monkeypatch):
    root,rt,cfg=continued
    original=rt._executor.execute
    with monkeypatch.context() as m:
        m.setattr(rt._executor,'execute',lambda r,**kw:original(r,_test_interrupt_after='COGNITION_STARTED',**kw))
        with pytest.raises(Exception,match='interrupted'):rt.ingest(**request('researcher','uncertain'))
    close_public_runtime(root)
    with pytest.raises(Exception,match='before recoverable PREPARED'):create_public_runtime(root,cfg)

def test_create_reinforce_no_write_and_saved_enrollment(continued,monkeypatch):
    root,rt,cfg=continued
    results=[]
    for i in range(3):
        q=request('researcher','distinct-'+str(i),step=10)
        if i==2:q['tri_mod']={'write_mult':3.0}  # established public engineering witness
        results.append(rt.ingest(**q))
    assert results[0]['stored'] and results[1]['reinforced'] and not results[2]['stored']
    state=snapshot(rt.cognition_fabric,'repair_hive','researcher')
    assert state['model']['step']==3
    close_public_runtime(root);monkeypatch.delenv('TORMENT_NUMERICAL_CONTINUATION')
    rt=create_public_runtime(root,cfg)
    assert snapshot(rt.cognition_fabric,'repair_hive','researcher')==state
    close_public_runtime(root);monkeypatch.setenv('TORMENT_NUMERICAL_CONTINUATION','0')
    with pytest.raises(Exception,match='cannot reopen'):create_public_runtime(root,cfg)

@pytest.mark.parametrize('cut',['accepted','patched'])
def test_compound_echo_recovery_preserves_zero_timer_and_other_owner(continued,monkeypatch,cut):
    root,rt,cfg=continued
    rt.ingest(**request('researcher','r',step=5));rt.ingest(**request('builder','b',step=8))
    event=rt._get_collective_field('repair_hive').recent_events()[0]
    other=snapshot(rt.cognition_fabric,'repair_hive','builder')
    class ProcessInterrupted(BaseException):pass
    def stop(name):
        if name==cut:raise ProcessInterrupted('echo boundary '+cut)
    with pytest.raises(ProcessInterrupted,match='echo boundary'):
        rt.reingest_convergence('repair_hive','researcher',event['event_id'],_test_boundary=stop)
    before=snapshot(rt.cognition_fabric,'repair_hive','researcher')
    close_public_runtime(root);rt=create_public_runtime(root,cfg)
    after=snapshot(rt.cognition_fabric,'repair_hive','researcher')
    assert after['model']['step']==2
    if cut=='patched':assert before==after
    assert snapshot(rt.cognition_fabric,'repair_hive','builder')==other
    latest=rt._numerical_continuity.states['researcher']
    assert latest['request']['step']==0 and latest['host_step']==5
    rt.ingest(**request('researcher','after-echo',step=6))
    assert snapshot(rt.cognition_fabric,'repair_hive','researcher')['model']['step']==3

def test_authorized_researcher_fast_solo(tmp_path,monkeypatch):
    import json,os,re
    from pathlib import Path
    from torment_service.substrate import genesis_onboarding as g
    from torment_service.substrate.genesis_fence import canonical_genesis_root
    from torment_service.substrate.native_retention_contract import deployment_profile_from_payload
    from torment_service.substrate.local_policy import local_request
    from torment_service.public_runtime import PublicRuntimeConfiguration
    from torment_service import domain_policy_setup
    from torment_service.embeddings import HashEmbedding
    from test_native_genesis_onboarding import run_driver
    p=Path(r'C:\TORMENT\diagnostics\FUNCTIONAL_18_ORIGINAL_CONVERSATION_20261212\final_current')
    for k in tuple(os.environ):
        if k.startswith('TORMENT_'):monkeypatch.delenv(k)
    for k,v in re.findall(r'^set "(\w+)=(.*?)"',(p/'solo.md').read_text(),re.M):
        if k.startswith('TORMENT_') and v and '%' not in v:monkeypatch.setenv(k,v)
    monkeypatch.setenv('TORMENT_EMBED_PROVIDER','hash');monkeypatch.setenv('TORMENT_NUMERICAL_CONTINUATION','1')
    root=tmp_path/'home';payload=json.loads((p/'solo_request.json').read_text())
    payload['data_root_identity']=str(canonical_genesis_root(root))
    for lane in (payload['profile_choice'],payload['representation_lane']):
        prefix='representation_' if lane is payload['profile_choice'] else ''
        lane[prefix+'provider']='hash';lane[prefix+'model']='hash:384:torment'
    intent=g.prepare_intent_plan(g.NativeGenesisOnboardingRequest.from_payload(payload),intent_path=tmp_path/'intent.json')
    result=run_driver(intent,tmp_path/'intent.json',embedder=HashEmbedding())
    policy=dict(data_root=root,workspace_id='researcher',posture='solo_private_v1',request_path=tmp_path/'policy.json')
    domain_policy_setup.prepare_policy_setup(**policy);domain_policy_setup.execute_policy_setup(**policy)
    cfg=PublicRuntimeConfiguration(effective_profile=deployment_profile_from_payload(result['qualified_deployment_profile']))
    q=dict(workspace_id='researcher',agent_id='researcher',text='We compared the telescope observations.',domain_id='personal',step=1,public_mutation_key='first')
    try:
        with local_request(root,'fast-solo'):
            rt=create_public_runtime(root,cfg);rt.ingest(**q)
            state=snapshot(rt.cognition_fabric,'researcher','researcher')
            close_public_runtime(root)
            rt=create_public_runtime(root,cfg)
            assert snapshot(rt.cognition_fabric,'researcher','researcher')==state
            rt.ingest(**dict(q,step=2,public_mutation_key='second'))
            assert snapshot(rt.cognition_fabric,'researcher','researcher')['model']['step']==2
            close_public_runtime(root)
    finally:close_public_runtime(root)
