"""R25 cold-process witness, driven by the public application's existing fixture."""
from pathlib import Path
import os,sys,json
import numpy as np
import pytest
from _proposal_identity_fixture import setup,open_runtime,request,public,identity_path,proposals,local_request
from test_proposal_publication_recovery import call,plans,ledger,dump
from test_world_reinforcement_recovery import cut_first,source_history,wait_gap
from test_native_world_operation_recovery import snapshot
from torment_service.substrate.genesis_recovery import recover_active_native_genesis
from torment_service.kernel.seed_entities import SeedWorld

phase,parent,mode=sys.argv[1:];parent=Path(parent);home=parent/'root';q=request('original-e\u0301')
calls=[];step=SeedWorld.step
def measured(world):
    before=[(e,e.pos.copy(),e.vel.copy(),len(e.r_history)) for e in world.entities if e.alive]
    step(world)
    for e,p,v,n in before:
        np.testing.assert_array_equal(e.vel,(1-world.drag)*v+world.drift)
        np.testing.assert_array_equal(e.pos,p+world.dt*e.vel)
        assert len(e.r_history)==n+1
    calls.append(1)
SeedWorld.step=measured
if phase=='prepare':
    home,cfg,_=setup(parent,mode=mode);rt=open_runtime(home,cfg,mode)
    with pytest.MonkeyPatch.context() as patch:
        cut_first(home,rt,mode,'REGISTRY' if mode=='standard' else 'POST_WRITE',patch,q)
    original=snapshot(rt.native_owner);creation=source_history(rt,original[0]['object_id']);wait_gap(rt)
    second=call(home,rt,mode,request('independent-e\u0301'))
    assert second['reinforced'] and len(calls)==2
    evolved=snapshot(rt.native_owner)
    dump(parent,'prepared',dict(pid=os.getpid(),mode=mode,original=original,evolved=evolved,creation=creation,durable=source_history(rt,evolved[0]['object_id']),second=second,plans=plans(rt),proposals=proposals(home),identity=identity_path(home).read_text()))
    os._exit(73)  # No normal-close continuation or finalizers.
with local_request(home,mode):
    cfg=public.PublicRuntimeConfiguration(recover_active_native_genesis(data_root=home).completion.qualified_deployment_profile)
rt=open_runtime(home,cfg,mode);before=json.loads((parent/'prepared.json').read_text())
assert snapshot(rt.native_owner)==[]
try:
    recovered=call(home,rt,mode,q);after=snapshot(rt.native_owner)
    durable=json.loads(json.dumps(source_history(rt,before['evolved'][0]['object_id'])))
    assert durable==before['durable']
    assert plans(rt)==before['plans'] and proposals(home)==before['proposals']
    assert identity_path(home).read_text()==before['identity']
    if phase=='recover':
        assert len(calls)==1 and len(after[0]['r'])==1
        assert after[0]['born_step'] is None and after[0]['channel'] is None
        baseline=before['evolved'][0]
        expected_v=.98*np.asarray(baseline['payload_vel'])
        np.testing.assert_array_equal(after[0]['vel'],expected_v)
        np.testing.assert_array_equal(after[0]['pos'],np.asarray(baseline['payload_pos'])+expected_v)
        assert after!=before['evolved']  # Not recovered lost chronological history.
    else:
        assert phase=='replay' and calls==[] and after==[]
    saved=ledger(rt)
    assert call(home,rt,mode,q)==recovered
    assert call(home,rt,mode,request('independent-e\u0301'))==before['second']
    assert snapshot(rt.native_owner)==after and ledger(rt)==saved
    dump(parent,phase,dict(pid=os.getpid(),result=recovered,state=after,steps=len(calls),durable=durable,proposals=proposals(home),identity=identity_path(home).read_text()))
    if phase=='replay':
        call(home,rt,mode,request('third'))
        assert len(calls)==1
        dump(parent,'continued',dict(pid=os.getpid(),state=snapshot(rt.native_owner),steps=len(calls)))
finally:public.close_public_runtime(home)
