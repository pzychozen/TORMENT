"""Original-kernel integration; existing authorized engineering owners only."""
import json
from copy import deepcopy
import pytest
from test_original_numerical_continuity import continued,runtime,request
from torment_service.reflection_host import install,ReflectionRequest
from torment_service.request_context import RequestContext
from torment_service.numerical_continuity import snapshot
from torment_service.public_runtime import close_public_runtime,create_public_runtime

def context(agent='researcher'):
    return RequestContext(client_id='qualified-reflection-test',trust_tier=.6,workspace_id='repair_hive',agent_id=agent)

@pytest.fixture
def reflected(continued,monkeypatch):
    root,rt,cfg=continued
    monkeypatch.setenv('TORMENT_DREAMING_ENABLE','1')
    monkeypatch.setenv('TORMENT_CONTINUED_THOUGHT_ENABLE','1')
    rt.ingest(**request('researcher','source-a',step=5))
    manager=install(rt)
    try:yield root,rt,cfg,manager
    finally:manager.close()

def invoke(m,agent='researcher',**kw):
    c=m.configs[('repair_hive',agent)]
    return m.handle(ReflectionRequest(workspace_id='repair_hive',agent_id=agent,domain_id=c['private_domain'],**kw),context(agent))

def retained_state(rt):
    import sqlite3,hashlib,pickle
    from pathlib import Path
    with sqlite3.connect(Path(rt.native_owner.authority_facts.core_database_path).as_uri()+'?mode=ro',uri=True) as db:
        digest=hashlib.sha256('\n'.join(db.iterdump()).encode()).hexdigest()
    f=rt.cognition_fabric
    return digest,pickle.dumps((f._srg_relational_ema,f._srg_last_ingest_band_by_agent,f._srg_character_modes))

def test_original_reflection_retention_and_restart(reflected):
    root,rt,cfg,m=reflected
    before=snapshot(rt.cognition_fabric,'repair_hive','researcher')
    other=snapshot(rt.cognition_fabric,'repair_hive','builder')
    retained_before=retained_state(rt)
    prepared=invoke(m,action='prepare',request_id='first')
    assert prepared['status']=='prepared'
    assert retained_state(rt)==retained_before
    assert snapshot(rt.cognition_fabric,'repair_hive','researcher')==before
    result=dict(text='I want to compare the observation with its original source. Unfinished: check the instrument',stop_reason='length',raw_response={'test_fixture':True})
    done=invoke(m,action='complete',request_id='first',result=result)
    assert done['status']=='completed'
    after=snapshot(rt.cognition_fabric,'repair_hive','researcher')
    assert after['model']['step']==before['model']['step']+1
    assert snapshot(rt.cognition_fabric,'repair_hive','builder')==other
    assert result['text'] not in json.dumps(invoke(m,action='inspect'))
    assert result['text'] not in json.dumps(invoke(m,action='preview'))
    assert invoke(m,action='complete',request_id='first',result=result)['replayed']
    assert snapshot(rt.cognition_fabric,'repair_hive','researcher')==after
    m.close();close_public_runtime(root)
    rt=create_public_runtime(root,cfg);m2=install(rt)
    try:
        assert snapshot(rt.cognition_fabric,'repair_hive','researcher')==after
        assert invoke(m2,action='complete',request_id='first',result=result)['replayed']
        again=invoke(m2,action='prepare',request_id='next',continuing=True)
        assert result['text'] in json.dumps(again['messages'])
        assert 'I want to compare' not in json.dumps(invoke(m2,'builder',action='inspect'))
        invoke(m2,action='cancel')
    finally:m2.close()

def test_options_are_independent(monkeypatch):
    from torment_service.reflection_options import configured
    monkeypatch.delenv('TORMENT_DREAMING_ENABLE',raising=False)
    monkeypatch.delenv('TORMENT_CONTINUED_THOUGHT_ENABLE',raising=False)
    assert configured()==dict(dreaming=False,continued_thought=False)
    monkeypatch.setenv('TORMENT_DREAMING_ENABLE','1')
    assert configured()==dict(dreaming=True,continued_thought=False)
    monkeypatch.setenv('TORMENT_DREAMING_ENABLE','yes')
    with pytest.raises(ValueError):configured()


