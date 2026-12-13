"""Staged call-site adapter for existing event detection, scoring and routing."""
from dataclasses import asdict
import logging
import importlib.util
from pathlib import Path
from types import SimpleNamespace

from .native_compression_operation import NativeCompressionOperationOwner
from .native_compression_successor import _current_memory
from torment_service.compression import CompressionCandidate,CompressionEvent
from torment_service.coherence_field import compute_coherence_field
from torment_service.substrate.motif_runtime_reader import NativeMotifRuntimeReader


from torment_service import compression as _entry


class _FabricReadView:
    def __init__(self,owner,agent_key,entities,deep):
        self._owner=owner
        self.private_graphs={agent_key:SimpleNamespace(entities=entities)}
        self._deep_stores={agent_key:deep}
        if not hasattr(owner,'_event_detectors'):owner._event_detectors={}
        if not hasattr(owner,'_compression_executors'):owner._compression_executors={}
        self._event_detectors=owner._event_detectors
        self._compression_executors=owner._compression_executors

    def __getattr__(self,name):
        return getattr(self._owner,name)


class NativeCompressionEventRuntime:
    def __init__(self,operation_owner,*,memory,srg,world,owner,workspace_id,agent_id,
                 parent_native_operation_key,coherence_field_fn,motif_memberships_fn=None):
        self.operations=operation_owner
        self.memory,self.srg,self.world=memory,srg,world
        self.owner,self.workspace_id,self.agent_id=owner,workspace_id,agent_id
        self.parent_key=parent_native_operation_key
        self.coherence_field_fn=coherence_field_fn
        self.motif_memberships_fn=motif_memberships_fn
        self.unresolved_motif_memberships={}
        self.failures=[]
        self._next_export_ordinal=0

    def _synchronize_successor(self,source):
        self.world.synchronize_reinforcement_successor(
            eid=source.eid,memory_object_id=source.memory_object_id,
            predecessor_revision_id=source.predecessor_revision_id,
            predecessor_revision_ordinal=source.predecessor_revision_ordinal,
            successor_revision_id=source.revision_id,
            successor_revision_ordinal=source.revision_ordinal)

    def _entities(self, *, bind_motifs=False):
        # Only the event path has a live coherence field. Keep the separate
        # historical hard-cap path unchanged. This is a read projection, not
        # a new source-payload field or a membership-selection policy.
        memberships = self.motif_memberships_fn() if bind_motifs and self.motif_memberships_fn else {}
        result={}
        for memory in self.memory.list_current():
            payload=dict(memory.payload)
            if memberships and not payload.get('motif_id'):
                # Resolve the source through its exact native namespace; bare
                # compatibility EIDs from another owner cannot join this map.
                source=_current_memory(self.operations.connection,self.operations.source_namespace_id,memory.eid)
                motif_ids=memberships.get(source['object_id'],())
                if len(motif_ids)==1:
                    payload['motif_id']=motif_ids[0]
                elif len(motif_ids)>1:
                    # Specialized overlapping memberships have no established
                    # scalar compression law. Retain their prior unbound score.
                    self.unresolved_motif_memberships[memory.eid]=tuple(motif_ids)
                    logging.getLogger(__name__).warning(
                        'compression motif geometry remains unresolved for EID %s: %s',memory.eid,motif_ids)
            # An explicitly supplied historical motif_id retains its existing
            # scorer semantics; this adapter fills only the ordinary omission.
            # The native projection deliberately separates structural governance
            # from payload. Reconstitute the existing scorer's input field from
            # its actual native facts, never from permissive missing-field defaults.
            payload['governance']={name:getattr(memory.governance,name) for name in (
                'protected','non_shareable','collective_export_blocked','collective_reingest_blocked','decay_accelerated')}
            if self.srg is not None:
                state=self.srg.effective_srg_state(memory)
                collision=self.srg.effective_collision_report(memory)
                if state is not None:payload['srg']=dict(state)
                if collision is not None:payload['srg_collision']=dict(collision)
            # Native writers preserve their logical birth in created_at; it is
            # not a wall-clock timestamp or a fabricated SeedWorld born_step.
            born=payload.get('created_at',payload.get('born_step'))
            if type(born) is not int or born<0:
                raise ValueError('native compression source has no exact logical birth')
            result[memory.eid]=SimpleNamespace(payload=payload,born_step=born)
        return result

    def _factory(self,graph,deep):
        runtime=self
        class Executor:
            history=[]
            def execute(self,candidates,step,trigger):
                self.history=[]
                event=CompressionEvent(step=step,trigger=trigger,candidates_evaluated=len(candidates))
                for ordinal,candidate in enumerate(candidates):
                    candidate=CompressionCandidate(**asdict(candidate))
                    export_ordinal=runtime._next_export_ordinal
                    runtime._next_export_ordinal+=1
                    key=f'{runtime.parent_key}:COMPRESSION:{trigger}:{ordinal}:{candidate.eid}'
                    try:
                        source=_current_memory(runtime.operations.connection,runtime.operations.source_namespace_id,candidate.eid)
                        current=runtime.operations.embeddings.read_current(source['object_id'],expected_dimension=runtime.operations.dimension)
                        srg=runtime.srg.prepare_successor_materialization(eid=candidate.eid,expected_revision_id=current.source_revision_id) if runtime.srg else None
                        world=runtime.world.prepare_successor_materialization(eid=candidate.eid,expected_revision_id=current.source_revision_id) if runtime.world else None
                        result=runtime.operations.execute_candidate(candidate,step=step,idempotency_key=key,
                            export_ordinal=export_ordinal,srg_materialization=srg,world_materialization=world,
                            on_source_committed=runtime._synchronize_successor if runtime.world else None)
                        if srg is not None:runtime.srg.acknowledge_materialized_successor(srg,eid=candidate.eid,successor_revision_id=result.source.revision_id)
                        if world is not None:runtime.world.acknowledge_materialized_successor(world,eid=candidate.eid,successor_revision_id=result.source.revision_id)
                        if candidate.route=='long_path':event.exported_deep+=1
                        else:event.compressed+=1
                    except Exception as exc:
                        runtime.failures.append(dict(key=key,eid=candidate.eid,error=type(exc).__name__,message=str(exc)))
                        event.retained+=1
                self.history.append(event)
                return event
            def get_history(self):return [item.to_dict() for item in self.history]
        return Executor()

    def run(self,*,step,tri_mod):
        from torment_service.fabric import TormentFabric
        key=TormentFabric._agent_key(self.workspace_id,self.agent_id)
        view=_FabricReadView(self.owner,key,self._entities(bind_motifs=True),self.operations.deep)
        event=_entry.try_compress(view,self.agent_id,tri_mod,step,workspace_id=self.workspace_id,
            executor_factory=self._factory,coherence_field_fn=self.coherence_field_fn)
        # Native mutations are now visible to the hard-cap pass, as in legacy.
        view.private_graphs[key].entities=self._entities()
        hard=_entry.check_hard_cap(view,self.agent_id,step,workspace_id=self.workspace_id,executor_factory=self._factory)
        return event,hard
