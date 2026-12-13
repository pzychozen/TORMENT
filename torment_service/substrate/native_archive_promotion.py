"""Native storage adapter for the original explicit Archive canon promotion.

The original evaluator and promote_chunk construct the decision and payload.
This module supplies only scoped direct creation, exact retry evidence and
representation publication. It never runs ordinary experiential ingestion.
"""
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
import hashlib,json,time
from uuid import UUID
import numpy as np

from torment_service.atomic_publication import publish_if_absent,_replacement_lock
from torment_service.fabric import _agent_dir
from torment_service.memory_graph import _ensure_lifecycle_envelope
from torment_service.public_mutation_identity import normalize_public_mutation_key,derive_native_operation_key
from torment_service.world_runtime import legacy_world_genesis_payload
from .canonical_intent import canonical_intent_text
from .compat import NativeMemoryCompatibilityFacade,_allocate_eid
from .compat_embedding_reader import NativeCompatEmbeddingReader
from .connection import open_existing_native_core_connection
from .errors import SubstrateInvariantViolation,SubstrateIdempotencyConflict
from .ids import generate_native_id,native_id_to_bytes
from .memory_runtime_order import allocate_next_runtime_ordinal,publish_runtime_order
from .native_world_runtime import NativeWorldRuntime
from .object_revision_governance import NativeMemoryGovernanceFacts,_insert_published_governance_for_qualification
from .objects import NativeObjectService,ObjectState,execute_semantic
from .representations import (NativeRepresentationService,RepresentationRequest,
    RepresentationIntegrityExpectationRequest,RepresentationReadyRequest,
    INTEGRITY_ALGORITHM_SHA256,INTEGRITY_VALUE_ENCODING_RAW)

SCHEMA='torment.native-archive-promotion/1'


def seed_embedding(runtime,workspace,agent):
    """Original first-five seed average, using qualified native vector reads."""
    identity=runtime.create_agent(workspace,agent)
    seed=runtime.cognition_fabric.character_store.load_seed(workspace,str(identity.seed.get('seed_id','') or ''))
    if seed is None or not seed.seed_eids:return None
    owner=runtime.native_owner
    with owner._query_operation(embedder=runtime.kernel.embedder,workspace_id=workspace) as context:
        context._authorize_use()
        scope=owner._recover_active_runtime(workspace_id=workspace).lookup_private(agent)
        with scope.open_readers() as readers:
            vectors=[]
            reader=NativeCompatEmbeddingReader(readers._qualified_connection.connection)
            facade=NativeMemoryCompatibilityFacade(readers._qualified_connection.connection)
            for eid in seed.seed_eids[:5]:
                object_id=facade.resolve_memory_eid(legacy_source_namespace_id=scope.memory_runtime_scope.legacy_source_namespace_id,eid=int(eid))
                value=reader.read_current(object_id,expected_dimension=scope.representation_lane.dimension)
                if value is not None:vectors.append(value.float32_vector())
            return np.mean(vectors,axis=0) if vectors else None


