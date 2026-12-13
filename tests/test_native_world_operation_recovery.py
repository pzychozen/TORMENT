"""R02: public-operation recovery is distinct from direct call-indexed physics."""
from dataclasses import asdict, replace
from collections.abc import Mapping
import json
from pathlib import Path

import numpy as np
import pytest

from test_b5_a4r2_native_public_ingest_recovery import _executor, _request, _reopen_executor
from torment_service.substrate.native_public_ingest_executor import NativePublicIngestInterruption
from torment_service.substrate import native_post_write_runtime as post_module
from torment_service.substrate import native_world_runtime as world_module
from torment_service.substrate.connection import open_existing_native_core_connection
from torment_service.kernel.seed_entities import SeedWorld


def snapshot(owner):
    rows=[]
    for (core,namespace),scope in owner._world_process_state._scopes.items():
        for eid,entry in sorted(scope.entries.items()):
            e=entry.entity
            rows.append(dict(core=str(core),namespace=str(namespace),eid=eid,
                object_id=str(entry.object_id),revision_id=str(entry.revision_id),revision_ordinal=entry.revision_ordinal,
                pos=e.pos.tolist(),vel=e.vel.tolist(),vel0=e.vel0.tolist(),
                r=list(e.r_history),z=list(e.z_history),x=list(e.x_history),y=list(e.y_history),
                trail=[p.tolist() for p in e.trail],alive=e.alive,born_step=e.born_step,channel=e.channel,
                diagnostic=None if entry.diagnostic is None else {**asdict(entry.diagnostic),'revision_id':str(entry.diagnostic.revision_id)},
                payload_pos=e.payload.get('pos'),payload_vel=e.payload.get('vel')))
    return rows


def save(root,name,**data):
    def serial(value):
        if isinstance(value,Mapping):return dict(value)
        if hasattr(value,'tolist'):return value.tolist()
        return str(value)
    (root/(name+'.json')).write_text(json.dumps(data,indent=2,default=serial)+'\n',encoding='utf-8')


@pytest.fixture
def setup(tmp_path):
    executor,owner,fabric=_executor(tmp_path)
    try:yield executor,owner,fabric
    finally:
        fabric.close();owner.close()


@pytest.fixture
def advances(monkeypatch):
    calls=[];original=SeedWorld.step
    def values(world):
        return [dict(eid=e.eid,pos=e.pos.copy(),vel=e.vel.copy(),r=list(e.r_history),trail=len(e.trail)) for e in world.entities if e.alive]
    def run(world):
        before=values(world);original(world);after=values(world)
        for a,b in zip(before,after):
            np.testing.assert_array_equal(b['vel'],(1-world.drag)*a['vel']+world.drift)
            np.testing.assert_array_equal(b['pos'],a['pos']+world.dt*b['vel'])
            assert len(b['r'])==len(a['r'])+1
        calls.append(dict(before=before,after=after))
    monkeypatch.setattr(SeedWorld,'step',run)
    return calls


def interrupt_once(monkeypatch,module,label):
    original=module.namespace_boundary;fired=[]
    class Stop(BaseException):pass
    def boundary(name):
        original(name)
        if name==label and not fired:
            fired.append(name);raise Stop(name)
    monkeypatch.setattr(module,'namespace_boundary',boundary)
    return Stop,fired


def test_uninterrupted_and_complete_replay(setup,advances,tmp_path):
    executor,owner,_=setup;request=_request('r02-normal')
    answer=executor.execute(request);first=snapshot(owner)
    replay=executor.execute(request);last=snapshot(owner)
    save(tmp_path,'normal',first=first,replay=last,answer=answer)
    assert answer==replay and first==last
    assert len(advances)==1 and len(first[0]['r'])==2
    assert all(not scope.public_advances for scope in owner._world_process_state._scopes.values())


def test_post_write_retry_does_not_repeat_live_advance(setup,advances,tmp_path):
    executor,owner,_=setup;request=_request('r02-post-write')
    with pytest.raises(NativePublicIngestInterruption):executor.execute(request,_test_interrupt_after='POST_WRITE')
    first=snapshot(owner);answer=executor.execute(request);recovered=snapshot(owner)
    replay=executor.execute(request);last=snapshot(owner)
    save(tmp_path,'post_write',first=first,recovered=recovered,replay=last,answer=answer)
    assert first==recovered==last
    assert answer==replay and len(advances)==1


