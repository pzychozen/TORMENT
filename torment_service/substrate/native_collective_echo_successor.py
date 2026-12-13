"""Typed native storage for the existing post-ingest collective echo patch.

Policy, ingestion, dynamics and candidate selection are deliberately elsewhere.
The original governance updater supplies its unchanged audit and terminal flags.
Source revision, governance and exact READY representation commit atomically.
"""
from __future__ import annotations
from dataclasses import dataclass,asdict
from copy import deepcopy
import hashlib,json,math,time
from uuid import UUID

from torment_service.governance import update_governance
from torment_service.substrate.canonical_intent import canonical_intent_text
from torment_service.substrate.compat import NativeMemoryCompatibilityFacade
from torment_service.substrate.compat_embedding_reader import NativeCompatEmbeddingReader
from torment_service.substrate.errors import SubstrateInvariantViolation,SubstrateRevisionConflict
from torment_service.substrate.ids import generate_native_id,native_id_to_bytes
from torment_service.substrate.native_compression_successor import _current_memory
from torment_service.substrate.native_srg_runtime import SRGSuccessorMaterialization
from torment_service.substrate.native_world_runtime import WorldDiagnosticSuccessorMaterialization
from torment_service.substrate.object_revision_governance import (
    NativeMemoryGovernanceFacts,NativeObjectRevisionGovernanceService,_insert_published_governance_for_qualification)
from torment_service.substrate.objects import NativeObjectService,ObjectState,execute_semantic
from torment_service.substrate.runtime_binding import NativeMemoryRuntimeScope
from torment_service.substrate.schema import require_current_schema

OPERATION_KIND='NATIVE_COLLECTIVE_ECHO_COMPLETE'

class NativeCollectiveEchoRefused(SubstrateInvariantViolation):
    pass

@dataclass(frozen=True)
class EchoSuccessorRequest:
    eid:int
    expected_revision_id:UUID
    expected_representation_id:UUID
    idempotency_key:str
    source_event_id:str
    source_agents:tuple[str,...]
    strength:float
    srg_materialization:SRGSuccessorMaterialization|None=None
    world_materialization:WorldDiagnosticSuccessorMaterialization|None=None

    def __post_init__(self):
        if type(self.eid) is not int or self.eid<0:raise ValueError('invalid echo EID')
        if not isinstance(self.expected_revision_id,UUID) or not isinstance(self.expected_representation_id,UUID):
            raise ValueError('echo completion requires exact revision and representation identities')
        if not self.idempotency_key or not self.source_event_id:raise ValueError('echo event and operation key required')
        if not isinstance(self.source_agents,tuple) or not all(isinstance(x,str) and x for x in self.source_agents):
            raise ValueError('source agents must retain their original ordered identifiers')
        if isinstance(self.strength,bool) or not isinstance(self.strength,(int,float)) or not math.isfinite(self.strength):
            raise ValueError('echo strength must be finite')
        for value,kind in ((self.srg_materialization,SRGSuccessorMaterialization),(self.world_materialization,WorldDiagnosticSuccessorMaterialization)):
            if value is not None and not isinstance(value,kind):raise ValueError('invalid successor materialization')

    def intent(self):
        value=dict(eid=self.eid,expected_revision_id=str(self.expected_revision_id),
            expected_representation_id=str(self.expected_representation_id),source_event_id=self.source_event_id,
            source_agents=list(self.source_agents),strength=self.strength)
        if self.srg_materialization is not None:value['srg_materialization']=self.srg_materialization.intent()
        if self.world_materialization is not None:value['world_materialization']=self.world_materialization.intent()
        return value

