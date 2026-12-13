"""R05: real source compression, current governance, public query and assembly."""
from copy import deepcopy
from dataclasses import asdict,replace
from types import SimpleNamespace
from uuid import uuid4
import numpy as np
import pytest
from _deep_governance_fixture import setup,public,change_source,query_and_assemble,deep_fingerprints,reopen,native_owner,save,TEXT,FLAGS
from torment_service.fabric import TormentFabric
from torment_service.governance import filter_llm_facing

@pytest.mark.parametrize('route',['legacy','native'])
def test_application_retrieve_governance_connection(tmp_path,route,monkeypatch):
    from fastapi.testclient import TestClient
    from torment_service import app,fabric
    home,rt,eid,initial=setup(tmp_path,route)
    monkeypatch.setattr(app,'DATA_DIR',str(home));calls=[]
    original=fabric.filter_llm_facing
    def observe(hits,**kwargs):
        result=original(hits,**kwargs);calls.append(deepcopy(dict(hits=hits,result=result)))
        return result
    monkeypatch.setattr(fabric,'filter_llm_facing',observe)
    evidence={'initial':initial}
    try:
        with TestClient(app.app) as client:
            request=dict(workspace_id='workspace',agent_id='agent',query=TEXT,top_k=8,include_assembly_audit=True)
            first=client.post('/retrieve',json=request);assert first.status_code==200
            body=first.json();evidence['eligible']=body
            assert body['assembly_audit']['spirit_return_summary']['any_entered_prompt']
            assert TEXT in body['assembled_text']
            change_source(home,rt,route,eid,{'non_shareable':True},'http-source-change')
            second=client.post('/retrieve',json=request);assert second.status_code==200
            body=second.json();evidence['blocked']=body
            assert not body['assembly_audit']['spirit_return_summary']['any_entered_prompt']
            deep=[h for row in calls for h in row['hits'] if h.get('from_spirit_return')]
            assert any(not h['governance']['non_shareable'] for h in deep)
            assert any(h['governance']['non_shareable'] for h in deep)
            assert all(not(h.get('from_spirit_return') and h['governance']['non_shareable']) for row in calls for h in row['result']['results'])
            if route=='legacy':assert TEXT not in body['assembled_text']
            evidence['filter_calls']=calls
    finally:public.close_public_runtime(home);save(tmp_path/'EVIDENCE.json',evidence)

@pytest.mark.parametrize('route',['legacy','native'])
def test_compression_current_source_filter_and_context(tmp_path,route):
    home,rt,eid,initial=setup(tmp_path,route)
    before=deep_fingerprints(home);assert before
    evidence={'initial':initial,'cases':[]}
    try:
        assert initial['candidate']['route']=='long_path'
        assert initial['candidate']['score']==pytest.approx(.7175)
        assert len(initial['deep_records'])==1 and 'governance' not in initial['deep_records'][0]['metadata']
        for i,flags in enumerate(({}, {'non_shareable':True}, {'collective_export_blocked':True},
                                 {'protected':True,'collective_reingest_blocked':True,'decay_accelerated':True}, {})):
            if i:change_source(home,rt,route,eid,flags,'source-'+str(i))
            result=query_and_assemble(rt);hits=result['query']['results']
            evidence['cases'].append(dict(flags=flags,**result))
            if flags.get('non_shareable'):
                assert hits==[] and TEXT not in result['assembly']['assembled_text']
            else:
                assert len(hits)==1 and hits[0]['eid']==eid
                h=hits[0];assert h['from_spirit_return'] and TEXT in result['assembly']['assembled_text']
                assert h['governance']=={name:flags.get(name,False) for name in FLAGS}
                assert h['authority_status']=={'authoritative':False,'requires_rehydration':True,'role':'retrieval_echo'}
                # The copied readout is not a mutable alias into the source or deep record.
                h['governance']['non_shareable']=True
            assert deep_fingerprints(home)==before
        public.close_public_runtime(home);rt=reopen(home,route)
        result=query_and_assemble(rt);assert len(result['query']['results'])==1
        assert not result['query']['results'][0]['governance']['non_shareable']
        assert deep_fingerprints(home)==before
        evidence['reopen']=result
    finally:
        public.close_public_runtime(home);save(tmp_path/'EVIDENCE.json',evidence)

@pytest.mark.parametrize('wrong',['core_id','source_namespace_id','object_id','eid'])
def test_native_binding_rejection_remains_before_return(tmp_path,wrong,monkeypatch):
    from torment_service.substrate.native_deep_query import query_native_deep
    home,rt,eid,initial=setup(tmp_path,'native')
    try:
        with native_owner(home,rt) as owner:
            args=dict(data_dir=str(home),workspace_id='workspace',agent_id='agent',embedding=np.array([1.,0.,0.]),top_k=8,canonical_step=600)
            valid=query_native_deep(owner,**args);assert len(valid)==1
            original=owner.deep.query;rows=deepcopy(original(args['embedding'],top_k=8))
            if wrong=='eid':rows[0].eid=999999
            else:rows[0].metadata['native_deep_binding'][wrong]=str(uuid4())
            monkeypatch.setattr(owner.deep,'query',lambda *a,**kw:rows)
            assert query_native_deep(owner,**args)==[]
            save(tmp_path/'EVIDENCE.json',dict(valid=valid,fault=wrong,rejected=[r.to_dict() for r in rows]))
    finally:public.close_public_runtime(home)

@pytest.mark.parametrize('source_key',['integer','string','missing','other_agent'])
def test_legacy_existing_source_presence_contract(tmp_path,source_key):
    from torment_service.deep_memory import DeepMemory
    key=TormentFabric._agent_key('workspace','agent')
    record=DeepMemory(42,1,600,TEXT,.7175,None,'core',None,{'governance':{'non_shareable':False}})
    source=SimpleNamespace(payload={'governance':{'non_shareable':True}})
    entries={42:source} if source_key=='integer' else {'42':source} if source_key=='string' else {}
    view=SimpleNamespace(data_dir=str(tmp_path),_compress_enable=True,_deep_stores={key:SimpleNamespace(query=lambda *a,**kw:[record])},private_graphs={key:SimpleNamespace(entities=entries)})
    if source_key=='other_agent':view.private_graphs[TormentFabric._agent_key('workspace','other')]=SimpleNamespace(entities={42:source})
    hits=TormentFabric._query_deep_lane(view,key,'workspace','agent',np.array([1.,0.,0.]),8,600)
    if source_key in ('missing','other_agent'):assert hits==[]
    else:
        assert len(hits)==1 and hits[0]['governance']['non_shareable']
        assert not hits[0]['authority_status']['authoritative']
        assert filter_llm_facing(hits,surface='llm_context')['results']==[]