class _Promotion:
    def __init__(self,runtime,request,store,key,boundary):
        self.runtime,self.request,self.store,self.boundary=runtime,request,store,boundary
        owner=runtime.native_owner;self.owner=owner
        native=owner._recover_active_runtime(workspace_id=request['workspace_id'])
        self.scope=native.lookup_private(request['agent_id']);self.lane=self.scope.representation_lane
        self.routing=self.scope.fabric_routing_scope;self.memory=self.scope.memory_runtime_scope
        self.binding=dict(core_id=str(owner.authority_facts.core_id),workspace_id=request['workspace_id'],
            agent_id=request['agent_id'],source_namespace_id=str(self.memory.legacy_source_namespace_id),
            identity_namespace_id=str(self.memory.identity_namespace_id),semantic_scope_id=str(self.memory.semantic_scope_id),
            representation_lane=asdict(self.lane))
        supplied=normalize_public_mutation_key(key)
        if supplied is None:raise ValueError('native promotion requires Idempotency-Key')
        self.key=derive_native_operation_key(operation='archive_promotion',workspace_id=request['workspace_id'],agent_id=request['agent_id'],key=supplied)
        root=Path(owner.authority_facts.data_root).resolve(strict=True);self.root=root
        agent_dir=Path(_agent_dir(str(root),request['workspace_id'],request['agent_id']))
        archive_dir=agent_dir/'memory_archive'
        if Path(store.archive_dir).resolve(strict=True)!=archive_dir.resolve(strict=True):
            raise SubstrateInvariantViolation('archive store belongs to another owner')
        if root not in archive_dir.resolve(strict=True).parents or any(p.is_symlink() for p in [archive_dir,*archive_dir.parents] if p!=root.parent):
            raise SubstrateInvariantViolation('archive source path escapes its owner')
        self.directory=agent_dir/'native_archive_promotion'/hashlib.sha256(self.key.encode()).hexdigest()
        if root not in self.directory.resolve().parents or any(p.is_symlink() for p in [self.directory,*self.directory.parents] if p!=root.parent):
            raise SubstrateInvariantViolation('promotion receipt path escapes its owner')
        self.error=None

    def path(self,name):
        path=self.directory/(name+'.json')
        if path.is_symlink():raise SubstrateInvariantViolation('promotion receipt is a symlink')
        return path

    def read(self,name):
        path=self.path(name)
        return json.loads(path.read_bytes()) if path.exists() else None

    def save(self,name,value):
        self.directory.mkdir(parents=True,exist_ok=True)
        raw=(canonical_intent_text(value)+'\n').encode('utf-8');path=self.path(name)
        publish_if_absent(path,raw)
        if path.read_bytes()!=raw:raise SubstrateIdempotencyConflict('promotion receipt differs')

    def stop(self,name):
        if self.boundary:self.boundary(name)

    @contextmanager
    def locked(self):
        self.directory.mkdir(parents=True,exist_ok=True)
        with self.runtime.locks.agent_lock(self.request['workspace_id'],self.request['agent_id']),_replacement_lock(self.directory/'delivery'):
            yield self

    def replay(self):
        plan=self.read('plan')
        if plan is None:return None
        if plan.get('schema')!=SCHEMA or plan.get('binding')!=self.binding or plan.get('request')!=self.request:
            raise SubstrateIdempotencyConflict('promotion owner or request differs')
        return self.deliver(plan)

    def accept(self,evaluation,chunk):
        document=self.store._documents.get(chunk.doc_id)
        if document is None:raise SubstrateInvariantViolation('archive document is unavailable')
        self.base=dict(schema=SCHEMA,binding=self.binding,request=self.request,evaluation=evaluation.to_dict(),
            source={'document':asdict(document),'chunk':asdict(chunk)})

    def finish(self,promoted_eid):
        if self.error is not None:raise self.error
        plan=self.read('plan')
        if plan is None:
            if self.base['evaluation']['promote'] or self.request['force']:
                raise SubstrateInvariantViolation('original promotion did not produce a native creation')
            plan=dict(self.base,creation=None);self.save('plan',plan)
        result=self.deliver(plan)
        if result['promoted_eid']!=promoted_eid:
            raise SubstrateInvariantViolation('original promotion result differs from native publication')
        return result

    def spawn_memory(self,*,summary,embedding,mtype,strength,confidence,half_life_days,links,canon,user_id,step,extra_payload):
        # This is the closed existing promotion call, not a public generic writer.
        try:
            if (mtype,links,canon,user_id)!=("identity",[],True,"promotion_system"):
                raise SubstrateInvariantViolation('unexpected promotion creation kind')
            vector=np.asarray(embedding,dtype=np.float32).reshape(-1)
            if vector.size!=self.lane.dimension or not np.isfinite(vector).all():raise ValueError('promotion vector differs from admitted lane')
            payload=dict(summary=summary,type=mtype,memory_class='core',strength=float(strength),confidence=float(confidence),
                canon=bool(canon),created_at=int(step),created_ts=int(time.time()),last_reinforced=int(step),
                half_life=float(half_life_days),user_id=user_id)
            payload.update(extra_payload);_ensure_lifecycle_envelope(payload)
            payload.update(legacy_world_genesis_payload(payload))
            plan=dict(self.base,creation={'payload':payload,'vector':vector.tolist()})
            self.save('plan',plan);self.stop('plan')
            return self.deliver(plan)['promoted_eid']
        except Exception as exc:
            self.error=exc;raise

    def flush_node(self,eid):
        # Source and representation were already durably published together
        # with their exact retry evidence by deliver; no legacy JSONL is created.
        result=self.read('complete')
        if result is None or result['promoted_eid']!=eid:raise SubstrateInvariantViolation('promotion completion differs')

    def deliver(self,plan):
        prior=self.read('complete')
        if prior is not None:
            expected=dict(ok=True,evaluation=plan['evaluation'],promoted_eid=None)
            if plan['creation'] is not None:
                with self.owner._query_operation(embedder=self.runtime.kernel.embedder,workspace_id=self.request['workspace_id']) as context:
                    context._authorize_use()
                    with self.scope.open_readers() as readers:
                        con=readers._qualified_connection.connection
                        source=self.publish_source(con,plan,context._authorize_use,read_only=True)
                        vector=NativeCompatEmbeddingReader(con)._read_exact(UUID(source['object_id']),UUID(source['revision_id']),1,
                            expected_dimension=self.lane.dimension,expected_representation_id=None,absent_is_none=False)
                        if vector.payload_bytes!=np.asarray(plan['creation']['vector'],dtype=np.float32).tobytes():
                            raise SubstrateInvariantViolation('completed promotion vector differs')
                        expected['promoted_eid']=source['eid']
                        expected['native_promotion_binding']=dict(source,representation_id=str(vector.representation_id),**self.binding)
            if prior!=expected:raise SubstrateInvariantViolation('completed promotion receipt differs from its source')
            return prior
        result=dict(ok=True,evaluation=plan['evaluation'],promoted_eid=None)
        if plan['creation'] is not None:
            owner=self.owner
            with owner._write_operation(workspace_id=self.request['workspace_id']) as context:
                context._authorize_use()
                with open_existing_native_core_connection(owner.authority_facts.core_database_path) as opened:
                    con=opened.connection
                    world=NativeWorldRuntime(con,legacy_source_namespace_id=self.memory.legacy_source_namespace_id,
                        expected_dimension=self.lane.dimension,process_state=owner._world_process_state)
                    world.ensure_initialized()
                    source=self.publish_source(con,plan,context._authorize_use)
                    self.stop('source')
                    world.register_fresh_created(eid=source['eid'],memory_object_id=UUID(source['object_id']),
                        memory_revision_id=UUID(source['revision_id']),memory_revision_ordinal=1,born_step=self.request['step'])
                    ready=self.publish_vector(con,source,plan)
                    result['promoted_eid']=source['eid']
                    result['native_promotion_binding']=dict(source,representation_id=str(ready.representation_id),**self.binding)
        self.save('complete',result);self.stop('complete');return result

    def publish_source(self,con,plan,revalidate,read_only=False):
        namespace=self.memory.legacy_source_namespace_id;scope=self.memory
        payload=plan['creation']['payload'];native=NativeObjectService(con)
        facade=NativeMemoryCompatibilityFacade(con)
        def resolve(op):
            rows=con.execute('''SELECT o.object_id,o.object_revision_id,a.alias_value FROM operation_outputs o
                JOIN legacy_object_aliases a ON a.object_id=o.object_id AND a.legacy_source_namespace_id=? AND a.alias_kind='EID'
                WHERE o.operation_id=? AND o.output_role='ARCHIVE_PROMOTED' AND o.output_kind='OBJECT' ''',
                (native_id_to_bytes(namespace),op)).fetchall()
            if not rows:return None
            if len(rows)!=1:raise SubstrateInvariantViolation('promotion source is ambiguous')
            row=rows[0];view=facade.get_memory_revision(legacy_source_namespace_id=namespace,eid=int(row[2]),revision_id=UUID(bytes=row[1]))
            if view.payload!=payload:raise SubstrateInvariantViolation('promotion payload differs from frozen source')
            return dict(object_id=str(UUID(bytes=row[0])),revision_id=str(UUID(bytes=row[1])),eid=int(row[2]),operation_id=str(UUID(bytes=op)))
        def mutate(tx):
            revalidate();pid,oid,rid,tid=[native_id_to_bytes(generate_native_id()) for _ in range(4)]
            tx.execute('''INSERT INTO provenance_records(provenance_id,origin_kind,source_channel,source_role,derivation_status,
                uncertainty_state,source_time_ns,capture_time_ns,memory_role,descriptive_notes) VALUES (?,?,?,?,?,?,?,?,?,?)''',
                (pid,'ARCHIVE_PROMOTION','archive','promotion_system','explicit_promotion','KNOWN',None,None,'canon_promotion',canonical_intent_text(plan['source'])))
            state=ObjectState(scope.identity_namespace_id,scope.semantic_scope_id,'LEGACY_CORE_NODE','EXISTS','PROTECTED',True,
                'EXPLICIT','NOT_APPLICABLE',payload,'JSON',UUID(bytes=pid));native._state(state)
            eid=_allocate_eid(tx,namespace)
            tx.execute('''INSERT INTO objects(object_id,identity_namespace_id,object_kind,creating_transition_id,
                current_revision_id,current_revision_ordinal,created_at_ns) VALUES (?,?,'LEGACY_CORE_NODE',?,?,1,0)''',
                (oid,native_id_to_bytes(scope.identity_namespace_id),tid,rid))
            status=payload['lifecycle_status'];stamp=status['set_by']
            tx.execute('''INSERT INTO object_revisions(object_revision_id,object_id,revision_ordinal,lineage_kind,
                predecessor_revision_id,predecessor_revision_ordinal,effective_semantic_scope_id,existence_state,lifecycle_state,
                lifecycle_authoritative,lifecycle_actor,lifecycle_via,lifecycle_set_at_ns,governance_state,authority_category,
                provenance_id,payload_format,payload_text,created_at_ns)
                VALUES (?,?,1,'NATIVE_CREATION',NULL,NULL,?,'EXISTS','PROTECTED',1,?,?,?,'EXPLICIT','NOT_APPLICABLE',?,'JSON',?,0)''',
                (rid,oid,native_id_to_bytes(scope.semantic_scope_id),stamp['actor'],stamp['via'],int(stamp['at'])*1_000_000_000,pid,canonical_intent_text(payload)))
            tx.execute("INSERT INTO legacy_object_aliases VALUES (?,'EID',?,?)",(native_id_to_bytes(namespace),str(eid),oid))
            publish_runtime_order(tx,legacy_source_namespace_id=namespace,object_id=UUID(bytes=oid),runtime_ordinal=allocate_next_runtime_ordinal(tx,namespace))
            _insert_published_governance_for_qualification(tx,object_id=oid,object_revision_id=rid,object_revision_ordinal=1,facts=NativeMemoryGovernanceFacts())
            tx.execute("INSERT INTO semantic_transitions VALUES (?,?,?,'NATIVE',0)",(tid,tx.operation_id,'NATIVE_ARCHIVE_PROMOTION'))
            tx.execute('INSERT INTO object_revision_effects VALUES (?,?,?,1)',(tid,oid,rid))
            tx.execute("INSERT INTO operation_outputs(operation_id,output_ordinal,output_role,output_kind,object_id,object_revision_id,object_revision_ordinal) VALUES (?,0,'ARCHIVE_PROMOTED','OBJECT',?,?,1)",(tx.operation_id,oid,rid))
            tx.transitions.append(tid);tx.published.append((oid,rid,1))
            return dict(object_id=str(UUID(bytes=oid)),revision_id=str(UUID(bytes=rid)),eid=eid,operation_id=str(UUID(bytes=tx.operation_id)))
        if read_only:
            row=con.execute('SELECT operation_id,canonical_intent_json FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',
                (native_id_to_bytes(self.routing.idempotency_namespace_id),self.key+':source')).fetchone()
            if row is None or row[1]!=canonical_intent_text(plan):raise SubstrateInvariantViolation('promotion source receipt is unavailable')
            result=resolve(row[0])
            if result is None:raise SubstrateInvariantViolation('promotion source output is unavailable')
            return result
        return execute_semantic(con,self.routing.idempotency_namespace_id,self.key+':source','NATIVE_ARCHIVE_PROMOTION',canonical_intent_text(plan),resolve,mutate)

    def publish_vector(self,con,source,plan):
        service=NativeRepresentationService(con);lane=self.lane;ns=self.routing.idempotency_namespace_id
        raw=np.asarray(plan['creation']['vector'],dtype=np.float32).tobytes()
        pending=service.create_representation_pending(idempotency_namespace_id=ns,idempotency_key=self.key+':pending',
            request=RepresentationRequest('OBJECT_REVISION',UUID(source['object_id']),UUID(source['revision_id']),None,None,
                lane.representation_class,lane.generation,lane.derivation_contract_version,lane.encoding_id,lane.dtype,lane.dimension,(),None,len(raw)))
        self.stop('pending')
        service.establish_representation_integrity_expectation(idempotency_namespace_id=ns,idempotency_key=self.key+':expectation',
            request=RepresentationIntegrityExpectationRequest(pending.representation_id,INTEGRITY_ALGORITHM_SHA256,hashlib.sha256(raw).digest(),INTEGRITY_VALUE_ENCODING_RAW))
        ready=service.publish_representation_ready(idempotency_namespace_id=ns,idempotency_key=self.key+':ready',
            request=RepresentationReadyRequest(pending.representation_id,lane.representation_class,lane.generation,lane.derivation_contract_version,lane.encoding_id,raw))
        self.stop('ready');return ready

