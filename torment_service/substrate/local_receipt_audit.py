"""Read-only lifecycle audit of ORIGINAL TORMENT's exact-operation receipts.

No progress extension, accepted ordinals, fabricated chronology or new rows.
Pending/uncertain states are valid evidence, never permission to rerun cognition.
"""
from . import native_public_mutation_receipts as receipts
from .errors import SubstrateInvariantViolation

def audit_all(connection, core_id, runtime=None):
    rows = connection.execute(
        "SELECT idempotency_namespace_id,idempotency_key,operation_kind,canonical_intent_json "
        "FROM operations WHERE operation_kind LIKE 'NATIVE_PUBLIC_MUTATION_RECEIPT%'"
    ).fetchall()
    groups = {}
    kinds = {'RESERVED': receipts._RESERVED_KIND, 'COGNITION_STARTED': receipts._COGNITION_STARTED_KIND,
             'PREPARED': receipts._PREPARED_KIND, 'COMPLETE': receipts._COMPLETE_KIND}
    for namespace, key, kind, text in rows:
        if kind not in kinds.values():
            raise SubstrateInvariantViolation('unknown public receipt stage')
        stage = next(s for s, value in kinds.items() if value == kind)
        payload = receipts._decode_payload(text)
        operation = payload.get('native_operation_key')
        if not isinstance(operation, str) or not operation or key != receipts._key(stage, operation):
            raise SubstrateInvariantViolation('public receipt key does not bind its exact operation')
        group = groups.setdefault((namespace, operation), {})
        if stage in group:
            raise SubstrateInvariantViolation('duplicate public receipt stage')
        group[stage] = text
    for (namespace, operation), group in groups.items():
        if 'RESERVED' not in group:
            raise SubstrateInvariantViolation('public receipt lacks reservation')
        reservation = receipts._decode_reservation(group['RESERVED'])
        if reservation.payload['native_core_id'] != str(core_id):
            raise SubstrateInvariantViolation('public receipt belongs to another core')
        if runtime is not None:
            if reservation.workspace_id != runtime.workspace_id:
                raise SubstrateInvariantViolation('public receipt belongs to another workspace')
            scope = runtime.lookup_private(reservation.agent_id).fabric_routing_scope
            if scope.idempotency_namespace_id.bytes != namespace:
                raise SubstrateInvariantViolation('public receipt namespace does not bind its character')
        if 'COGNITION_STARTED' in group:
            receipts._decode_stage(group['COGNITION_STARTED'], reservation, 'COGNITION_STARTED')
        if 'PREPARED' in group:
            if 'COGNITION_STARTED' not in group:
                raise SubstrateInvariantViolation('prepared receipt lacks cognition fence')
            prepared = receipts._decode_prepared_payload(group['PREPARED'], reservation)
            receipts._decode_prepared(group['PREPARED'], reservation)
        if 'COMPLETE' in group:
            if 'PREPARED' not in group:
                raise SubstrateInvariantViolation('complete receipt lacks prepared evidence')
            receipts._decode_complete(group['COMPLETE'], reservation,
                                     expected_prepared_digest=prepared['prepared_digest'])
    return {'operations': len(groups), 'stages': len(rows)}
