"""R20 application source-governance transport; no changed filter policy."""
from copy import deepcopy
import time
import pytest
from _native_query_governance_fixture import setup,public,save,TEXT,FLAGS,form,change,ordinary,scope_for,deep_fingerprints,reopen

def test_current_projection_refusal_is_not_empty_retrieval(tmp_path,monkeypatch):
    from torment_service.query_read_model import _NativeQualifiedQueryLane,NativeQuerySnapshotReadRefused
    home,rt,eid,initial=setup(tmp_path,'native')
    lane=_NativeQualifiedQueryLane(scope_for(rt,'private'),workspace_id='workspace',scope_name='private',qualifier='agent',motif_domain_ids=('personal',),embedder=rt.cognition_fabric.kernel.embedder)
    try:
        assert lane.search(TEXT)
        monkeypatch.setattr(lane._runtime,'_batch_project_current_rows',lambda *_args,**_kwargs:None)
        with pytest.raises(NativeQuerySnapshotReadRefused):lane.search(TEXT)
    finally:lane.close();public.close_public_runtime(home)

@pytest.mark.parametrize('scope',['private','shared'])
def test_current_governance_http_context_and_restart(tmp_path,scope,monkeypatch):
    from fastapi.testclient import TestClient
    from torment_service import app,fabric
    home,rt,private_eid,initial=setup(tmp_path,'native');snap=deep_fingerprints(home)
    shared_text='A violet ledger was placed on the southern table.'
    shared_eid=form(rt,'shared','shared-original',shared_text)
    eid=private_eid if scope=='private' else shared_eid;other=shared_text if scope=='private' else TEXT
    source_text=TEXT if scope=='private' else shared_text
    # Same EID in two qualified namespaces must not join each other's facts.
    assert shared_eid==private_eid
    monkeypatch.setattr(app,'DATA_DIR',str(home));calls=[];original=fabric.filter_llm_facing
    def observe(hits,**kw):
        result=original(hits,**kw);calls.append(deepcopy(dict(hits=hits,result=result)));return result
    monkeypatch.setattr(fabric,'filter_llm_facing',observe)
    evidence=dict(initial=initial,scope=scope,eid=eid,cases=[])
    try:
        with TestClient(app.app) as client:
            request=dict(workspace_id='workspace',agent_id='agent',query=TEXT,top_k=8)
            for index,flags in enumerate(({}, {'non_shareable':True}, {'collective_export_blocked':True}, {'protected':True,'decay_accelerated':True,'collective_reingest_blocked':True}, {})):
                if index:change(rt,scope,eid,flags,'source-'+scope+str(index))
                q=client.post('/agent/query',json=request);a=client.post('/retrieve',json=dict(request,include_assembly_audit=True))
                assert q.status_code==a.status_code==200
                evidence['cases'].append(dict(flags=flags,query=q.json(),assembly=a.json()))
                combined=ordinary(rt)['results']
                if flags.get('non_shareable'):
                    assert not any(h['summary']==source_text for h in combined)
                    assert source_text not in a.json()['assembled_text']
                    assert any(h['summary']==other for h in combined)
                else:
                    matching=[h for h in combined if h['summary']==source_text];assert matching
                    assert matching[0]['governance']=={name:flags.get(name,False) for name in FLAGS}
                    assert source_text in a.json()['assembled_text']
                assert deep_fingerprints(home)==snap
            evidence['filter_calls']=calls
        rt=reopen(home,'native');result=ordinary(rt)
        assert any(h['summary']==source_text for h in result['results']);evidence['reopen']=result
    finally:public.close_public_runtime(home);save(tmp_path/'EVIDENCE.json',evidence)

def test_no_refill_after_existing_filter(tmp_path):
    home,rt,eid,initial=setup(tmp_path,'native')
    # Fixture compression uses its explicit owner outside the live world tail;
    # reopen through the supported persisted baseline before another formation.
    public.close_public_runtime(home);rt=reopen(home,'native')
    try:
        second=form(rt,'private','second','A different observation about a distant bridge.',vector=(.6,.8,0.))
        assert second!=eid
        change(rt,'private',eid,{'non_shareable':True},'block-best')
        plan={'top_k_by_lane':{'core':1,'relational':0,'deep':0}}
        result=rt.query('workspace','agent',TEXT,top_k=1,memory_plan=plan)
        assert result['results']==[] and result['_core_hits_in_count']==1
        plan['top_k_by_lane']['core']=8
        wide=rt.query('workspace','agent',TEXT,top_k=8,memory_plan=plan)
        assert any(h['eid']==second for h in wide['results'])
        save(tmp_path/'EVIDENCE.json',dict(narrow=result,wide=wide))
    finally:public.close_public_runtime(home)

def test_governance_snapshot_is_detached_and_preserves_surface_rules(tmp_path):
    from torment_service.governance import filter_llm_facing
    home,rt,eid,initial=setup(tmp_path,'native')
    try:
        change(rt,'private',eid,{'collective_export_blocked':True},'export-only')
        hits=ordinary(rt)['results'];assert hits
        assert filter_llm_facing(hits,surface='llm_context')['results']==hits
        assert filter_llm_facing(hits,surface='collective_export')['results']==[]
        hits[0]['governance']['non_shareable']=True
        assert not ordinary(rt)['results'][0]['governance']['non_shareable']
    finally:public.close_public_runtime(home)
