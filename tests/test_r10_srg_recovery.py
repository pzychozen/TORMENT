"""Public effect ownership without changing legitimate call-indexed SRG."""
import json
from pathlib import Path
import pytest
from test_srg_ordered_transient_runtime import _database,_memory,_srg,_ready,_adapter,_context,_counts
from torment_service.substrate.native_memory_runtime_access import NativePostWriteMemoryAccess
from torment_service.substrate.native_srg_runtime import NativeSRGTransientRuntime,NativeSRGProcessState

def setup_case(tmp_path):
    q,c,identity,scope,idem,ns=_database(tmp_path)
    a=_memory(c,identity,scope,idem,ns,'first',srg_state=_srg(R=.1,band=1,L=10,heartbeat='A'))
    b=_memory(c,identity,scope,idem,ns,'incoming',srg_state=_srg(R=.3,band=1,L=6,heartbeat='B'))
    for src,key in [(a,'first'),(b,'incoming')]:_ready(c,idem,src,key,(1,0,0))
    reads=NativePostWriteMemoryAccess(c,legacy_source_namespace_id=ns,expected_dimension=3)
    state=NativeSRGProcessState();port=NativeSRGTransientRuntime(c,legacy_source_namespace_id=ns,process_state=state)
    views=reads.list_current();context=_context(views[1].eid,dict(views[1].payload['srg']))
    return q,c,reads,state,port,_adapter(reads,reads,port),context

def values(reads,port):
    return [dict(eid=x.eid,srg=dict(port.effective_srg_state(x)),report=None if port.effective_collision_report(x) is None else dict(port.effective_collision_report(x))) for x in reads.list_current()]

@pytest.mark.parametrize('stop_at',[0,1,2])
def test_interrupted_pair_resumes_frozen_absolute_values(tmp_path,monkeypatch,stop_at):
    q,c,reads,state,port,adapter,context=setup_case(tmp_path)
    counts=_counts(c);original=state.set_overlay;calls=[];fired=[]
    class Stop(BaseException):pass
    def interrupted(**kw):
        if stop_at==0 and not fired:fired.append(0);raise Stop()
        original(**kw);calls.append(kw['eid'])
        if len(calls)==stop_at and not fired:fired.append(stop_at);raise Stop()
    monkeypatch.setattr(state,'set_overlay',interrupted)
    try:
        with state.public_operation('public-experience-1'):
            with pytest.raises(Stop):adapter._run_srg_collision(context)
        partial=values(reads,port)
        with state.public_operation('public-experience-1'):adapter._run_srg_collision(context)
        recovered=values(reads,port)
        with state.public_operation('public-experience-1'):adapter._run_srg_collision(context)
        assert values(reads,port)==recovered
        assert recovered[0]['srg']['R']==pytest.approx(.0656,abs=1e-16)
        assert recovered[1]['srg']['R']==.3
        assert recovered[1]['srg']['heartbeat_class']=='A'
        assert recovered[1]['report']['delta_L']==4 and _counts(c)==counts
        (tmp_path/'states.json').write_text(json.dumps(dict(partial=partial,recovered=recovered),indent=2))
        state.complete_public_operation('public-experience-1');assert not state._public_collisions
    finally:q.close()

def test_distinct_operations_and_direct_calls_still_accumulate(tmp_path):
    q,c,reads,state,port,adapter,context=setup_case(tmp_path)
    try:
        trace=[]
        for key in ['one','two']:
            with state.public_operation(key):adapter._run_srg_collision(context)
            trace.append(values(reads,port));state.complete_public_operation(key)
        adapter._run_srg_collision(context);trace.append(values(reads,port))
        assert [s[0]['srg']['R'] for s in trace]==pytest.approx([.0656,.0312,-.0032],abs=1e-16)
        assert all(s[0]['srg']['last_collision_step']==11 for s in trace)
        assert not state._public_collisions
        (tmp_path/'distinct.json').write_text(json.dumps(trace,indent=2))
    finally:q.close()
