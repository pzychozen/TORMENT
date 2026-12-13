"""R05 real compression/public-query fixture; disabled Character, existing 3D test encoder.
Native source-change setup uses existing object transaction/closed-child qualification
primitives. It is not a new public governance-update API.
"""
from pathlib import Path
import os,json,time,hashlib
from contextlib import contextmanager
from dataclasses import asdict
import numpy as np
from _proposal_identity_fixture import FixtureFabric,public
TEXT='The cobalt notebook was left beside the northern window.'
FLAGS=('protected','non_shareable','collective_export_blocked','collective_reingest_blocked','decay_accelerated')
def setup(out,route):
    out.mkdir(parents=True,exist_ok=True);home=out/'root'
    os.environ.update(TORMENT_DATA_DIR=str(home),TORMENT_EMBED_PROVIDER='hash',TORMENT_CHARACTER_ENABLE='0',TORMENT_COMPRESS_ENABLE='1')
    from dataclasses import asdict
    from types import SimpleNamespace
    import numpy as np
    from _proposal_identity_fixture import FixtureFabric,public
    from torment_service.compression import CompressionScorer,CompressionRouter,CompressionExecutor,_get_or_create_deep_store
    from torment_service.collective_models import MemoryGovernanceFlags
    from torment_service.provenance_v1 import ProvenanceV1
    from torment_service.governance import update_governance
    TEXT='The cobalt notebook was left beside the northern window.'
    public.TormentFabric=FixtureFabric
    payload=dict(state_symbol='✧',state_symbol_confidence=.8,phase_duration_steps=11,symbol_trace=['◯','✧'])
    gov=MemoryGovernanceFlags()
    config=None
    if route=='native':
        from torment_service.substrate.genesis_onboarding import NativeGenesisOnboardingRequest,prepare_intent_plan
        from torment_service.substrate.native_retention_contract import NATIVE_RETENTION_CONTRACT
        from torment_service.substrate.genesis_recovery import recover_active_native_genesis
        from torment_service.domain_policy_setup import prepare_policy_setup,execute_policy_setup
        from test_native_genesis_onboarding import request_payload,run_driver
        value=request_payload(home,False);value['workspace']['ordered_domains']=['personal'];value['agent']['private_motif_domain_id']='personal'
        value['profile_choice'].update(compression_enabled=True,deep_memory_enabled=True,retention_contract=NATIVE_RETENTION_CONTRACT)
        intent=prepare_intent_plan(NativeGenesisOnboardingRequest.from_payload(value),intent_path=out/'intent.json');run_driver(intent,out/'intent.json')
        policy=dict(data_root=home,workspace_id='workspace',posture='solo_private_v1',request_path=out/'policy.json')
        prepare_policy_setup(**policy);execute_policy_setup(**policy)
        config=public.PublicRuntimeConfiguration(recover_active_native_genesis(data_root=home).completion.qualified_deployment_profile)
        rt=public.create_public_runtime(home,config)
        from torment_service.substrate.fabric_native_routing import NativeFabricRouteRequest
        from torment_service.substrate.native_compression_operation import NativeCompressionOperationOwner
        native=rt._active_runtime('workspace');now=int(time.time())
        q=NativeFabricRouteRequest(workspace_id='workspace',scope='private',agent_id='agent',domain_id='personal',native_operation_key='r05-original-source',embedder_lane=native.representation_lane,
            summary=TEXT,memory_type='episode',memory_class='core',strength=.25,confidence=.9,half_life_days=3.,logical_step=1,
            created_ts=now,last_active_ts=now,last_reinforced_ts=now,incoming_embedding=np.array([1.,0.,0.],dtype=np.float32),
            provenance=ProvenanceV1.from_dict(dict(source_type='user_input',write_path='direct_ingest',created_at_step=1)),governance=gov,flexible_payload=payload)
        with rt.native_owner._write_operation(workspace_id='workspace') as context:created=context.route(q)
        assert created.qualification.eligible and created.result,created
        scope=native.lookup_private('agent');directory=home/'workspaces/workspace/agents/agent/native_retention'
        with scope.open_readers() as readers:
            memory=next(x for x in readers.memory_enumeration.list_current() if x.summary==TEXT)
            current=dict(memory.payload);current['governance']=asdict(memory.governance);current['governance'].pop('structurally_explicit')
            candidate=CompressionScorer().score(dict(eid=memory.eid,born_step=1,payload=current),600)
            candidate.route=CompressionRouter().route(candidate,600);assert candidate.route=='long_path',candidate
            operations=NativeCompressionOperationOwner(readers._qualified_connection.connection,directory,trusted_root=home,
                source_namespace_id=scope.memory_runtime_scope.legacy_source_namespace_id,idempotency_namespace_id=scope.fabric_routing_scope.idempotency_namespace_id,dimension=3)
            try:
                completed=operations.execute_candidate(candidate,step=600,idempotency_key='r05-compression',export_ordinal=0)
                records=[x.to_dict() for x in operations.deep.query(np.array([1.,0.,0.]),top_k=8)]
            finally:operations.close_checked()
        eid=memory.eid
    else:
        f=FixtureFabric(str(home));f.get_workspace('workspace',domains=['personal']);f.create_agent('workspace','agent')
        graph=f.private_graphs[f._agent_key('workspace','agent')]
        eid=graph.add_memory(summary=TEXT,embedding=np.array([1.,0.,0.],dtype=np.float32),mtype='episode',strength=.25,confidence=.9,half_life_days=3.,canon=False,user_id='agent',step=1,memory_class='core',extra_payload=dict(payload,governance=gov.to_dict(),workspace_id='workspace',agent_id='agent',domain_id='personal',scope='private'))
        current=dict(graph.entities[eid].payload)
        candidate=CompressionScorer().score(dict(eid=eid,born_step=1,payload=current),600);candidate.route=CompressionRouter().route(candidate,600);assert candidate.route=='long_path'
        deep=_get_or_create_deep_store(f,'agent',workspace_id='workspace')
        event=CompressionExecutor(graph,deep).execute([candidate],step=600,trigger='r05-existing-route')
        assert event.exported_deep==1
        records=[x.to_dict() for x in deep.query(np.array([1.,0.,0.]),top_k=8)]
        f.close();rt=public.create_public_runtime(home)

    return home,rt,eid,dict(source=current,candidate=asdict(candidate),deep_records=records)

