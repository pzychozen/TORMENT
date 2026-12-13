"""Native delivery for the existing explicit collective re-ingestion operation.

Frozen attempts make a retry reuse the original accepted policy decision and
the normal native ingestion receipt. Cognition-uncertainty refusals remain intact.
This is not automatic re-ingestion, a new policy, or another memory authority.
"""
from contextlib import contextmanager
from collections.abc import Mapping
from pathlib import Path
from dataclasses import asdict
import hashlib,json
from uuid import UUID

from torment_service.atomic_publication import publish_if_absent, _replacement_lock
from torment_service.collective_policy import ReingestTracker
from torment_service.fabric import _agent_dir
from torment_service.public_mutation_identity import derive_native_operation_key,normalize_public_mutation_key
from .canonical_intent import canonical_intent_text
from .compat_embedding_reader import NativeCompatEmbeddingReader
from .connection import open_existing_native_core_connection
from .errors import SubstrateInvariantViolation,SubstrateIdempotencyConflict
from .native_collective_echo_successor import NativeCollectiveEchoSuccessor,EchoSuccessorRequest
from .native_compression_successor import _current_memory
from .native_srg_runtime import NativeSRGTransientRuntime,SRGSuccessorMaterialization
from .native_world_runtime import NativeWorldRuntime,WorldDiagnosticSuccessorMaterialization

SCHEMA='torment.native-collective-delivery/1'

def deliveries(runtime,workspace,agent,*,pending=False):
    """Enumerate the selected owner; no filesystem shadow after explicit cutover."""
    from .echo_sql import discover
    backend=discover(runtime.native_owner.authority_facts.data_root,workspace)
    if backend is not None:
        for key,native,event,override in backend.descriptors(agent,pending=pending):
            item=NativeCollectiveDelivery(runtime,workspace,agent,event,override)
            if item.key!=key or item.native_key!=native:
                raise SubstrateInvariantViolation('echo indexed identity differs')
            yield item
        return
    root=Path(_agent_dir(str(runtime.native_owner.authority_facts.data_root),workspace,agent))/'native_collective_echo'
    if root.is_symlink():raise SubstrateInvariantViolation('collective attempt directory is a symlink')
    for path in sorted(root.glob('*/accepted.json')):
        if path.is_symlink():raise SubstrateInvariantViolation('echo acceptance is a symlink')
        raw=json.loads(path.read_bytes())
        item=NativeCollectiveDelivery(runtime,workspace,agent,raw['event_id'],raw['override'])
        if item._path('accepted')!=path:raise SubstrateInvariantViolation('echo acceptance path differs')
        if not pending or item.pending():yield item

class IndexedDeliveryPlans(Mapping):
    """Per-call identity catalogue, with current qualification on materialization."""
    def __init__(self,runtime,workspace,agent,domain,backend):
        self.runtime,self.workspace,self.agent,self.domain,self.backend=runtime,workspace,agent,domain,backend
        self.rows={native:(key,event,override) for key,native,event,override in backend.descriptors(agent)}
        self.loaded={}
    def __iter__(self):return iter(self.rows)
    def __len__(self):return len(self.rows)
    def __getitem__(self,native):
        key,event,override=self.rows[native]
        if native not in self.loaded:
            item=NativeCollectiveDelivery(self.runtime,self.workspace,self.agent,event,override)
            if item.key!=key or item.native_key!=native or item._plan()['domain_id']!=self.domain:
                raise SubstrateInvariantViolation('indexed echo scope/operation differs')
            self.loaded[native]=item
        return self.loaded[native]
    def pending_items(self):
        for key,native,event,override in self.backend.descriptors(self.agent,pending=True):
            if self.rows.get(native)!=(key,event,override):raise SubstrateInvariantViolation('echo catalogue changed during owner operation')
            yield native,self[native]
    def matching(self,event,override):
        return [native for native,(_key,e,o) in self.rows.items() if (e,o)==(event,override)]

