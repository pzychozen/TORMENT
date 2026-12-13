"""Native source-bound projection limits, with real source objects and aliases."""
from types import SimpleNamespace as NS
import pytest
from _motif_split_fixture import _database,_memory
from torment_service.substrate.native_compression_events import NativeCompressionEventRuntime

@pytest.mark.parametrize('condition',['single','absent','overlap','other-object','explicit','hard-cap'])
def test_native_projection_preserves_authority_and_ambiguity(tmp_path,condition):
    values=_database(tmp_path)
    try:
        source=_memory(values,1);other=_memory(values,2)
        payload={'created_at':1,'summary':'Existing scoped source','strength':.5}
        if condition=='explicit':payload['motif_id']='historical-explicit-id'
        source_view=NS(eid=source.eid,payload=payload,governance=NS(protected=False,non_shareable=False,collective_export_blocked=False,collective_reingest_blocked=False,decay_accelerated=False))
        memberships={source.object_id:('current-motif',)}
        if condition=='absent':memberships={}
        if condition=='overlap':memberships={source.object_id:('basin','plateau')}
        if condition=='other-object':memberships={other.object_id:('foreign-motif',)}
        runtime=NativeCompressionEventRuntime(NS(connection=values['connection'],source_namespace_id=values['memory_alias']),
            memory=NS(list_current=lambda:(source_view,)),srg=None,world=None,owner=NS(),workspace_id='workspace',agent_id='agent',
            parent_native_operation_key='projection-qualification',coherence_field_fn=lambda:[],motif_memberships_fn=lambda:memberships)
        projected=runtime._entities(bind_motifs=condition!='hard-cap')[source.eid].payload
        assert projected.get('motif_id')==({'single':'current-motif','explicit':'historical-explicit-id'}.get(condition))
        assert payload.get('motif_id')==('historical-explicit-id' if condition=='explicit' else None)
        assert bool(runtime.unresolved_motif_memberships)==(condition=='overlap')
    finally:values['qualified'].close()