@pytest.mark.parametrize('changed', [False,True])
def test_distinct_operations_with_same_step_advance_twice(setup,advances,tmp_path,changed):
    executor,owner,_=setup
    executor.execute(_request('r02-distinct-1'));first=snapshot(owner)
    # The unchanged case legitimately reinforces the same canonical source.
    # Source synchronization can reset position; compare each real step's
    # input/output and the full preserved histories rather than expecting 2*x.
    request=_request('r02-distinct-2',text='native public recovery other' if changed else 'native public recovery')
    executor.execute(request);second=snapshot(owner)
    save(tmp_path,'distinct',first=first,second=second,steps=advances)
    assert len(advances)==2
    assert len(second[0]['r'])==len(first[0]['r'])+1


@pytest.mark.parametrize('boundary,already_advanced',[('consumer-world',False),('consumer-character',True)])
def test_partial_tail_resumes_only_unfinished_world(setup,advances,tmp_path,monkeypatch,boundary,already_advanced):
    executor,owner,_=setup;request=_request('r02-partial')
    stop,fired=interrupt_once(monkeypatch,post_module,boundary)
    with pytest.raises(stop):executor.execute(request)
    before=snapshot(owner)
    assert len(advances)==int(already_advanced)
    executor.execute(request);after=snapshot(owner)
    save(tmp_path,'partial',boundary=boundary,interrupted=before,recovered=after)
    assert fired==[boundary] and len(advances)==1
    if already_advanced:assert before==after
    else:assert len(after[0]['r'])==len(before[0]['r'])+1


def test_unfinished_classification_does_not_repeat_physics(setup,advances,tmp_path,monkeypatch):
    executor,owner,fabric=setup;request=_request('r02-classify',step=50)
    # Step 50 is also a native Character cadence. Admit its existing port,
    # rather than disabling that behavior or weakening profile validation.
    original=executor._post_write_configuration
    def configuration(prepared):
        old=original(prepared)
        return replace(old,profile=old.profile.core_staging_with_character(),
            external=replace(old.external,character_store=fabric.character_store,character_embedder=fabric.kernel.embedder))
    executor._post_write_configuration=configuration
    stop,fired=interrupt_once(monkeypatch,world_module,'world-classification')
    with pytest.raises(stop):executor.execute(request)
    before=snapshot(owner);executor.execute(request);after=snapshot(owner)
    save(tmp_path,'classification',interrupted=before,recovered=after)
    assert fired==['world-classification'] and len(advances)==1
    for key in ['pos','vel','r','z','x','y','trail']:assert before[0][key]==after[0][key]
    assert before[0]['diagnostic'] is None
    assert after[0]['diagnostic']['traj_label']=='grazing'
    assert after[0]['diagnostic']['traj_last_classify_step']==50


def test_direct_calls_preserve_i4e_repeat_behavior(setup,advances,tmp_path):
    executor,owner,_=setup;executor.execute(_request('r02-direct'))
    scope=owner._recover_active_runtime().lookup_private('aria').fabric_routing_scope.runtime_scope
    states=[snapshot(owner)]
    with open_existing_native_core_connection(owner.authority_facts.core_database_path) as opened:
        world=world_module.NativeWorldRuntime(opened.connection,
            legacy_source_namespace_id=scope.legacy_source_namespace_id,expected_dimension=3,
            process_state=owner._world_process_state)
        world.advance_for_post_write(step=7);states.append(snapshot(owner))
        world.advance_for_post_write(step=7);states.append(snapshot(owner))
    save(tmp_path,'direct',states=states)
    assert len(advances)==3
    assert [len(x[0]['r']) for x in states]==[2,3,4]
    assert states[0][0]['pos']!=states[1][0]['pos']!=states[2][0]['pos']