def reopen(home,route):
    public.TormentFabric=FixtureFabric
    os.environ.update(TORMENT_DATA_DIR=str(home),TORMENT_EMBED_PROVIDER='hash',TORMENT_CHARACTER_ENABLE='0',TORMENT_COMPRESS_ENABLE='1')
    config=None
    if route=='native':
        from torment_service.substrate.genesis_recovery import recover_active_native_genesis
        config=public.PublicRuntimeConfiguration(recover_active_native_genesis(data_root=home).completion.qualified_deployment_profile)
    return public.create_public_runtime(home,config) if config else public.create_public_runtime(home)

@contextmanager
def native_owner(home,rt):
    from torment_service.substrate.native_compression_operation import NativeCompressionOperationOwner
    scope=rt._active_runtime('workspace').lookup_private('agent')
    with scope.open_readers() as readers:
        owner=NativeCompressionOperationOwner(readers._qualified_connection.connection,home/'workspaces/workspace/agents/agent/native_retention',trusted_root=home,
            source_namespace_id=scope.memory_runtime_scope.legacy_source_namespace_id,idempotency_namespace_id=scope.fabric_routing_scope.idempotency_namespace_id,dimension=3)
        try:yield owner
        finally:owner.close_checked()

def change_source(home,rt,route,eid,flags,key):
    values=dict.fromkeys(FLAGS,False);values.update(flags)
    if route=='legacy':
        rt.query('workspace','agent',TEXT,top_k=8)
        graph=rt.private_graphs[rt._agent_key('workspace','agent')]
        graph.update_payload(eid,{'governance':values})
        return values
    from torment_service.substrate.objects import NativeObjectService,ObjectState
    from torment_service.substrate.native_compression_successor import _current_memory
    from torment_service.substrate.object_revision_governance import NativeMemoryGovernanceFacts,_insert_published_governance_for_qualification
    from torment_service.substrate.canonical_intent import canonical_intent_text
    with native_owner(home,rt) as owner:
        current=_current_memory(owner.connection,owner.source_namespace_id,eid)
        state=ObjectState(*(current[k] for k in ('identity_namespace_id','semantic_scope_id','object_kind','existence_state','lifecycle_state','lifecycle_authoritative','governance_state','authority_category')),current['payload'],'JSON',current['provenance_id'])
        service=NativeObjectService(owner.connection)
        def mutate(tx):
            result=service._successor(tx,current['object_id'],current['revision_id'],state)
            _insert_published_governance_for_qualification(tx,object_id=result.object_id.bytes,object_revision_id=result.revision_id.bytes,object_revision_ordinal=current['revision_ordinal']+1,facts=NativeMemoryGovernanceFacts(**values))
            return result
        result=service._execute(owner.idempotency_namespace_id,key,'QUALIFICATION_SOURCE_GOVERNANCE_SUCCESSOR',canonical_intent_text(dict(predecessor=str(current['revision_id']),facts=values)),mutate)
        assert result.object_id==current['object_id'] and result.revision_id!=current['revision_id']
    return values

def query_and_assemble(rt):
    from torment_service.retrieval_assembler import assemble_context
    result=rt.query('workspace','agent',TEXT,top_k=8,memory_plan={'top_k_by_lane':{'core':0,'relational':0,'deep':8}})
    assembly=assemble_context(core_hits=result['results'])
    return dict(query=result,assembly=asdict(assembly))

def deep_fingerprints(home):
    # Exclude query-time warmup state; deep JSON/vector/operation files are immutable here.
    return {str(p.relative_to(home)):hashlib.sha256(p.read_bytes()).hexdigest() for p in home.rglob('*') if p.is_file() and ('deep' in str(p.relative_to(home)).lower() or 'native_retention' in str(p.relative_to(home))) and 'warmup' not in p.name and 'warmth' not in p.name and p.suffix not in ('.lock',)}

def save(path,value):path.write_text(json.dumps(value,indent=2,ensure_ascii=False,default=lambda x:x.tolist() if hasattr(x,'tolist') else str(x))+'\n',encoding='utf-8')
