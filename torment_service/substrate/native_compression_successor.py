"""Staged native compression successor: storage integration, not compression policy.

Publication follows the existing NativeTypedMemorySuccessorService pattern.
CompressionExecutor remains the authority for every numerical patch value.
This module has no application/profile entry point until end-to-end qualification.
"""
from __future__ import annotations
from dataclasses import dataclass,replace
import hashlib,json,math,sqlite3
from typing import Any,Callable,Literal,Mapping
from uuid import UUID
from torment_service.substrate.canonical_intent import canonical_intent_text
from torment_service.substrate.compat_embedding_reader import NativeCompatEmbeddingReader,QualifiedCompatEmbedding
from torment_service.substrate.errors import SubstrateIdempotencyConflict,SubstrateInvariantViolation,SubstrateObjectNotFound,SubstrateRevisionConflict
from torment_service.substrate.ids import generate_native_id,native_id_to_bytes
from torment_service.substrate.native_srg_runtime import SRGSuccessorMaterialization
from torment_service.substrate.native_world_runtime import WorldDiagnosticSuccessorMaterialization
from torment_service.substrate.object_revision_governance import NativeMemoryGovernanceFacts,NativeObjectRevisionGovernanceService,_insert_published_governance_for_qualification
from torment_service.substrate.objects import NativeObjectService,ObjectState,SubstrateTx,execute_semantic
from torment_service.substrate.representations import INTEGRITY_ALGORITHM_SHA256,INTEGRITY_VALUE_ENCODING_RAW,NativeRepresentationService,RepresentationIntegrityExpectationRequest,RepresentationReadyRequest,RepresentationRequest
from torment_service.substrate.schema import require_current_schema
_MEMORY_OBJECT_KIND='LEGACY_CORE_NODE'
_SUCCESSOR_OPERATION_KIND='NATIVE_MEMORY_COMPRESSION'

class StaleCompressionPlanError(SubstrateRevisionConflict):
    pass

@dataclass(frozen=True)
class CompressionSuccessorPatch:
    """Exact fields produced by the unchanged CompressionExecutor only."""
    route: Literal['short_path','long_path']
    strength: float
    step: int
    score: float
    tier: str | None = None

    def __post_init__(self):
        if self.route not in ('short_path','long_path'):
            raise ValueError('unknown compression route')
        if type(self.step) is not int or self.step<0:
            raise ValueError('compression step must be a nonnegative integer')
        for value in (self.strength,self.score):
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
                raise ValueError('compression values must be finite numbers')
        if self.route=='short_path' and not isinstance(self.tier,str):
            raise ValueError('short path must retain its executor-selected tier')
        if self.route=='long_path' and self.tier is not None:
            raise ValueError('long path must retain its original field shape')

    @classmethod
    def from_executor_patch(cls,patch):
        if not isinstance(patch,dict):raise ValueError('compression patch must be a dictionary')
        short=patch.get('compression_route')=='short_path'
        keys=({'strength','compressed','compressed_step','compression_route','compression_score','compression_tier'} if short else
              {'strength','exported_deep','exported_step','compression_route','compression_score'})
        if set(patch)!=keys or patch.get('compressed' if short else 'exported_deep') is not True:
            raise ValueError('patch does not match an existing CompressionExecutor output')
        result=cls(patch['compression_route'],patch['strength'],patch['compressed_step' if short else 'exported_step'],
                   patch['compression_score'],patch.get('compression_tier'))
        if result.payload_contribution()!=patch:raise ValueError('compression patch conversion changed values')
        return result

    def payload_contribution(self):
        result=dict(strength=self.strength,compression_route=self.route,compression_score=self.score)
        if self.route=='short_path':
            result.update(compressed=True,compressed_step=self.step,compression_tier=self.tier)
        else:result.update(exported_deep=True,exported_step=self.step)
        return result

    def intent(self):return self.payload_contribution()


