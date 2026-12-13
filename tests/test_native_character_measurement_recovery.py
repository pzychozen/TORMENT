"""R17 application-path recovery using the original I4D engineering fixture."""
from dataclasses import asdict
import json
from pathlib import Path
import pytest
from _native_character_measurement_fixture import _enable_character, _request, _native_runtime
from test_native_world_operation_recovery import snapshot, save
from torment_service.public_runtime import close_public_runtime
from torment_service.substrate.native_public_ingest_executor import NativePublicIngestInterruption
from torment_service.substrate.native_character_gravity_runtime import NativeCharacterGravityCorrectionRuntime as Gravity
from torment_service.substrate.native_memory_runtime_access import NativePostWriteMemoryAccess
from torment_service.substrate.connection import open_existing_native_core_connection
from torment_service.character_drift_runtime import FIELD


@pytest.fixture
def native(tmp_path, monkeypatch):
    root, runtime = _native_runtime(tmp_path, monkeypatch)
    runtime.cognition_fabric._hivemind_enable=False
    initial=runtime._executor.execute(_request('r17-seed','character seed geometry',[1.,0.,0.],step=1))
    _enable_character(runtime,seed_eid=initial['eid'],seed_motif_id=initial['motifs'][0])
    try: yield root,runtime
    finally: close_public_runtime(root)


def capture(runtime):
    fabric=runtime.cognition_fabric
    scope=runtime._active_runtime().lookup_private('aria').fabric_routing_scope
    with open_existing_native_core_connection(runtime.native_owner.authority_facts.core_database_path) as opened:
        memories=NativePostWriteMemoryAccess(opened.connection,
            legacy_source_namespace_id=scope.runtime_scope.legacy_source_namespace_id,expected_dimension=3).list_current()
        records=[dict(eid=v.eid,payload=dict(v.payload)) for v in memories]
        representations=[list(r) for r in opened.connection.execute('SELECT hex(representation_id),hex(payload_bytes) FROM representation_payloads ORDER BY representation_id')]
    return dict(character=fabric.character_store.load_state('orchard','aria').to_dict(),world=snapshot(runtime.native_owner),memories=records,representations=representations)


@pytest.mark.parametrize('failure',['tail','before_gravity','before_representation','after_representation','before_state','after_state'])
def test_recovery_preserves_measurement_and_finishes_child(native, tmp_path, monkeypatch, failure):
    root,runtime=native
    request=_request('r17-recover','character receives an orthogonal memory',[0.,1.,0.],step=2)
    reflex=[];runtime.cognition_fabric.drift_reflex_callback=lambda *a:reflex.append(a)
    calls=[];original=Gravity.correct_for_post_write
    def observed(adapter,request):
        calls.append(dict(request.drift));return original(adapter,request)
    monkeypatch.setattr(Gravity,'correct_for_post_write',observed)
    target=method=None
    if failure in ('before_gravity','before_representation','after_representation'):
        target=Gravity;method='correct_for_post_write' if failure=='before_gravity' else '_publish_representation'
    elif failure in ('before_state','after_state'):
        target=runtime.cognition_fabric.character_store;method='save_state'
    if target is not None:
        prior=getattr(target,method)
        def fail(*a,**kw):
            if failure.startswith('after_'):prior(*a,**kw)
            raise RuntimeError('R17 interruption at '+failure)
        monkeypatch.setattr(target,method,fail)
    with pytest.raises(NativePublicIngestInterruption):
        runtime._executor.execute(request,_test_interrupt_after='POST_WRITE')
    first=capture(runtime)
    if target is not None:monkeypatch.setattr(target,method,prior)
    result=runtime._executor.execute(request);recovered=capture(runtime)
    assert len(recovered['character']['drift_history'])==1
    if failure!='before_state':assert first['character']==recovered['character']
    assert recovered['character']['drift_direction']=='away_seed'
    assert len([x for x in recovered['memories'] if x['payload'].get('type')=='drift_correction'])==1
    assert len(reflex)==1
    assert runtime._executor.execute(request)==result
    assert capture(runtime)==recovered
    if failure in ('tail','after_representation'):assert first==recovered
    if calls: assert all(c==calls[0] for c in calls)
    statefile=Path(runtime.cognition_fabric.character_store._state_path('orchard','aria'))
    assert FIELD not in json.loads(statefile.read_text())
    save(tmp_path,'r17_'+failure,first=first,recovered=recovered,correction_inputs=calls,reflexes=reflex)


def test_distinct_operation_same_step_measures_again(native,tmp_path):
    root,runtime=native
    a=_request('r17-first','orthogonal first source',[0.,1.,0.],step=2)
    b=_request('r17-second','third-axis distinct source',[0.,0.,1.],step=2)
    with pytest.raises(NativePublicIngestInterruption):runtime._executor.execute(a,_test_interrupt_after='POST_WRITE')
    first=capture(runtime)
    runtime._executor.execute(b);second=capture(runtime)
    assert len(second['character']['drift_history'])==2
    runtime._executor.execute(a);recovered=capture(runtime)
    assert recovered['character']==second['character']
    assert [x[0] for x in recovered['character']['drift_history']]==[2,2]
    save(tmp_path,'distinct',first=first,second=second,recovered=recovered)


def test_completed_replay_only_finishes_receipt_cleanup(native,tmp_path,monkeypatch):
    import torment_service.character_drift_runtime as drift
    root,runtime=native
    request=_request('r17-cleanup','character receives an orthogonal memory',[0.,1.,0.],step=2)
    original=drift.complete_native_character_measurement
    def fail(*a,**kw):raise OSError('R17 simulated cleanup failure after COMPLETE')
    monkeypatch.setattr(drift,'complete_native_character_measurement',fail)
    answer=runtime._executor.execute(request);first=capture(runtime)
    path=Path(runtime.cognition_fabric.character_store._state_path('orchard','aria'))
    assert len(json.loads(path.read_text())[FIELD])==1
    monkeypatch.setattr(drift,'complete_native_character_measurement',original)
    assert runtime._executor.execute(request)==answer
    assert capture(runtime)==first
    assert FIELD not in json.loads(path.read_text())
    save(tmp_path,'cleanup',snapshot=first,response=answer)
