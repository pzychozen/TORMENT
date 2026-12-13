"""Unchanged original A1 fixture constructors; no operator character."""
from pathlib import Path
from torment_service.substrate.compat import NativeMemoryCompatibilityFacade
from torment_service.substrate.connection import open_temporary_test_connection
from torment_service.substrate.ids import generate_native_id, native_id_to_bytes
from torment_service.substrate.motifs import MotifState, NativeMotifService
from torment_service.substrate.schema import create_schema


def _id():
    return generate_native_id()


def _database(tmp_path: Path):
    qualified = open_temporary_test_connection(tmp_path / "native-motifs.db")
    create_schema(qualified.connection)
    connection = qualified.connection
    motif_identity, membership_identity, memory_identity = _id(), _id(), _id()
    motif_scope, alternate_motif_scope, memory_scope = _id(), _id(), _id()
    idempotency, memory_alias, motif_alias, alternate_motif_alias = _id(), _id(), _id(), _id()
    for value, key in (
        (motif_identity, "native-motif-objects"),
        (membership_identity, "native-motif-memberships"),
        (memory_identity, "native-motif-memories"),
    ):
        connection.execute("INSERT INTO identity_namespaces VALUES (?,?,0)", (native_id_to_bytes(value), key))
    for value, key in (
        (motif_scope, "native-motif-scope"),
        (alternate_motif_scope, "native-motif-alternate-scope"),
        (memory_scope, "native-motif-memory-scope"),
    ):
        connection.execute("INSERT INTO semantic_scopes VALUES (?,?,0)", (native_id_to_bytes(value), key))
    connection.execute("INSERT INTO idempotency_namespaces VALUES (?,?)", (native_id_to_bytes(idempotency), "native-motif-idempotency"))
    for value, key in (
        (memory_alias, "native-motif-memory-alias"),
        (motif_alias, "native-motif-alias"),
        (alternate_motif_alias, "native-motif-alternate-alias"),
    ):
        connection.execute("INSERT INTO legacy_source_namespaces VALUES (?,?,0)", (native_id_to_bytes(value), key))
    return {
        "qualified": qualified,
        "connection": connection,
        "motif_identity": motif_identity,
        "membership_identity": membership_identity,
        "memory_identity": memory_identity,
        "motif_scope": motif_scope,
        "alternate_motif_scope": alternate_motif_scope,
        "memory_scope": memory_scope,
        "idempotency": idempotency,
        "memory_alias": memory_alias,
        "motif_alias": motif_alias,
        "alternate_motif_alias": alternate_motif_alias,
    }


def _memory(values, eid: int, *, scope=None):
    return NativeMemoryCompatibilityFacade(values["connection"]).create_memory_state(
        legacy_source_namespace_id=values["memory_alias"],
        idempotency_namespace_id=values["idempotency"],
        idempotency_key=f"memory-{eid}",
        identity_namespace_id=values["memory_identity"],
        semantic_scope_id=scope or values["memory_scope"],
        summary=f"memory {eid}",
        memory_type="reflection",
        logical_step=eid,
    )


def _state(values, *, motif_id="motif_reflection_0001", scope=None, step=102, strength=0.7, centroid=(0.25, -0.5, 0.75)):
    return MotifState(
        scope or values["motif_scope"],
        motif_id,
        "reflection",
        "Synthetic reflection basin",
        centroid,
        strength,
        0.8,
        ("aria", "nox"),
        101,
        step,
        {"algorithm": "already-decided-test"},
        {"test_marker": "native-motif"},
    )


def _create(values, memory, *, key="motif-create", state=None, alias=None):
    return NativeMotifService(values["connection"]).create_motif_with_member(
        idempotency_namespace_id=values["idempotency"],
        idempotency_key=key,
        motif_identity_namespace_id=values["motif_identity"],
        membership_identity_namespace_id=values["membership_identity"],
        motif_alias_namespace_id=alias or values["motif_alias"],
        state=state or _state(values),
        member_object_id=memory.object_id,
    )