def test_recreated_owner_resumes_from_durable_baseline_not_lost_trajectory(setup,advances,tmp_path):
    executor,owner,fabric=setup;request=_request('r02-reopen')
    with pytest.raises(NativePublicIngestInterruption):executor.execute(request,_test_interrupt_after='POST_WRITE')
    old=snapshot(owner);executor,reopened=_reopen_executor(executor,owner,fabric)
    try:
        assert snapshot(reopened)==[]
        answer=executor.execute(request);recovered=snapshot(reopened)
        replay=executor.execute(request);last=snapshot(reopened)
        save(tmp_path,'reopened',old=old,recovered=recovered,replay=last)
        assert answer==replay and recovered==last and len(advances)==2
        assert len(old[0]['r'])==2 and len(recovered[0]['r'])==1
        assert recovered[0]['born_step'] is None and recovered[0]['channel'] is None
        assert old[0]['pos']==recovered[0]['pos'] and old[0]['vel']==recovered[0]['vel']
        assert old!=recovered  # Matching coordinates are not exact continuation.
    finally:reopened.close()


def test_recreated_executor_keeps_same_live_owner_progress(setup,advances,tmp_path):
    from torment_service.substrate.native_public_ingest_executor import NativePublicIngestExecutor
    executor,owner,fabric=setup;request=_request('r02-new-executor')
    with pytest.raises(NativePublicIngestInterruption):executor.execute(request,_test_interrupt_after='POST_WRITE')
    before=snapshot(owner)
    replacement=NativePublicIngestExecutor(owner=owner,fabric=fabric,
        post_write_configuration=executor._post_write_configuration)
    replacement.execute(request);after=snapshot(owner)
    save(tmp_path,'new_executor',before=before,after=after)
    assert before==after and len(advances)==1


def test_direct_call_between_attempts_is_not_undone_or_repeated(setup,advances,tmp_path):
    executor,owner,_=setup;request=_request('r02-direct-between')
    with pytest.raises(NativePublicIngestInterruption):executor.execute(request,_test_interrupt_after='POST_WRITE')
    first=snapshot(owner)
    scope=owner._recover_active_runtime().lookup_private('aria').fabric_routing_scope.runtime_scope
    with open_existing_native_core_connection(owner.authority_facts.core_database_path) as opened:
        world=world_module.NativeWorldRuntime(opened.connection,
            legacy_source_namespace_id=scope.legacy_source_namespace_id,expected_dimension=3,
            process_state=owner._world_process_state)
        world.advance_for_post_write(step=7)
    direct=snapshot(owner);executor.execute(request);recovered=snapshot(owner)
    save(tmp_path,'direct_between',first=first,direct=direct,recovered=recovered)
    assert first!=direct and direct==recovered and len(advances)==2


def test_partly_applied_numerical_call_rolls_back_then_finishes(setup,tmp_path,monkeypatch):
    executor,owner,_=setup
    executor.execute(_request('r02-existing'))
    before=snapshot(owner);original=world_module.NativeWorldEntity.push_trail;fired=[]
    class Stop(BaseException):pass
    def stop(entity,*args,**kwargs):
        original(entity,*args,**kwargs)
        # Registration has one sample. Interrupt the existing entity after
        # its actual velocity/position/history/trail update inside SeedWorld.
        if entity.eid==before[0]['eid'] and len(entity.r_history)>len(before[0]['r']) and not fired:
            fired.append(True);raise Stop('inside real numerical call')
    monkeypatch.setattr(world_module.NativeWorldEntity,'push_trail',stop)
    request=_request('r02-partial-numerics',text='new orthogonal experience',supplied_embedding=[0.,1.,0.])
    with pytest.raises(Stop):executor.execute(request)
    interrupted=snapshot(owner)
    # New source publication remains. The incomplete live physics call does not.
    assert interrupted[0]==before[0] and len(interrupted)==2
    executor.execute(request);after=snapshot(owner)
    save(tmp_path,'partial_numerics',before=before,interrupted=interrupted,after=after)
    for old,new in zip(interrupted,after):
        np.testing.assert_array_equal(new['vel'],.98*np.asarray(old['vel']))
        np.testing.assert_array_equal(new['pos'],np.asarray(old['pos'])+np.asarray(new['vel']))
        assert len(new['r'])==len(old['r'])+1
    assert fired==[True]