@dataclass(frozen=True)
class NativeCompressionSuccessorRequest:
    """Closed compression successor request; values come from the existing executor."""

    legacy_source_namespace_id: UUID
    eid: int
    expected_revision_id: UUID
    expected_representation_id: UUID
    idempotency_namespace_id: UUID
    idempotency_key: str
    expected_dimension: int
    patch: CompressionSuccessorPatch
    srg_materialization: SRGSuccessorMaterialization | None = None
    world_diagnostic_materialization: WorldDiagnosticSuccessorMaterialization | None = None

    def __post_init__(self) -> None:
        for field_name in (
            "legacy_source_namespace_id", "expected_revision_id",
            "expected_representation_id", "idempotency_namespace_id",
        ):
            if not isinstance(getattr(self, field_name), UUID):
                raise ValueError(f"{field_name} must be a UUID")
        if not isinstance(self.idempotency_key, str) or not self.idempotency_key:
            raise ValueError("idempotency_key must be non-empty text")
        for field_name in ("eid", "expected_dimension"):
            value = getattr(self, field_name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer")
        if self.expected_dimension < 1:
            raise ValueError("expected_dimension must be positive")
        if not isinstance(self.patch, CompressionSuccessorPatch):
            raise ValueError("patch must be CompressionSuccessorPatch")
        if self.srg_materialization is not None and not isinstance(
            self.srg_materialization, SRGSuccessorMaterialization
        ):
            raise ValueError("srg_materialization must be SRGSuccessorMaterialization")
        if self.world_diagnostic_materialization is not None and not isinstance(
            self.world_diagnostic_materialization, WorldDiagnosticSuccessorMaterialization
        ):
            raise ValueError("world_diagnostic_materialization must be WorldDiagnosticSuccessorMaterialization")

@dataclass(frozen=True)
class NativeCompressionSuccessorSourceResult:
    """Committed typed compression successor before representation continuity."""

    memory_object_id: UUID
    predecessor_revision_id: UUID
    predecessor_revision_ordinal: int
    revision_id: UUID
    revision_ordinal: int
    eid: int
    transition_id: UUID
    operation_id: UUID
    e1_witness: QualifiedCompatEmbedding

@dataclass(frozen=True)
class NativeCompressionSuccessorResult:
    source: NativeCompressionSuccessorSourceResult
    e1_representation_id: UUID
    e2_representation_id: UUID
    e2_expectation_id: UUID
    pending_operation_id: UUID
    expectation_operation_id: UUID
    ready_operation_id: UUID

@dataclass(frozen=True)
class _SuccessorPlan:
    request: NativeCompressionSuccessorRequest
    current: Mapping[str, Any]
    state: ObjectState
    governance: NativeMemoryGovernanceFacts
    e1_witness: QualifiedCompatEmbedding

class NativeCompressionSuccessorService:
    """Closed R(n+1) publisher for compression only."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        require_current_schema(connection)
        self._connection = connection
        self._objects = NativeObjectService(connection)
        self._governance = NativeObjectRevisionGovernanceService(connection)
        self._embeddings = NativeCompatEmbeddingReader(connection)
        self._representations = NativeRepresentationService(connection)

    def recover_committed(self, *, idempotency_namespace_id: UUID, idempotency_key: str) -> NativeCompressionSuccessorResult:
        """Complete a known committed source; never infer a new compression decision."""
        row = self._connection.execute(
            'SELECT operation_kind,canonical_intent_json FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',
            (native_id_to_bytes(idempotency_namespace_id),_successor_subkey(idempotency_key,'SOURCE')),
        ).fetchone()
        if row is None:
            raise SubstrateObjectNotFound('No committed compression source exists for this owner/key')
        intent=_intent_mapping(row[1])
        if row[0]!=_SUCCESSOR_OPERATION_KIND or intent.get('kind')!=_SUCCESSOR_OPERATION_KIND:
            raise SubstrateInvariantViolation('Operation is not a native compression source')
        try:
            c=intent['retry_contract']
            request=NativeCompressionSuccessorRequest(
                legacy_source_namespace_id=UUID(c['legacy_source_namespace_id']),eid=c['eid'],
                expected_revision_id=UUID(c['expected_revision_id']),
                expected_representation_id=UUID(c['expected_representation_id']),
                idempotency_namespace_id=idempotency_namespace_id,idempotency_key=idempotency_key,
                expected_dimension=c['expected_dimension'],patch=CompressionSuccessorPatch.from_executor_patch(c['patch']),
                srg_materialization=SRGSuccessorMaterialization.from_intent(c['srg_materialization']) if 'srg_materialization' in c else None,
                world_diagnostic_materialization=WorldDiagnosticSuccessorMaterialization.from_intent(c['world_diagnostic_materialization']) if 'world_diagnostic_materialization' in c else None)
            if _successor_retry_contract(request)!=c:
                raise ValueError('Stored retry fields are not exact')
        except (KeyError,TypeError,ValueError) as exc:
            raise SubstrateInvariantViolation('Committed compression request is malformed') from exc
        return self.publish_compression(request)

    def is_complete(self, request: NativeCompressionSuccessorRequest) -> bool:
        """Read both durable source and representation facts without creating any."""
        row = self._connection.execute(
            'SELECT operation_id,operation_kind,canonical_intent_json FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',
            (native_id_to_bytes(request.idempotency_namespace_id), _successor_subkey(request.idempotency_key,'SOURCE')),
        ).fetchone()
        if row is None:
            return False
        intent = _intent_mapping(row[2])
        if row[1] != _SUCCESSOR_OPERATION_KIND or intent.get('retry_contract') != _successor_retry_contract(request):
            raise SubstrateIdempotencyConflict('compression completion does not match requested operation')
        source = self._source_result_for_operation(row[0])
        if source is None:
            raise SubstrateInvariantViolation('compression source result is unavailable')
        ready_row = self._connection.execute(
            'SELECT operation_id FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',
            (native_id_to_bytes(request.idempotency_namespace_id), _successor_subkey(request.idempotency_key,'READY')),
        ).fetchone()
        if ready_row is None:
            return False
        ready = self._representations._ready_result(ready_row[0])
        if ready is None:
            raise SubstrateInvariantViolation('compression ready result is unavailable')
        e1 = self._embeddings.read_historical(source.e1_witness)
        if self._representations.read_representation_payload(ready.representation_id) != e1.payload_bytes:
            raise SubstrateInvariantViolation('compression representation continuity differs')
        gov = self._governance.get_object_revision_governance(
            object_id=source.memory_object_id, object_revision_id=source.revision_id,
            object_revision_ordinal=source.revision_ordinal)
        if gov is None or list(gov.facts.as_storage_tuple()) != intent['predecessor']['governance']:
            raise SubstrateInvariantViolation('compression governance continuity differs')
        return True

    def publish_compression(
        self,
        request: NativeCompressionSuccessorRequest,
        *,
        _test_stop_after: Literal["source", "pending", "expectation", "ready"] | None = None,
        on_source_committed: Callable[[NativeCompressionSuccessorSourceResult], None] | None = None,
    ) -> NativeCompressionSuccessorResult:
        if not isinstance(request, NativeCompressionSuccessorRequest):
            raise ValueError("a NativeCompressionSuccessorRequest is required")
        source = self._source(request)
        if on_source_committed is not None:
            on_source_committed(source)
        if _test_stop_after == "source":
            raise RuntimeError("forced interruption after committed typed successor")
        e1 = self._embeddings.read_historical(source.e1_witness)
        source = replace(source, e1_witness=e1)
        pending = self._representations.create_representation_pending(
            idempotency_namespace_id=request.idempotency_namespace_id,
            idempotency_key=_successor_subkey(request.idempotency_key, "PENDING"),
            request=RepresentationRequest(
                "OBJECT_REVISION", source.memory_object_id, source.revision_id,
                None, None, e1.representation_class, e1.generation,
                e1.derivation_contract_version, e1.encoding_id, e1.dtype,
                e1.dimension, e1.dependencies, None, e1.expected_payload_byte_length,
            ),
        )
        if _test_stop_after == "pending":
            raise RuntimeError("forced interruption after typed successor pending")
        expectation = self._representations.establish_representation_integrity_expectation(
            idempotency_namespace_id=request.idempotency_namespace_id,
            idempotency_key=_successor_subkey(request.idempotency_key, "EXPECTATION"),
            request=RepresentationIntegrityExpectationRequest(
                pending.representation_id, INTEGRITY_ALGORITHM_SHA256,
                bytes.fromhex(e1.payload_sha256), INTEGRITY_VALUE_ENCODING_RAW,
            ),
        )
        if _test_stop_after == "expectation":
            raise RuntimeError("forced interruption after typed successor expectation")
        ready = self._representations.publish_representation_ready(
            idempotency_namespace_id=request.idempotency_namespace_id,
            idempotency_key=_successor_subkey(request.idempotency_key, "READY"),
            request=RepresentationReadyRequest(
                pending.representation_id, e1.representation_class, e1.generation,
                e1.derivation_contract_version, e1.encoding_id, e1.payload_bytes,
            ),
        )
        result = NativeCompressionSuccessorResult(
            source, e1.representation_id, ready.representation_id, expectation.expectation_id,
            self._operation_id(request, "PENDING"), self._operation_id(request, "EXPECTATION"),
            self._operation_id(request, "READY"),
        )
        if _test_stop_after == "ready":
            raise RuntimeError("forced interruption after typed successor ready")
        return result

    def _source(self, request: NativeCompressionSuccessorRequest) -> NativeCompressionSuccessorSourceResult:
        source_key = _successor_subkey(request.idempotency_key, "SOURCE")
        prior = self._connection.execute(
            "SELECT operation_id,canonical_intent_json FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?",
            (native_id_to_bytes(request.idempotency_namespace_id), source_key),
        ).fetchone()
        if prior is not None:
            if _intent_mapping(prior[1]).get("retry_contract") != _successor_retry_contract(request):
                raise SubstrateIdempotencyConflict("compression idempotency intent differs")
            result = self._source_result_for_operation(prior[0])
            if result is None:
                raise SubstrateInvariantViolation("existing typed successor source is incomplete")
            return result
        plan = self._prepare_source(request)
        return execute_semantic(
            self._connection, request.idempotency_namespace_id, source_key,
            _SUCCESSOR_OPERATION_KIND, _successor_source_intent(plan), self._source_result_for_operation,
            lambda tx: self._commit_source(tx, plan),
        )

    def _prepare_source(self, request: NativeCompressionSuccessorRequest) -> _SuccessorPlan:
        current = _current_memory(self._connection, request.legacy_source_namespace_id, request.eid)
        if current["revision_id"] != request.expected_revision_id:
            raise StaleCompressionPlanError("expected compression predecessor is not current")
        if current["authority_category"] != "NOT_APPLICABLE":
            raise SubstrateInvariantViolation("compression target has authorizing authority")
        governance = self._governance.get_object_revision_governance(
            object_id=current["object_id"], object_revision_id=current["revision_id"],
            object_revision_ordinal=current["revision_ordinal"],
        )
        if governance is None:
            raise SubstrateInvariantViolation("compression target requires explicit current governance")
        if current["provenance_id"] is None:
            raise SubstrateInvariantViolation("compression target requires structural provenance")
        e1 = self._embeddings.read_current(current["object_id"], expected_dimension=request.expected_dimension)
        if e1 is None or e1.representation_id != request.expected_representation_id:
            raise StaleCompressionPlanError("expected qualified compression embedding is stale")
        _validate_materializations(request, current)
        payload = dict(current["payload"])
        if request.srg_materialization is not None:
            payload.update(request.srg_materialization.payload_contribution())
        if request.world_diagnostic_materialization is not None:
            payload.update(request.world_diagnostic_materialization.payload_contribution())
        payload.update(request.patch.payload_contribution())
        state = ObjectState(
            current["identity_namespace_id"], current["semantic_scope_id"], current["object_kind"],
            current["existence_state"], current["lifecycle_state"], current["lifecycle_authoritative"],
            current["governance_state"], current["authority_category"], payload, "JSON", current["provenance_id"],
        )
        return _SuccessorPlan(request, current, state, governance.facts, e1)

    def _commit_source(self, tx: SubstrateTx, plan: _SuccessorPlan) -> NativeCompressionSuccessorSourceResult:
        request, expected = plan.request, plan.current
        current = _current_memory(self._connection, request.legacy_source_namespace_id, request.eid)
        if (
            current["object_id"] != expected["object_id"]
            or current["revision_id"] != request.expected_revision_id
            or current["revision_ordinal"] != expected["revision_ordinal"]
        ):
            raise StaleCompressionPlanError("compression predecessor changed before successor commit")
        _validate_materializations(request, current)
        e1 = self._embeddings.read_current(current["object_id"], expected_dimension=request.expected_dimension)
        if e1 is None or e1.intent() != plan.e1_witness.intent():
            raise StaleCompressionPlanError("qualified compression E1 witness changed before successor commit")
        governance = self._governance.get_object_revision_governance(
            object_id=current["object_id"], object_revision_id=current["revision_id"],
            object_revision_ordinal=current["revision_ordinal"],
        )
        if governance is None or governance.facts != plan.governance:
            raise StaleCompressionPlanError("compression governance changed before successor commit")
        if current["provenance_id"] != plan.state.provenance_id:
            raise StaleCompressionPlanError("compression provenance changed before successor commit")
        revision_id, transition_id = _new(), _new()
        revision_ordinal = current["revision_ordinal"] + 1
        object_id = native_id_to_bytes(current["object_id"])
        self._objects._state(plan.state)
        self._objects._revision(
            tx, revision_id, object_id, revision_ordinal, "NATIVE_ORDINARY",
            native_id_to_bytes(request.expected_revision_id), current["revision_ordinal"], plan.state,
        )
        tx.execute(
            "UPDATE objects SET current_revision_id=?,current_revision_ordinal=? WHERE object_id=?",
            (revision_id, revision_ordinal, object_id),
        )
        _insert_published_governance_for_qualification(
            tx, object_id=object_id, object_revision_id=revision_id,
            object_revision_ordinal=revision_ordinal, facts=plan.governance,
        )
        tx.execute(
            "INSERT INTO semantic_transitions VALUES (?,?,?,?,0)",
            (transition_id, tx.operation_id, _SUCCESSOR_OPERATION_KIND, "NATIVE"),
        )
        tx.execute(
            "INSERT INTO object_revision_effects VALUES (?,?,?,?)",
            (transition_id, object_id, revision_id, revision_ordinal),
        )
        tx.execute(
            """INSERT INTO operation_outputs(
                   operation_id,output_ordinal,output_role,output_kind,
                   object_id,object_revision_id,object_revision_ordinal
               ) VALUES (?,?,?,?,?,?,?)""",
            (tx.operation_id, 0, "MEMORY_COMPRESSION", "OBJECT", object_id, revision_id, revision_ordinal),
        )
        _validate_successor_publication(
            tx, transition_id, object_id, revision_id, revision_ordinal, plan.governance,
        )
        tx.transitions.append(transition_id)
        tx.published.append((object_id, revision_id, revision_ordinal))
        return NativeCompressionSuccessorSourceResult(
            current["object_id"], request.expected_revision_id, current["revision_ordinal"],
            UUID(bytes=revision_id), revision_ordinal, request.eid, UUID(bytes=transition_id),
            UUID(bytes=tx.operation_id), plan.e1_witness,
        )

    def _source_result_for_operation(self, operation_id: bytes) -> NativeCompressionSuccessorSourceResult | None:
        row = self._connection.execute(
            """SELECT t.transition_id,o.object_id,o.object_revision_id,o.object_revision_ordinal
                 FROM semantic_transitions t JOIN operation_outputs o ON o.operation_id=t.operation_id
                WHERE t.operation_id=? AND t.transition_kind=? AND o.output_ordinal=0
                  AND o.output_role='MEMORY_COMPRESSION' AND o.output_kind='OBJECT'""",
            (operation_id, _SUCCESSOR_OPERATION_KIND),
        ).fetchone()
        intent_row = self._connection.execute(
            "SELECT canonical_intent_json FROM operations WHERE operation_id=?", (operation_id,),
        ).fetchone()
        if row is None or intent_row is None:
            return None
        try:
            intent = _intent_mapping(intent_row[0])
            predecessor = intent["predecessor"]
            contract = intent["retry_contract"]
            witness = QualifiedCompatEmbedding.from_intent(intent["e1_witness"], b"")
            return NativeCompressionSuccessorSourceResult(
                UUID(bytes=row[1]), UUID(str(predecessor["revision_id"])),
                int(predecessor["revision_ordinal"]), UUID(bytes=row[2]), int(row[3]),
                int(contract["eid"]), UUID(bytes=row[0]), UUID(bytes=operation_id), witness,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise SubstrateInvariantViolation("stored typed successor result is malformed") from exc

    def _operation_id(self, request: NativeCompressionSuccessorRequest, suffix: str) -> UUID:
        row = self._connection.execute(
            "SELECT operation_id FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?",
            (native_id_to_bytes(request.idempotency_namespace_id), _successor_subkey(request.idempotency_key, suffix)),
        ).fetchone()
        if row is None:
            raise SubstrateInvariantViolation("typed successor representation operation is missing")
        return UUID(bytes=row[0])

def _successor_retry_contract(request: NativeCompressionSuccessorRequest) -> dict[str, Any]:
    result: dict[str, Any] = {
        "legacy_source_namespace_id": str(request.legacy_source_namespace_id),
        "eid": request.eid,
        "expected_revision_id": str(request.expected_revision_id),
        "expected_representation_id": str(request.expected_representation_id),
        "expected_dimension": request.expected_dimension,
        "patch": request.patch.intent(),
    }
    if request.srg_materialization is not None:
        result["srg_materialization"] = request.srg_materialization.intent()
    if request.world_diagnostic_materialization is not None:
        result["world_diagnostic_materialization"] = request.world_diagnostic_materialization.intent()
    return result

def _successor_source_intent(plan: _SuccessorPlan) -> str:
    current = plan.current
    return canonical_intent_text({
        "kind": _SUCCESSOR_OPERATION_KIND,
        "retry_contract": _successor_retry_contract(plan.request),
        "predecessor": {
            "object_id": str(current["object_id"]),
            "revision_id": str(current["revision_id"]),
            "revision_ordinal": current["revision_ordinal"],
            "provenance_id": str(current["provenance_id"]),
            "governance": list(plan.governance.as_storage_tuple()),
        },
        "patch": plan.request.patch.intent(),
        "e1_witness": plan.e1_witness.intent(),
        "source_state": {
            "identity_namespace_id": str(plan.state.identity_namespace_id),
            "semantic_scope_id": str(plan.state.semantic_scope_id),
            "object_kind": plan.state.object_kind,
            "existence_state": plan.state.existence_state,
            "lifecycle_state": plan.state.lifecycle_state,
            "lifecycle_authoritative": plan.state.lifecycle_authoritative,
            "governance_state": plan.state.governance_state,
            "authority_category": plan.state.authority_category,
            "payload": plan.state.payload,
        },
    })

def _successor_subkey(base: str, suffix: str) -> str:
    return f"NATIVE_COMPRESSION_SUCCESSOR:{suffix}:{base}"

def _current_memory(connection: sqlite3.Connection, namespace: UUID, eid: int) -> dict[str, Any]:
    rows = connection.execute(
        """SELECT o.object_id,o.identity_namespace_id,o.object_kind,
                  r.object_revision_id,r.revision_ordinal,r.effective_semantic_scope_id,
                  r.existence_state,r.lifecycle_state,r.lifecycle_authoritative,
                  r.governance_state,r.authority_category,r.provenance_id,
                  r.payload_format,r.payload_text
             FROM legacy_object_aliases a
             JOIN objects o ON o.object_id=a.object_id
             JOIN object_revisions r ON r.object_id=o.object_id
               AND r.object_revision_id=o.current_revision_id
               AND r.revision_ordinal=o.current_revision_ordinal
            WHERE a.legacy_source_namespace_id=? AND a.alias_kind='EID' AND a.alias_value=?""",
        (native_id_to_bytes(namespace), str(eid)),
    ).fetchall()
    if not rows:
        raise SubstrateObjectNotFound("compression memory EID alias was not found")
    if len(rows) != 1:
        raise SubstrateInvariantViolation("compression memory EID alias is ambiguous")
    row = rows[0]
    if row[2] != _MEMORY_OBJECT_KIND:
        raise SubstrateInvariantViolation("compression memory EID is not a LEGACY_CORE_NODE")
    if row[12] != "JSON" or row[13] is None:
        raise SubstrateInvariantViolation("compression memory current payload is not JSON")
    try:
        payload = json.loads(row[13])
    except (TypeError, json.JSONDecodeError) as exc:
        raise SubstrateInvariantViolation("compression memory current payload is invalid JSON") from exc
    if not isinstance(payload, dict):
        raise SubstrateInvariantViolation("compression memory current payload is not an object")
    return {
        "object_id": UUID(bytes=row[0]), "identity_namespace_id": UUID(bytes=row[1]),
        "object_kind": row[2], "revision_id": UUID(bytes=row[3]),
        "revision_ordinal": row[4], "semantic_scope_id": UUID(bytes=row[5]),
        "existence_state": row[6], "lifecycle_state": row[7],
        "lifecycle_authoritative": bool(row[8]), "governance_state": row[9],
        "authority_category": row[10], "provenance_id": UUID(bytes=row[11]) if row[11] else None,
        "payload": payload,
    }

def _validate_materializations(request: NativeCompressionSuccessorRequest, current: Mapping[str, Any]) -> None:
    for materialization, label in (
        (request.srg_materialization, "SRG"),
        (request.world_diagnostic_materialization, "world diagnostic"),
    ):
        if materialization is not None and not materialization.validates_predecessor(
            revision_id=current["revision_id"], revision_ordinal=current["revision_ordinal"],
        ):
            raise StaleCompressionPlanError(f"{label} materialization predecessor is stale")

def _validate_successor_publication(
    tx: SubstrateTx, transition_id: bytes, object_id: bytes, revision_id: bytes,
    revision_ordinal: int, governance: NativeMemoryGovernanceFacts,
) -> None:
    if tx.execute(
        "SELECT 1 FROM object_revision_effects WHERE transition_id=? AND object_id=? AND object_revision_id=? AND object_revision_ordinal=?",
        (transition_id, object_id, revision_id, revision_ordinal),
    ).fetchone() is None:
        raise SubstrateInvariantViolation("typed successor transition omits its R(n+1) effect")
    if tx.execute(
        "SELECT output_role,output_kind,object_id,object_revision_id,object_revision_ordinal FROM operation_outputs WHERE operation_id=?",
        (tx.operation_id,),
    ).fetchall() != [("MEMORY_COMPRESSION", "OBJECT", object_id, revision_id, revision_ordinal)]:
        raise SubstrateInvariantViolation("typed successor outputs do not match R(n+1)")
    if tx.execute(
        """SELECT protected,non_shareable,collective_export_blocked,
                  collective_reingest_blocked,decay_accelerated
             FROM object_revision_governance
            WHERE object_id=? AND object_revision_id=? AND object_revision_ordinal=?""",
        (object_id, revision_id, revision_ordinal),
    ).fetchone() != governance.as_storage_tuple():
        raise SubstrateInvariantViolation("typed successor has no exact governance")

def _intent_mapping(value: str) -> dict[str, Any]:
    try:
        decoded = json.loads(value)
    except (TypeError, json.JSONDecodeError) as exc:
        raise SubstrateInvariantViolation("stored compression operation intent is malformed") from exc
    if not isinstance(decoded, dict):
        raise SubstrateInvariantViolation("stored compression operation intent is not an object")
    return decoded

def _new() -> bytes:
    return native_id_to_bytes(generate_native_id())
