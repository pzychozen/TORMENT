"""Native source view for the existing Fabric DeepMemory/Spirit Return path."""
from types import SimpleNamespace
from uuid import UUID

from .native_compression_successor import _current_memory

from torment_service.substrate.native_memory_runtime_access import NativePostWriteMemoryAccess


def query_native_deep(operation_owner, *, data_dir, workspace_id, agent_id,
                      embedding, top_k, canonical_step):
    """Reuse the existing deep lane after binding its source-presence predicate.

    Native memory eligibility remains owned by NativePostWriteMemoryAccess.
    No legacy MemoryGraph writes or independent retrieval scoring are introduced.
    """
    from torment_service.fabric import TormentFabric
    if top_k<=0:
        return []
    memory = NativePostWriteMemoryAccess(operation_owner.connection,
        legacy_source_namespace_id=operation_owner.source_namespace_id,
        expected_dimension=operation_owner.dimension)
    entities = {}
    for row in memory.list_current():
        # Native current-memory views separate structural governance from
        # flexible payload. Restore only the existing five facts for the
        # shared source rehydration/FILTER-A consumer, never from deep metadata.
        payload = dict(row.payload)
        payload['governance'] = {name: getattr(row.governance, name) for name in (
            'protected', 'non_shareable', 'collective_export_blocked',
            'collective_reingest_blocked', 'decay_accelerated')}
        entities[row.eid] = SimpleNamespace(payload=payload)
    key = TormentFabric._agent_key(workspace_id,agent_id)

    def source_bound_query(query,**kwargs):
        results=[]
        # Preserve global selection first, then beta filtering, with no invented
        # overfetch or reranking. Legitimate later revisions remain eligible.
        for record in operation_owner.deep.query(query,**kwargs):
            if record.eid not in entities:
                continue
            binding=record.metadata['native_deep_binding']
            current=_current_memory(operation_owner.connection,operation_owner.source_namespace_id,record.eid)
            if (UUID(binding['core_id']),UUID(binding['source_namespace_id']),UUID(binding['object_id'])) != (
                    operation_owner.core_id,operation_owner.source_namespace_id,current['object_id']):
                continue
            results.append(record)
        return results

    # Verify the native read outside the legacy Spirit Return fail-soft envelope:
    # corrupt native evidence must not be silently reported as an empty archive.
    selected=source_bound_query(embedding,top_k=max(1,top_k))
    view = SimpleNamespace(data_dir=data_dir,_compress_enable=True,
        _deep_stores={key:SimpleNamespace(query=lambda *_args,**_kwargs:selected)},private_graphs={key:SimpleNamespace(entities=entities)})
    hits=TormentFabric._query_deep_lane(view,key,workspace_id,agent_id,embedding,top_k,canonical_step)
    by_eid={record.eid:record for record in selected}
    for hit in hits:
        hit['native_deep_binding']=dict(by_eid[int(hit['eid'])].metadata['native_deep_binding'])
        hit['workspace_id']=workspace_id
        hit['agent_id']=agent_id
    return hits