def test_prepared_interruption_recovers_exact_thought(reflected,monkeypatch):
    root,rt,cfg,m=reflected
    invoke(m,action='prepare',request_id='interrupted')
    before=snapshot(rt.cognition_fabric,'repair_hive','researcher')
    other=snapshot(rt.cognition_fabric,'repair_hive','builder')
    result=dict(text='An unfinished comparison: cafe\u0301, telescope and lens.',stop_reason='length',raw_response={'engineering':True})
    execute=rt._executor.execute
    with monkeypatch.context() as patch:
        patch.setattr(rt._executor,'execute',lambda req,**kw:execute(req,_test_interrupt_after='PREPARED',**kw))
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as failure:invoke(m,action='complete',request_id='interrupted',result=result)
        assert failure.value.status_code==503
    after=snapshot(rt.cognition_fabric,'repair_hive','researcher')
    assert after['model']['step']==before['model']['step']+1
    session=m.sessions[('repair_hive','researcher')]
    assert session.state.pending['text']==result['text']
    m.close();close_public_runtime(root)
    from torment_service.substrate.native_public_ingest_executor import NativePublicIngestExecutor
    with monkeypatch.context() as patch:
        patch.setattr(NativePublicIngestExecutor,'_prepare',lambda *a,**k:pytest.fail('Recovery repeated cognition'))
        rt=create_public_runtime(root,cfg);m2=install(rt)
        try:
            assert snapshot(rt.cognition_fabric,'repair_hive','researcher')==after
            assert snapshot(rt.cognition_fabric,'repair_hive','builder')==other
            assert m2.sessions[('repair_hive','researcher')].state.pending is None
            assert invoke(m2,action='complete',request_id='interrupted',result=result)['replayed']
            from torment_service.reflection_memory import occurrences
            rows=occurrences(m2.sessions[('repair_hive','researcher')].client)
            assert len(rows)==1 and rows[0]['candidate']['text']==result['text']
            assert rows[0]['candidate']['raw_response']==result
        finally:m2.close()


def test_privacy_and_exact_request_conflict(reflected):
    from fastapi import HTTPException
    root,rt,cfg,m=reflected
    original=invoke(m,action='prepare',request_id='bound',focus='instrument')
    assert invoke(m,action='prepare',request_id='bound',focus='instrument')['messages']==original['messages']
    with pytest.raises(HTTPException):invoke(m,action='prepare',request_id='bound',focus='changed')
    config=m.configs[('repair_hive','researcher')]
    with pytest.raises(HTTPException):
        m.handle(ReflectionRequest(workspace_id='repair_hive',agent_id='researcher',domain_id='other',action='inspect'),context())
    result=dict(text='PRIVATE-F22-SENTINEL',stop_reason='stop',raw_response={})
    invoke(m,action='complete',request_id='bound',result=result)
    with pytest.raises(HTTPException):invoke(m,action='complete',request_id='bound',result=dict(result,text='changed'))
    from torment_service.reflection_privacy import safe_capture
    assert 'PRIVATE-F22-SENTINEL' not in json.dumps(safe_capture('query',{'hits':[{'summary':result['text'],'character_thought':{'author':'Researcher'}}]}))
    assert 'PRIVATE-F22-SENTINEL' not in json.dumps(invoke(m,action='inspect'))
    assert 'PRIVATE-F22-SENTINEL' not in json.dumps(invoke(m,'builder',action='inspect'))
    config['reflection_options']=dict(dreaming=False,continued_thought=False)
    with pytest.raises(ValueError):invoke(m,action='prepare',request_id='disabled',continuing=True)
    assert invoke(m,action='complete',request_id='bound',result=result)['replayed']
