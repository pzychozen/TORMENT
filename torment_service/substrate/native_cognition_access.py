"""Read-only native adapters for the existing cognition observation functions."""
from .errors import SubstrateConfigurationError
from .native_character_drift_runtime import NativeCharacterDriftRuntime,NativeCharacterDriftRuntimeConfiguration
from .native_memory_runtime_access import NativePostWriteMemoryAccess
from .motif_runtime_reader import NativeMotifRuntimeReader


def measure_character_drift(runtime,workspace_id,agent_id):
    from ..motif_options import for_owner, seed_was_motifless
    owner=runtime.native_owner;fabric=runtime.cognition_fabric
    workspace=runtime.get_workspace(workspace_id)
    identity=runtime.create_agent(workspace_id,agent_id)
    with owner._query_operation(embedder=fabric.kernel.embedder,workspace_id=workspace_id) as context:
        context._authorize_use()
        scope=owner._recover_active_runtime(workspace_id=workspace_id).lookup_private(agent_id)
        witness=scope.character_seed_witness
        # Migrated roots carry the frozen migration witness; fresh Genesis
        # validates its character definition through active-root recovery.
        # Both use the same admitted identity seed as native post-write drift.
        seed_id=str(identity.seed.get('seed_id','') or '').strip()
        if witness is not None:
            if witness.agent_id!=agent_id or witness.workspace_id!=workspace_id or witness.seed_id!=seed_id:
                raise SubstrateConfigurationError('native Character observation seed binding differs')
            scope.require_external_character_seed(fabric.character_store)
        domain_id=runtime._private_motif_domain(workspace_id,agent_id)
        if domain_id is None:
            domain_id=workspace.domains[0]
        routing=scope.fabric_routing_scope
        with scope.open_readers() as readers:
            connection=readers._qualified_connection.connection
            memory=NativePostWriteMemoryAccess(connection,
                legacy_source_namespace_id=scope.memory_runtime_scope.legacy_source_namespace_id,
                expected_dimension=scope.representation_lane.dimension)
            observer=NativeCharacterDriftRuntime(
                configuration=NativeCharacterDriftRuntimeConfiguration(
                    workspace_id=workspace_id,agent_id=agent_id,seed_id=seed_id,
                    domain_id=domain_id,motif_alias_namespace_id=routing.motif_alias_namespace_id,
                    semantic_scope_id=scope.memory_runtime_scope.semantic_scope_id,
                    expected_dimension=scope.representation_lane.dimension,
                    character_enabled=bool(fabric._character_enable),drift_every=int(fabric._character_drift_every),
                    embedding_cache_enabled=True,
                    motif_memory_enabled=for_owner(fabric,workspace_id,agent_id).memory,
                    allow_motifless_seed=seed_was_motifless(owner)),
                store=fabric.character_store,memory_read=memory,memory_enumeration=memory,
                motif_reader=NativeMotifRuntimeReader(connection))
            # Preserve make_live_drift_check's original observation-time rule.
            return observer.measure_for_observation(current_step=getattr(workspace,'step_counter',0))
