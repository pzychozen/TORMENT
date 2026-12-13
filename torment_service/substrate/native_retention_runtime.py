"""Native post-write retention binding, with unchanged mathematical consumers."""
from dataclasses import dataclass
import json
from pathlib import Path

from .native_compression_operation import NativeCompressionOperationOwner
from .native_compression_events import NativeCompressionEventRuntime
from torment_service.coherence_field import compute_coherence_field
from torment_service.substrate.fabric_native_routing import NativeFabricRoutingScope
from torment_service.substrate.native_memory_runtime_access import NativePostWriteMemoryAccess
from torment_service.substrate.native_srg_runtime import NativeSRGTransientRuntime
from torment_service.substrate.native_world_runtime import NativeWorldRuntime
from torment_service.substrate.motif_runtime_reader import NativeMotifRuntimeReader
from torment_service.substrate.native_srg_runtime import SRGSuccessorMaterialization
from torment_service.substrate.native_world_runtime import WorldDiagnosticSuccessorMaterialization

RETENTION_CONTRACT='torment.native-event-retention/1'


def recover_native_retention(connection, *, capability, private_scope, data_root):
    """Resume only already frozen operations, before another native mutation."""
    from torment_service.fabric import _agent_dir
    native=private_scope.runtime_scope
    root=Path(data_root).resolve(strict=True)
    directory=Path(_agent_dir(str(root),native.workspace_id,native.agent_id))/'native_retention'
    if not directory.exists():
        return ()
    dimension=capability.binding.representation_lane.dimension
    operations=NativeCompressionOperationOwner(connection,directory,trusted_root=root,
        source_namespace_id=native.legacy_source_namespace_id,
        idempotency_namespace_id=private_scope.idempotency_namespace_id,dimension=dimension)
    srg=NativeSRGTransientRuntime(connection,legacy_source_namespace_id=native.legacy_source_namespace_id,process_state=capability.srg_process_state)
    world=NativeWorldRuntime(connection,legacy_source_namespace_id=native.legacy_source_namespace_id,expected_dimension=dimension,process_state=capability.world_process_state)
    def synchronize(source):
        world.synchronize_reinforcement_successor(eid=source.eid,memory_object_id=source.memory_object_id,
            predecessor_revision_id=source.predecessor_revision_id,predecessor_revision_ordinal=source.predecessor_revision_ordinal,
            successor_revision_id=source.revision_id,successor_revision_ordinal=source.revision_ordinal)
    def acknowledge(plan,result):
        for name,kind,runtime in (('srg',SRGSuccessorMaterialization,srg),('world',WorldDiagnosticSuccessorMaterialization,world)):
            if name in plan['materializations']:
                runtime.acknowledge_materialized_successor(kind.from_intent(plan['materializations'][name]),
                    eid=result.source.eid,successor_revision_id=result.source.revision_id)
    try:
        world.ensure_initialized()
        return operations.recover_pending(on_source_committed=synchronize,on_completed=acknowledge)
    finally:
        operations.close_checked()


@dataclass(frozen=True)
class NativeRetentionRuntimeBinding:
    private_scope: NativeFabricRoutingScope
    private_domain_id: str
    contract: str = RETENTION_CONTRACT

    def __post_init__(self):
        if not isinstance(self.private_scope,NativeFabricRoutingScope) or self.private_scope.runtime_scope.scope_kind!='PRIVATE_AGENT':
            raise ValueError('retention must bind an actual private native scope')
        if not isinstance(self.private_domain_id,str) or not self.private_domain_id:
            raise ValueError('retention requires the admitted private motif domain')
        if self.contract!=RETENTION_CONTRACT:
            raise ValueError('unknown native retention runtime contract')


def run_native_retention(connection,*,capability,binding,owner,context,parent_native_operation_key):
    from torment_service.fabric import _agent_dir
    if not isinstance(binding,NativeRetentionRuntimeBinding):
        raise ValueError('native retention requires explicit runtime binding')
    scope=binding.private_scope
    native=scope.runtime_scope
    if native.workspace_id!=context.workspace_id or native.agent_id!=context.agent_id:
        raise ValueError('retention context differs from its private owner')
    if not owner._compress_enable or int(context.step)<owner._compress_min_step:
        return None
    dimension=capability.binding.representation_lane.dimension
    data_root=Path(owner.data_dir).resolve(strict=True)
    directory=Path(_agent_dir(str(data_root),context.workspace_id,context.agent_id))/'native_retention'
    operations=NativeCompressionOperationOwner(connection,directory,trusted_root=data_root,
        source_namespace_id=native.legacy_source_namespace_id,
        idempotency_namespace_id=scope.idempotency_namespace_id,dimension=dimension)
    memory=NativePostWriteMemoryAccess(connection,legacy_source_namespace_id=native.legacy_source_namespace_id,expected_dimension=dimension)
    srg=NativeSRGTransientRuntime(connection,legacy_source_namespace_id=native.legacy_source_namespace_id,process_state=capability.srg_process_state)
    world=NativeWorldRuntime(connection,legacy_source_namespace_id=native.legacy_source_namespace_id,expected_dimension=dimension,process_state=capability.world_process_state)
    motifs=NativeMotifRuntimeReader(connection)

    def coherence():
        from torment_service.motif_options import from_prepared
        if not from_prepared(context).memory:
            return None
        # Use the native motif reader's actual membership/count semantics,
        # including retained motif residue, then the original field function.
        rows=motifs.project_coherence_field_rows(motif_alias_namespace_id=scope.motif_alias_namespace_id,
            domain_id=binding.private_domain_id,expected_dimension=dimension,semantic_scope_id=native.semantic_scope_id)
        return compute_coherence_field(rows)

    def current_memberships():
        from torment_service.motif_options import from_prepared
        if not from_prepared(context).memory:
            return {}
        # Current identity-bound relationships, not birth response IDs or
        # historical/retired edges. A split partitions these relationships;
        # an existing merge retires the dropped motif and unions its members.
        by_source={}
        for motif in motifs.list_runtime_motifs(motif_alias_namespace_id=scope.motif_alias_namespace_id,
                domain_id=binding.private_domain_id,semantic_scope_id=native.semantic_scope_id):
            for member in motifs.list_ordered_current_motif_members(motif.motif_object_id):
                if member.member_semantic_scope_id==native.semantic_scope_id:
                    by_source.setdefault(member.member_object_id,set()).add(motif.read_model.runtime_motif_id)
        return {source:tuple(sorted(ids)) for source,ids in by_source.items()}

    runtime=NativeCompressionEventRuntime(operations,memory=memory,srg=srg,world=world,owner=owner,
        workspace_id=context.workspace_id,agent_id=context.agent_id,
        parent_native_operation_key=f'{parent_native_operation_key}:STEP:{context.step}',coherence_field_fn=coherence,
        motif_memberships_fn=current_memberships)
    try:
        result=runtime.run(step=int(context.step),tri_mod=dict(context.tri_mod))
        if runtime.failures:
            # Preserve failures separately from unchanged legacy compression logs.
            with (directory/'operation_failures.jsonl').open('a',encoding='utf-8') as handle:
                for failure in runtime.failures:
                    handle.write(json.dumps(failure,ensure_ascii=False)+'\n')
        return result
    finally:
        operations.close_checked()