class NativeCollectiveEchoSuccessor:
    def __init__(self,connection,*,scope,idempotency_namespace_id,dimension,revalidate=lambda:None):
        if not isinstance(scope,NativeMemoryRuntimeScope) or scope.scope_kind!='PRIVATE_AGENT':
            raise ValueError('echo completion requires an admitted private scope')
        if not isinstance(idempotency_namespace_id,UUID) or type(dimension) is not int or dimension<1:
            raise ValueError('echo completion requires exact namespace and representation dimension')
        self.connection,self.scope=connection,scope
        self.namespace,self.dimension=idempotency_namespace_id,dimension
        self.core_id=UUID(bytes=require_current_schema(connection).core_id)
        self.revalidate=revalidate
        self.facade=NativeMemoryCompatibilityFacade(connection)
        self.governance=NativeObjectRevisionGovernanceService(connection)
        self.embeddings=NativeCompatEmbeddingReader(connection)
        self.objects=NativeObjectService(connection)

    def complete(self,request,*,boundary=None):
        if not isinstance(request,EchoSuccessorRequest):raise ValueError('typed echo successor required')
        self.revalidate()
        intent=canonical_intent_text(dict(kind=OPERATION_KIND,core_id=str(self.core_id),
            workspace_id=self.scope.workspace_id,agent_id=self.scope.agent_id,
            source_namespace_id=str(self.scope.legacy_source_namespace_id),
            identity_namespace_id=str(self.scope.identity_namespace_id),semantic_scope_id=str(self.scope.semantic_scope_id),
            dimension=self.dimension,request=request.intent()))

        def result(operation_id):
            row=self.connection.execute('''SELECT o.object_id,o.object_revision_id,o.object_revision_ordinal,
                r.representation_id FROM operation_outputs o JOIN operation_outputs r ON o.operation_id=r.operation_id
                WHERE o.operation_id=? AND o.output_ordinal=0 AND o.output_role='COLLECTIVE_ECHO_COMPLETED'
                  AND o.output_kind='OBJECT' AND r.output_ordinal=1 AND r.output_kind='REPRESENTATION'
                  AND r.output_role='REPRESENTATION_READY' ''',(operation_id,)).fetchone()
            if row is None:return None
            view=self.facade.get_memory_revision(legacy_source_namespace_id=self.scope.legacy_source_namespace_id,
                eid=request.eid,revision_id=UUID(bytes=row[1]))
            if view.object_id!=UUID(bytes=row[0]) or view.revision_ordinal!=row[2]:
                raise NativeCollectiveEchoRefused('echo operation output binding differs')
            vector=self.embeddings._read_exact(view.object_id,view.revision_id,view.revision_ordinal,
                expected_dimension=self.dimension,expected_representation_id=UUID(bytes=row[3]),absent_is_none=False)
            facts=self.governance.get_object_revision_governance(object_id=view.object_id,
                object_revision_id=view.revision_id,object_revision_ordinal=view.revision_ordinal)
            if (facts is None or not facts.facts.collective_export_blocked or not facts.facts.collective_reingest_blocked
                    or view.payload.get('source_event_id')!=request.source_event_id
                    or view.payload.get('source_agents')!=list(request.source_agents)
                    or view.payload.get('strength')!=request.strength):
                raise NativeCollectiveEchoRefused('echo completion facts differ')
            return dict(eid=request.eid,memory_object_id=str(view.object_id),predecessor_revision_id=str(request.expected_revision_id),
                predecessor_revision_ordinal=view.revision_ordinal-1,revision_id=str(view.revision_id),revision_ordinal=view.revision_ordinal,
                representation_id=str(vector.representation_id),vector_sha256=vector.payload_sha256,
                operation_id=str(UUID(bytes=operation_id)),governance=asdict(facts.facts))

        def mutate(tx):
            self.revalidate()
            current=_current_memory(self.connection,self.scope.legacy_source_namespace_id,request.eid)
            if (current['identity_namespace_id']!=self.scope.identity_namespace_id or
                    current['semantic_scope_id']!=self.scope.semantic_scope_id or current['authority_category']!='NOT_APPLICABLE'
                    or current['object_kind']!='LEGACY_CORE_NODE' or current['existence_state']!='EXISTS'):
                raise NativeCollectiveEchoRefused('echo predecessor is outside the admitted private memory scope')
            if current['revision_id']!=request.expected_revision_id:
                raise SubstrateRevisionConflict('echo predecessor changed')
            if current['provenance_id'] is None:raise NativeCollectiveEchoRefused('echo predecessor has no structural provenance')
            e1=self.embeddings.read_current(current['object_id'],expected_dimension=self.dimension)
            if e1 is None or e1.representation_id!=request.expected_representation_id:
                raise SubstrateRevisionConflict('echo representation changed')
            previous=self.governance.get_object_revision_governance(object_id=current['object_id'],
                object_revision_id=current['revision_id'],object_revision_ordinal=current['revision_ordinal'])
            if previous is None:raise NativeCollectiveEchoRefused('echo predecessor has no explicit governance')
            payload=deepcopy(dict(current['payload']))
            for materialization in (request.srg_materialization,request.world_materialization):
                if materialization is None:continue
                if not materialization.validates_predecessor(revision_id=current['revision_id'],revision_ordinal=current['revision_ordinal']):
                    raise SubstrateRevisionConflict('echo live-state materialization is stale')
                payload.update(materialization.payload_contribution())
            payload.update(source_event_id=request.source_event_id,source_agents=list(request.source_agents),strength=float(request.strength))
            payload['governance']=asdict(previous.facts)
            update_governance(payload,{'collective_reingest_blocked':True,'collective_export_blocked':True},
                actor='collective_policy',source='reingest')
            new_governance=NativeMemoryGovernanceFacts(**payload.pop('governance'))
            state=ObjectState(current['identity_namespace_id'],current['semantic_scope_id'],current['object_kind'],
                current['existence_state'],current['lifecycle_state'],current['lifecycle_authoritative'],
                current['governance_state'],current['authority_category'],payload,'JSON',current['provenance_id'])
            oid=native_id_to_bytes(current['object_id']);rid,tid=(native_id_to_bytes(generate_native_id()) for _ in range(2))
            ordinal=current['revision_ordinal']+1
            self.objects._state(state)
            self.objects._revision(tx,rid,oid,ordinal,'NATIVE_ORDINARY',native_id_to_bytes(current['revision_id']),current['revision_ordinal'],state)
            tx.execute('UPDATE objects SET current_revision_id=?,current_revision_ordinal=? WHERE object_id=?',(rid,ordinal,oid))
            _insert_published_governance_for_qualification(tx,object_id=oid,object_revision_id=rid,object_revision_ordinal=ordinal,facts=new_governance)
            tx.execute('INSERT INTO semantic_transitions VALUES (?,?,?,?,?)',(tid,tx.operation_id,OPERATION_KIND,'NATIVE',time.time_ns()))
            tx.execute('INSERT INTO object_revision_effects VALUES (?,?,?,?)',(tid,oid,rid,ordinal))
            tx.execute('''INSERT INTO operation_outputs(operation_id,output_ordinal,output_role,output_kind,
                object_id,object_revision_id,object_revision_ordinal) VALUES (?,0,'COLLECTIVE_ECHO_COMPLETED','OBJECT',?,?,?)''',
                (tx.operation_id,oid,rid,ordinal))
            tx.transitions.append(tid);tx.published.append((oid,rid,ordinal))
            _carry_embedding(tx,e1=e1,object_id=oid,revision_id=rid,ordinal=ordinal,transition_id=tid)
            self.revalidate();tx.validate()
            if boundary is not None:boundary('before_commit')
            return result(tx.operation_id)

        answer=execute_semantic(self.connection,self.namespace,request.idempotency_key,OPERATION_KIND,intent,result,mutate)
        if boundary is not None:boundary('after_commit')
        return answer

