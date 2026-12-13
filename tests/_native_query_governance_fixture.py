"""R20 uses the existing R05 admitted root and native qualification primitives.
Governance successors below are fixture publication, not a new application API.
"""
import time
from types import SimpleNamespace
import numpy as np
from _deep_governance_fixture import setup,reopen,public,save,TEXT,FLAGS,deep_fingerprints
from torment_service.substrate.native_compression_successor import _current_memory
from torment_service.substrate.objects import NativeObjectService,ObjectState
from torment_service.substrate.object_revision_governance import NativeMemoryGovernanceFacts,_insert_published_governance_for_qualification
from torment_service.substrate.canonical_intent import canonical_intent_text
from hashlib import sha256
from torment_service.substrate.representations import (
    NativeRepresentationService,RepresentationRequest,RepresentationIntegrityExpectationRequest,
    RepresentationReadyRequest,INTEGRITY_ALGORITHM_SHA256,INTEGRITY_VALUE_ENCODING_RAW)

# Exact existing A2 representation fixture, local to keep the Nornweave test standalone.
def _representation(connection, source, idempotency, key: str, vector, *, publish: bool):
    payload = np.asarray(vector, dtype=np.float32).reshape(-1).tobytes(order="C")
    service = NativeRepresentationService(connection)
    pending = service.create_representation_pending(
        idempotency_namespace_id=idempotency, idempotency_key=f"a2:pending:{key}",
        request=RepresentationRequest(
            "OBJECT_REVISION", source.object_id, source.revision_id, None, None,
            "COMPAT_EMBEDDING", 1, "compat-embedding-v1", "RAW_VECTOR", "float32", 3,
            (), None, len(payload),
        ),
    )
    if not publish:
        return pending
    service.establish_representation_integrity_expectation(
        idempotency_namespace_id=idempotency, idempotency_key=f"a2:expect:{key}",
        request=RepresentationIntegrityExpectationRequest(
            pending.representation_id, INTEGRITY_ALGORITHM_SHA256,
            sha256(payload).digest(), INTEGRITY_VALUE_ENCODING_RAW,
        ),
    )
    return service.publish_representation_ready(
        idempotency_namespace_id=idempotency, idempotency_key=f"a2:ready:{key}",
        request=RepresentationReadyRequest(
            pending.representation_id, "COMPAT_EMBEDDING", 1,
            "compat-embedding-v1", "RAW_VECTOR", payload,
        ),
    )

def scope_for(rt,scope):
    runtime=rt._active_runtime('workspace')
    return runtime.lookup_private('agent') if scope=='private' else runtime.lookup_shared('personal')

def form(rt,scope,key,summary,flags=None,vector=(1.,0.,0.)):
    from torment_service.substrate.fabric_native_routing import NativeFabricRouteRequest
    from torment_service.collective_models import MemoryGovernanceFlags
    from torment_service.provenance_v1 import ProvenanceV1
    now=int(time.time());runtime=rt._active_runtime('workspace')
    request=NativeFabricRouteRequest(workspace_id='workspace',scope=scope,agent_id='agent',domain_id='personal',native_operation_key=key,embedder_lane=runtime.representation_lane,
        summary=summary,memory_type='episode',memory_class='core',strength=.25,confidence=.9,half_life_days=3.,logical_step=2,created_ts=now,last_active_ts=now,last_reinforced_ts=now,
        incoming_embedding=np.asarray(vector,dtype=np.float32),provenance=ProvenanceV1.from_dict(dict(source_type='user_input',write_path='direct_ingest',created_at_step=2)),governance=MemoryGovernanceFlags(**(flags or {})))
    with rt.native_owner._write_operation(workspace_id='workspace') as context:result=context.route(request)
    assert result.qualification.eligible and result.result
    with scope_for(rt,scope).open_readers() as readers:
        rows=[r for r in readers.memory_enumeration.list_current() if r.summary==summary]
        assert len(rows)==1,(summary,rows)
        return rows[0].eid

def change(rt,scope,eid,flags,key):
    target=scope_for(rt,scope);values=dict.fromkeys(FLAGS,False);values.update(flags or {})
    with target.open_readers() as readers:
        connection=readers._qualified_connection.connection
        current=_current_memory(connection,target.memory_runtime_scope.legacy_source_namespace_id,eid)
        vector=readers.memory_enumeration.read_current_embedding(eid,expected_dimension=3);assert vector is not None
        state=ObjectState(*(current[k] for k in ('identity_namespace_id','semantic_scope_id','object_kind','existence_state','lifecycle_state','lifecycle_authoritative','governance_state','authority_category')),current['payload'],'JSON',current['provenance_id'])
        service=NativeObjectService(connection);namespace=target.fabric_routing_scope.idempotency_namespace_id
        def mutate(tx):
            result=service._successor(tx,current['object_id'],current['revision_id'],state)
            _insert_published_governance_for_qualification(tx,object_id=result.object_id.bytes,object_revision_id=result.revision_id.bytes,object_revision_ordinal=current['revision_ordinal']+1,facts=NativeMemoryGovernanceFacts(**values))
            return result
        result=service._execute(namespace,key,'QUALIFICATION_SOURCE_GOVERNANCE_SUCCESSOR',canonical_intent_text(dict(predecessor=str(current['revision_id']),facts=values)),mutate)
        # Publish the unchanged qualified vector for this current source revision.
        # Without it, ordinary search correctly has no current vector candidate.
        _representation(connection,result,namespace,key,np.frombuffer(vector.payload_bytes,dtype=np.float32),publish=True)
        actual=readers.memory_enumeration.read_current_embedding(eid,expected_dimension=3)
        assert actual.payload_bytes==vector.payload_bytes
        return dict(object_id=str(result.object_id),revision_id=str(result.revision_id),governance=values,vector_sha256=actual.payload_sha256)

def ordinary(rt,**kwargs):
    return rt.query('workspace','agent',TEXT,top_k=kwargs.pop('top_k',8),memory_plan={'top_k_by_lane':{'core':8,'relational':8,'deep':0}},**kwargs)