def reingest_native_convergence(runtime,workspace_id,target_agent_id,event_id,*,echo_strength_override=None,_test_boundary=None):
    if not runtime.cognition_fabric._hivemind_enable:
        return {'eligible':False,'reason':'Hivemind is disabled (TORMENT_HIVEMIND_ENABLE=0)'}
    delivery=NativeCollectiveDelivery(runtime,workspace_id,target_agent_id,event_id,echo_strength_override,boundary=_test_boundary)
    # Serialize the existing policy/read/ingest/track sequence for this workspace.
    # Use the existing cross-process file-lock implementation; no policy change.
    collective=delivery.directory.parents[3]/'collective'
    collective.mkdir(parents=True,exist_ok=True)
    with _replacement_lock(collective/'native_echo_delivery'):
        from .admitted_runtime import owner_operation
        with owner_operation(runtime.native_owner,workspace_id,target_agent_id,kind='receipt'):
            delivery.validate_tracker()
            pending=delivery.pending()
            if not pending:delivery.require_no_other_pending()
        if pending:return delivery.resume()
        return runtime.cognition_fabric.reingest_convergence(workspace_id,target_agent_id,event_id,
            echo_strength_override=echo_strength_override,_echo_delivery=delivery)

class NativeCollectiveDelivery:
    def __init__(self,runtime,workspace,agent,event_id,override,*,boundary=None):
        self.runtime,self.workspace,self.agent=runtime,workspace,agent
        self.event_id,self.override,self.boundary=event_id,override,boundary
        owner=runtime.native_owner
        native=owner._recover_active_runtime(workspace_id=workspace)
        self.scope=native.lookup_private(agent).fabric_routing_scope
        if self.scope.runtime_scope.scope_kind!='PRIVATE_AGENT':raise ValueError('private echo owner required')
        self.dimension=native.representation_lane.dimension
        self.root=Path(owner.authority_facts.data_root).resolve(strict=True)
        self.binding=dict(core_id=str(owner.authority_facts.core_id),workspace_id=workspace,agent_id=agent,
            namespace_id=str(self.scope.runtime_scope.legacy_source_namespace_id),dimension=self.dimension)
        if not isinstance(event_id,str) or not event_id:raise ValueError('event ID required')
        key=hashlib.sha256(canonical_intent_text([self.binding,event_id]).encode()).hexdigest()
        self.key='collective-echo:'+key
        self.directory=Path(_agent_dir(str(self.root),workspace,agent))/'native_collective_echo'/key
        self._contained()
        from .echo_sql import discover
        self.backend=discover(self.root,workspace)

    @property
    def native_key(self):
        return derive_native_operation_key(operation='ingest',workspace_id=self.workspace,agent_id=self.agent,key=normalize_public_mutation_key(self.key))

    def _contained(self):
        if self.root not in self.directory.resolve().parents or any(p.is_symlink() for p in [self.directory,*self.directory.parents] if p!=self.root.parent):
            raise SubstrateInvariantViolation('collective attempt path is outside its native owner')

    def _path(self,name):
        self._contained()
        path=self.directory/(name+'.json')
        if path.is_symlink():raise SubstrateInvariantViolation('collective attempt entry is a symlink')
        return path

    def _read(self,name):
        if self.backend is not None:return self.backend.read(self.binding,self.key,name,receipt_namespace=self.scope.idempotency_namespace_id.bytes)
        path=self._path(name)
        if not path.exists():return None
        return json.loads(path.read_bytes())

    def _read_many(self,*names):
        if self.backend is not None:return self.backend.read_many(self.binding,self.key,names,receipt_namespace=self.scope.idempotency_namespace_id.bytes)
        return {name:self._read(name) for name in names}

    def _save(self,name,value):
        if self.backend is not None:
            self.backend.save(self.binding,self.key,self.native_key,name,value,receipt_namespace=self.scope.idempotency_namespace_id.bytes)
            return
        self.directory.mkdir(parents=True,exist_ok=True)
        content=(canonical_intent_text(value)+'\n').encode('utf-8')
        path=self._path(name);publish_if_absent(path,content)
        if path.read_bytes()!=content:raise SubstrateIdempotencyConflict('collective attempt facts changed: '+name)

    def _validate_plan(self,plan):
        if plan is None:return None
        if (plan.get('schema')!=SCHEMA or plan.get('binding')!=self.binding or plan.get('event_id')!=self.event_id
                or plan.get('override')!=self.override):
            raise SubstrateIdempotencyConflict('collective attempt belongs to another owner or request')
        return plan

    def _plan(self):
        return self._validate_plan(self._read('accepted'))

    def pending(self):
        if self.backend is not None:
            completed,accepted=self.backend.read_pending(self.binding,self.key,receipt_namespace=self.scope.idempotency_namespace_id.bytes)
        else:
            completed=self._read('complete')
            accepted=None if completed is not None else self._read('accepted')
        if completed is not None:
            if completed.get('binding')!=self.binding or completed.get('event_id')!=self.event_id:
                raise SubstrateInvariantViolation('completed echo belongs to another owner')
            # A later attempt still gets the original policy's duplicate result,
            # even if it supplies another override. Only pending retries are exact.
            return False
        plan=self._validate_plan(accepted)
        return plan is not None

    def require_no_other_pending(self):
        # A partial accepted operation has not yet updated the original tracker.
        # Require its explicit completion before another event is admitted for
        # this agent; never reserve another rate slot or rerun its policy decision.
        if self.backend is not None:
            if any(key!=self.key for key,*_ in self.backend.descriptors(self.agent,pending=True)):
                from .native_public_mutation_receipts import PublicMutationRecoveryRequired
                raise PublicMutationRecoveryRequired('complete the pending native echo before another admission')
            return
        if self.directory.parent.exists():
            for directory in self.directory.parent.iterdir():
                if directory==self.directory or not directory.is_dir():continue
                if (directory/'accepted.json').exists() and not (directory/'complete.json').exists():
                    from .native_public_mutation_receipts import PublicMutationRecoveryRequired
                    raise PublicMutationRecoveryRequired('complete the pending native echo before another admission')

    def validate_tracker(self):
        if self.backend is not None:
            self.backend.validate_tracker(self.agent,self.event_id)
            return
        path=self.directory.parents[3]/'collective/reingest_log.jsonl'
        if not path.exists():return
        if path.is_symlink():raise SubstrateInvariantViolation('echo tracker is a symlink')
        data=path.read_bytes()
        if data and not data.endswith(b'\n'):
            raise SubstrateInvariantViolation('echo tracker publication is incomplete; recovery required')
        matches=0
        for line in data.splitlines():
            if not line.strip():continue
            try:
                row=json.loads(line)
                if not isinstance(row,dict) or not isinstance(row.get('agent_id'),str) or not row['agent_id'] or not isinstance(row.get('event_id'),str) or not row['event_id']:
                    raise ValueError('invalid tracker identities')
                int(row['ts'])
            except (ValueError,TypeError,KeyError) as error:
                raise SubstrateInvariantViolation('echo tracker publication is malformed; recovery required') from error
            matches+=int(row['agent_id']==self.agent and row['event_id']==self.event_id)
        if matches>1:raise SubstrateInvariantViolation('echo tracker has conflicting duplicate records')

    def _boundary(self,name):
        if self.boundary is not None:self.boundary(name)

    def ensure_target(self,workspace,agent):
        if (workspace,agent)!=(self.workspace,self.agent):raise ValueError('echo target differs')
        return self.runtime.create_agent(workspace,agent)

    def freeze(self,*,event,source_agents,strength,text,domain_id,provenance,reason):
        # This hook runs only after the existing policy accepted the event.
        plan=dict(schema=SCHEMA,binding=self.binding,event_id=self.event_id,override=self.override,
            event=event,source_agents=list(source_agents),strength=strength,text=text,domain_id=domain_id,
            provenance=provenance,reason=reason)
        self._save('accepted',plan)
        self._boundary('accepted')

    def ingest(self,**kwargs):
        values=self._read_many('accepted','ingested')
        plan=self._validate_plan(values['accepted'])
        expected=dict(workspace_id=self.workspace,agent_id=self.agent,text=plan['text'],step=0,
            domain_id=plan['domain_id'],supplied_summary=plan['text'],scope='private',
            provenance=plan['provenance'],skip_packet_emission=True)
        if kwargs!=expected:raise SubstrateInvariantViolation('echo ingestion differs from its accepted operation')
        existing=values['ingested']
        if existing is not None:return existing
        result=self.runtime.ingest(**kwargs,public_mutation_key=self.key,_completion_binding=self.bind_completed_source)
        self._boundary('ingest_returned')
        self._save('ingested',result)
        self._boundary('ingested')
        return result

    def bind_completed_source(self,result):
        # Runs before the native COMPLETE receipt. It is not called on a replay.
        eid=result.get('eid')
        if eid is None:return {**result,'_native_source_binding':None}
        with self._open_successor() as (service,_srg,_world):
            source=_current_memory(service.connection,self.scope.runtime_scope.legacy_source_namespace_id,eid)
            # Do not bless an unrelated writer's current revision. Every source
            # effect from this ingestion's first revision through its final one
            # must belong to this exact public operation and private namespace.
            native_key=derive_native_operation_key(operation='ingest',workspace_id=self.workspace,agent_id=self.agent,key=normalize_public_mutation_key(self.key))
            effects=service.connection.execute('''SELECT r.revision_ordinal,o.operation_id,o.idempotency_namespace_id,o.idempotency_key
                FROM object_revisions r JOIN object_revision_effects e ON e.object_revision_id=r.object_revision_id
                JOIN semantic_transitions t ON t.transition_id=e.transition_id
                JOIN operations o ON o.operation_id=t.operation_id
                WHERE r.object_id=? AND r.revision_ordinal<=? ORDER BY r.revision_ordinal''',
                (source['object_id'].bytes,source['revision_ordinal'])).fetchall()
            def belongs(row):
                key=row[3]
                return row[2]==self.scope.idempotency_namespace_id.bytes and (key==native_key or key.startswith(native_key+':') or key.endswith(':'+native_key) or ':'+native_key+':' in key)
            own=[row[0] for row in effects if belongs(row)]
            first=min(own) if own else None
            tail=[row for row in effects if first is not None and row[0]>=first]
            if not tail or [row[0] for row in tail]!=list(range(first,source['revision_ordinal']+1)) or not all(belongs(row) for row in tail):
                raise SubstrateInvariantViolation('echo source includes an unrelated revision before completion; recovery required')
            vector=service.embeddings.read_current(source['object_id'],expected_dimension=self.dimension)
            if vector is None:raise SubstrateInvariantViolation('completed echo ingestion lacks its exact vector')
            return {**result,'_native_source_binding':dict(eid=eid,object_id=str(source['object_id']),
                revision_id=str(source['revision_id']),representation_id=str(vector.representation_id))}

    @contextmanager
    def _open_successor(self):
        owner=self.runtime.native_owner
        with owner._write_operation(workspace_id=self.workspace) as context:
            context._authorize_use()
            native=owner._recover_active_runtime(workspace_id=self.workspace)
            scope=native.lookup_private(self.agent).fabric_routing_scope
            if scope!=self.scope or str(native.native_core_id)!=self.binding['core_id']:
                raise SubstrateInvariantViolation('echo native ownership changed')
            capability=owner._new_routing_capability(native)
            def revalidate():
                current=owner._recover_active_runtime(workspace_id=self.workspace)
                if current.lookup_private(self.agent).fabric_routing_scope!=scope or current.native_core_id!=native.native_core_id:
                    raise SubstrateInvariantViolation('echo native ownership changed before publication')
            with open_existing_native_core_connection(owner.authority_facts.core_database_path) as opened:
                service=NativeCollectiveEchoSuccessor(opened.connection,scope=scope.runtime_scope,
                    idempotency_namespace_id=scope.idempotency_namespace_id,dimension=self.dimension,revalidate=revalidate)
                srg=NativeSRGTransientRuntime(opened.connection,legacy_source_namespace_id=scope.runtime_scope.legacy_source_namespace_id,
                    process_state=capability.srg_process_state)
                world=NativeWorldRuntime(opened.connection,legacy_source_namespace_id=scope.runtime_scope.legacy_source_namespace_id,
                    expected_dimension=self.dimension,process_state=capability.world_process_state)
                yield service,srg,world

    def patch(self,eid):
        with self._open_successor() as (service,srg,world):
            values=self._read_many('accepted','ingested','successor')
            plan=self._validate_plan(values['accepted']);ingested=values['ingested']
            if ingested is None or ingested.get('eid')!=eid:raise SubstrateInvariantViolation('echo source differs from returned native ingestion')
            frozen=values['successor']
            if frozen is None:
                world.ensure_initialized()
                source=_current_memory(service.connection,self.scope.runtime_scope.legacy_source_namespace_id,eid)
                vector=service.embeddings.read_current(source['object_id'],expected_dimension=self.dimension)
                if vector is None:raise SubstrateInvariantViolation('echo source has no qualified vector')
                completed=ingested.get('_native_source_binding')
                observed=dict(eid=eid,object_id=str(source['object_id']),revision_id=str(source['revision_id']),representation_id=str(vector.representation_id))
                if completed!=observed:
                    raise SubstrateInvariantViolation('echo source changed after native ingestion completed; recovery required')
                request=EchoSuccessorRequest(eid,source['revision_id'],vector.representation_id,self.key+':complete',
                    self.event_id,tuple(plan['source_agents']),plan['strength'],
                    srg.prepare_successor_materialization(eid=eid,expected_revision_id=source['revision_id']),
                    world.prepare_successor_materialization(eid=eid,expected_revision_id=source['revision_id']))
                frozen=request.intent();self._save('successor',frozen)
            else:
                request=EchoSuccessorRequest(frozen['eid'],UUID(frozen['expected_revision_id']),UUID(frozen['expected_representation_id']),
                    self.key+':complete',frozen['source_event_id'],tuple(frozen['source_agents']),frozen['strength'],
                    SRGSuccessorMaterialization.from_intent(frozen['srg_materialization']) if 'srg_materialization' in frozen else None,
                    WorldDiagnosticSuccessorMaterialization.from_intent(frozen['world_materialization']) if 'world_materialization' in frozen else None)
                # On an in-process retry, sync the committed successor before
                # asking the existing world to validate its current revision.
                with world._process_state.locked_scope(core_id=world._core_id,namespace=world._namespace) as cached:
                    initialized=cached is not None
                if not initialized:world.ensure_initialized()
            result=service.complete(request,boundary=self._boundary)
            current=_current_memory(service.connection,self.scope.runtime_scope.legacy_source_namespace_id,eid)
            if str(current['revision_id'])==result['revision_id']:
                world.synchronize_reinforcement_successor(eid=eid,memory_object_id=UUID(result['memory_object_id']),
                    predecessor_revision_id=request.expected_revision_id,predecessor_revision_ordinal=result['predecessor_revision_ordinal'],
                    successor_revision_id=UUID(result['revision_id']),successor_revision_ordinal=result['revision_ordinal'])
                for owner,materialization in ((srg,request.srg_materialization),(world,request.world_materialization)):
                    if materialization is not None:owner.acknowledge_materialized_successor(materialization,eid=eid,successor_revision_id=UUID(result['revision_id']))
            self._save('patched',result)
            self._boundary('patched')

    def finish(self,response):
        from .admitted_runtime import owner_operation
        with owner_operation(self.runtime.native_owner,self.workspace,self.agent,kind='receipt'):
            return self._finish(response)

    def _finish(self,response):
        plan=self._plan()
        self.validate_tracker()
        tracker=ReingestTracker(str(self.root),self.workspace)
        if not tracker.is_duplicate(self.agent,self.event_id):
            raise SubstrateInvariantViolation('echo completion must follow the existing tracker record')
        self._boundary('tracked')
        self._save('complete',dict(binding=self.binding,event_id=self.event_id,result=response))

    def resume(self):
        plan=self._plan()
        result=self.ingest(workspace_id=self.workspace,agent_id=self.agent,text=plan['text'],step=0,
            domain_id=plan['domain_id'],supplied_summary=plan['text'],scope='private',
            provenance=plan['provenance'],skip_packet_emission=True)
        eid=result.get('eid')
        if eid is not None:self.patch(int(eid))
        tracker=ReingestTracker(str(self.root),self.workspace)
        if not tracker.is_duplicate(self.agent,self.event_id):tracker.record(self.agent,self.event_id)
        response=dict(eligible=True,echo_eid=eid,echo_strength=plan['strength'],event_id=self.event_id,
            target_agent_id=self.agent,source_agents=plan['source_agents'],reason=plan['reason'])
        self.finish(response)
        return response