# The exact representation publication helper below is copied from the existing
# nornweave native_private_batons._carry_embedding implementation. It is a storage
# operation, not a baton lifecycle or any geometry. Only the error class changes.
def _carry_embedding(tx, *, e1, object_id: bytes, revision_id: bytes,
                     ordinal: int, transition_id: bytes) -> None:
    """Carry a qualified E1 into this successor's atomic semantic transaction.

    This is an exact copy, with a fresh SHA256 expectation established before
    payload publication and a fresh MATCH measurement. All native H4/H8 checks
    run via SubstrateTx.validate before COMMIT. No geometry is recomputed.
    """
    rep, expectation, measurement = (native_id_to_bytes(generate_native_id()) for _ in range(3))
    now = time.time_ns()
    observed = hashlib.sha256(e1.payload_bytes).digest()
    if observed.hex() != e1.payload_sha256 or len(e1.payload_bytes) != e1.expected_payload_byte_length:
        raise NativeCollectiveEchoRefused("qualified baton embedding bytes changed")
    tx.execute(
        """INSERT INTO representations(representation_id,source_kind,source_object_id,
            source_object_revision_id,source_object_revision_ordinal,representation_class,generation,
            derivation_contract_version,encoding_id,dtype,dimension,expected_payload_byte_length,created_at_ns)
            VALUES (?,'OBJECT_REVISION',?,?,?,?,?,?,?,?,?,?,?)""",
        (rep, object_id, revision_id, ordinal, e1.representation_class, e1.generation,
         e1.derivation_contract_version, e1.encoding_id, e1.dtype, e1.dimension,
         e1.expected_payload_byte_length, now),
    )
    for dependency in e1.dependencies:
        tx.execute("INSERT INTO representation_dependencies VALUES (?,?,'DECLARED')",
                   (rep, native_id_to_bytes(dependency)))
    tx.execute(
        """INSERT INTO integrity_expectations(expectation_id,subject_kind,representation_id,
             algorithm_id,expected_value,value_encoding,established_at_ns)
             VALUES (?,'REPRESENTATION',?,'SHA256',?,'RAW',?)""",
        (expectation, rep, observed, now),
    )
    tx.execute("INSERT INTO representation_payloads VALUES (?,?,?,?)", (rep, e1.payload_bytes, len(e1.payload_bytes), now))
    tx.execute("INSERT INTO integrity_measurements VALUES (?,?,'MATCH',?,NULL,?)", (measurement, expectation, observed, now))
    tx.execute("INSERT INTO representation_current_state VALUES (?,'READY','USABLE',?)", (rep, measurement))
    tx.execute("INSERT INTO representation_state_effects VALUES (?,?,'READY','USABLE',?)", (transition_id, rep, measurement))
    tx.execute("INSERT INTO integrity_measurement_effects VALUES (?,?)", (transition_id, measurement))
    tx.execute(
        """INSERT INTO operation_outputs(operation_id,output_ordinal,output_role,output_kind,representation_id)
             VALUES (?,1,'REPRESENTATION_READY','REPRESENTATION',?)""", (tx.operation_id, rep),
    )
    tx.representation_published.append(rep)
    tx.representation_ready.append((rep, expectation, measurement))


