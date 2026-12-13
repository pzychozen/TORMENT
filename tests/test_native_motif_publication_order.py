"""Typed native split topology followed by real production public queries.

This structural regression uses existing three-coordinate admission fixtures,
not a semantic model, authored character or fabricated conversation history.
The separate 96-member reproduction exercises the unchanged automatic policy.
"""
from dataclasses import asdict, replace
from pathlib import Path
import json
import time
import pytest
import test_b5_a3_production_native_resource_owner as owner_fixture
from torment_service import public_runtime
from torment_service.fabric import TormentFabric
from torment_service.substrate.connection import open_existing_native_core_connection
from torment_service.substrate.derived_memory import DerivedMemoryCreateKind, NativeDerivedMemoryCreationRequest, NativeDerivedMemoryCreationService
from torment_service.substrate.object_revision_governance import NativeMemoryGovernanceFacts
from torment_service.substrate.provenance import NativeProvenanceRecord
from torment_service.substrate.motifs import MotifState, NativeMotifService, NativeMotifSplitPlan
from torment_service.substrate.motif_runtime_reader import NativeMotifRuntimeReader

class FixtureFabric(TormentFabric):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.kernel.embedder=owner_fixture._Embedder()

@pytest.fixture
def bound(tmp_path,monkeypatch):
    for key,value in {'TORMENT_EMBED_PROVIDER':'hash','TORMENT_CHARACTER_ENABLE':'0','TORMENT_COMPRESS_ENABLE':'0','TORMENT_SRG_ENABLE':'0','TORMENT_HIVEMIND_ENABLE':'0','TORMENT_CHECKPOINT_ENABLE':'0'}.items():
        monkeypatch.setenv(key,value)
    monkeypatch.setattr(public_runtime,'TormentFabric',FixtureFabric)
    root,core,descriptor,profile,_=owner_fixture._active_fixture(tmp_path)
    f=FixtureFabric(data_dir=str(root))
    try:
        ws=f.get_workspace('orchard',domains=['personal','archive','research'])
        # Match the existing admitted structural fixture, not product defaults.
        for policy in ws.domain_policies.values():policy['auto_merge_motifs']=False
        Path(ws.domain_policies_path).write_text(json.dumps({'policies':ws.domain_policies}),encoding='utf-8')
        f.create_agent('orchard','aria')
    finally:f.close()
    def reopen():
        public_runtime.close_public_runtime(str(root))
        return public_runtime.create_public_runtime(str(root),public_runtime.PublicRuntimeConfiguration(profile,admission_descriptor_path=descriptor))
    runtime=reopen()
    try:
        active=runtime.native_owner._recover_active_runtime(workspace_id='orchard')
        scope=active.lookup_shared('research').fabric_routing_scope
        database=runtime.native_owner.authority_facts.core_database_path
        with open_existing_native_core_connection(database) as opened:
            s=NativeMotifService(opened.connection);native=scope.runtime_scope
            common=dict(idempotency_namespace_id=scope.idempotency_namespace_id,motif_alias_namespace_id=scope.motif_alias_namespace_id,membership_identity_namespace_id=scope.membership_identity_namespace_id)
            def memory(i):
                return NativeDerivedMemoryCreationService(opened.connection).create(NativeDerivedMemoryCreationRequest(
                    operation_kind=DerivedMemoryCreateKind.IDENTITY_ANCHOR_CREATE,
                    legacy_source_namespace_id=native.legacy_source_namespace_id,memory_identity_namespace_id=native.identity_namespace_id,
                    semantic_scope_id=native.semantic_scope_id,idempotency_namespace_id=scope.idempotency_namespace_id,
                    idempotency_key=f'order-source-{i}',summary=f'Motif ordering structural source {i}',strength=.5,confidence=.8,half_life_days=30,user_id='aria',logical_step=i,created_ts=int(time.time()),
                    payload_fields=dict(workspace_id='orchard',domain_id='research',scope='shared',agent_id='aria'),
                    provenance=NativeProvenanceRecord('SYSTEM','test','system','DIRECT','KNOWN',1,2,'INPUT','test'),
                    governance=NativeMemoryGovernanceFacts(),embedding=[1.,0.,0.],expected_dimension=3)).source
            memories=[memory(i) for i in range(1,10)]
            state=MotifState(native.semantic_scope_id,'motif_research_0001','research','Structural fixture',(1.,0.,0.),.7,.8,('aria',),1,1,{}, {})
            first=s.create_motif_with_member(**common,motif_identity_namespace_id=scope.motif_identity_namespace_id,idempotency_key='order-parent',state=state,member_object_id=memories[0].memory_object_id)
            def append(motif_id,member,key):
                cur=s.get_current_motif(motif_id)
                args=dict(common,idempotency_key=key,motif_object_id=motif_id,expected_motif_revision_id=cur.motif_revision_id,state=replace(cur.state,last_active_ts=cur.state.last_active_ts+1),member_object_id=member)
                result=s.add_motif_member(**args)
                replay=s.add_motif_member(**args)
                assert (result.motif_object_id,result.motif_revision_id,result.membership_relationship_id)==(replay.motif_object_id,replay.motif_revision_id,replay.membership_relationship_id)
            append(first.motif_object_id,memories[1].memory_object_id,'order-before-split')
            cur=s.get_current_motif(first.motif_object_id)
            plan=NativeMotifSplitPlan(cur.motif_object_id,cur.motif_revision_id,replace(cur.state,last_active_ts=3),replace(cur.state,runtime_motif_id='motif_research_0001_split_0002',created_ts=3,last_active_ts=3),(memories[1].memory_object_id,),memories[2].memory_object_id,True)
            kwargs=dict(common,idempotency_key='order-split',motif_identity_namespace_id=scope.motif_identity_namespace_id,plan=plan)
            split=s.split_motif_with_member(**kwargs);again=s.split_motif_with_member(**kwargs)
            assert split.child_motif_object_id==again.child_motif_object_id and split.child_motif_revision_id==again.child_motif_revision_id
            yield dict(runtime=runtime,reopen=reopen,root=root,database=database,connection=opened.connection,service=s,reader=NativeMotifRuntimeReader(opened.connection),scope=scope,child=split.child_motif_object_id,memories=memories,append=append)
    finally:public_runtime.close_public_runtime(str(root))

def test_split_child_first_append_keeps_birth_order(bound):
    b=bound;expected=[m.memory_object_id for m in b['memories'][1:4]]
    b['append'](b['child'],expected[-1],'order-after-split-1')
    before=tuple(b['connection'].iterdump())
    actual=[m.member_object_id for m in b['reader'].list_ordered_current_motif_members(b['child'])]
    assert actual==expected
    assert tuple(b['connection'].iterdump())==before

def test_split_child_later_appends_public_query_and_restart(bound):
    b=bound
    for i,m in enumerate(b['memories'][3:]):b['append'](b['child'],m.memory_object_id,f'order-later-{i}')
    before=tuple(b['connection'].iterdump())
    for runtime in (b['runtime'],):
        result=runtime.query('orchard','aria','Motif ordering structural source',top_k=8,explain=True)
        assert result['results'] and len(result['results'])<=8
    assert tuple(b['connection'].iterdump())==before
    runtime=b['reopen']()
    result=runtime.query('orchard','aria','Motif ordering structural source',top_k=8,explain=True)
    assert result['results'] and len(result['results'])<=8
    expected=[m.memory_object_id for m in b['memories'][1:]]
    assert [m.member_object_id for m in b['reader'].list_ordered_current_motif_members(b['child'])]==expected
    assert tuple(b['connection'].iterdump())==before
