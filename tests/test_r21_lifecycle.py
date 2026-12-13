"""R21 public-write lifecycle. Supplied embeddings; no altered production gates."""
from pathlib import Path
from dataclasses import asdict
import json, os, math
import numpy as np
import pytest
from collections.abc import Mapping
from torment_service.fabric import TormentFabric
from torment_service import public_runtime as public
from torment_service.substrate.genesis_onboarding import NativeGenesisOnboardingRequest,prepare_intent_plan
from torment_service.substrate.genesis_recovery import recover_active_native_genesis
from torment_service.substrate.motif_runtime_reader import NativeMotifRuntimeReader
from torment_service.substrate.native_compression_successor import _current_memory
from test_native_genesis_onboarding import request_payload,run_driver

DIM=128
def plain(value):
    if isinstance(value,Mapping):return {k:plain(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [plain(v) for v in value]
    if hasattr(value,'tolist'):return value.tolist()
    return value

def save(path,value):
    path.write_text(json.dumps(plain(value),indent=2,ensure_ascii=False,default=str)+'\n',encoding='utf-8')

class Encoder:
    provider,model,dim='fixture-provider','fixture-model',DIM
    def embed(self,text):
        v=np.zeros(DIM,dtype=np.float32);v[0]=1;return v

class FixtureFabric(TormentFabric):
    def __init__(self,*a,**kw):
        super().__init__(*a,**kw);self.kernel.embedder=Encoder()

def setup(parent,route,retention=False):
    root=parent/'root';os.environ.update(TORMENT_DATA_DIR=str(root),TORMENT_CHARACTER_ENABLE='0',TORMENT_COMPRESS_ENABLE='1' if retention else '0')
    public.TormentFabric=FixtureFabric
    if route=='native':
        value=request_payload(root,False)
        value['workspace']['ordered_domains']=['personal'];value['agent']['private_motif_domain_id']='personal'
        value['representation_lane']['dimension']=DIM;value['profile_choice']['representation_dimension']=DIM
        if retention:
            from torment_service.substrate.native_retention_contract import NATIVE_RETENTION_CONTRACT
            value['profile_choice'].update(compression_enabled=True,deep_memory_enabled=True,retention_contract=NATIVE_RETENTION_CONTRACT)
        intent=prepare_intent_plan(NativeGenesisOnboardingRequest.from_payload(value),intent_path=parent/'intent.json')
        run_driver(intent,parent/'intent.json')
        from torment_service.domain_policy_setup import prepare_policy_setup,execute_policy_setup
        p=dict(data_root=root,workspace_id='workspace',posture='solo_private_v1',request_path=parent/'policy.json')
        prepare_policy_setup(**p);execute_policy_setup(**p)
        cfg=public.PublicRuntimeConfiguration(recover_active_native_genesis(data_root=root).completion.qualified_deployment_profile)
        from torment_service.substrate import local_policy
        if hasattr(local_policy,'receipt_upgrade_access'):
            from torment_service.substrate import receipt_progress
            from torment_service.substrate.native_public_mutation_receipts import NativePublicMutationReceiptStore
            from test_native_genesis_recovery import owner_for
            with local_policy.receipt_upgrade_access(root):
                owner=owner_for(root,recover_active_native_genesis(data_root=root).completion)
                try:receipt_progress.migrate(NativePublicMutationReceiptStore(owner),'workspace','agent')
                finally:owner.close()
        return root,reopen(root,cfg),cfg
    f=FixtureFabric(str(root));f.get_workspace('workspace',domains=['personal']);f.create_agent('workspace','agent');f.close()
    return root,public.create_public_runtime(root),None

def reopen(root,cfg):
    if cfg:
        from torment_service.substrate.local_policy import local_request,requested_mode
        if requested_mode(root)=='fast-solo':return public.create_public_runtime(root,cfg)
        with local_request(root,'fast-solo'):return public.create_public_runtime(root,cfg)
    return public.create_public_runtime(root)

def bank():
    # One fixed path: broad cone gradually opens into two lobes. Unique
    # orthogonal components keep distinct observations below duplicate cutoff.
    result=[]
    for i in range(112):
        t=min(1,i/32)
        a=.88-.23*t;b=.10+.55*t
        v=np.zeros(DIM,dtype=np.float32);v[0]=a;v[1]=b*(1 if i%2 else -1)
        v[2+i]=math.sqrt(1-a*a-b*b)
        result.append(v)
    return result

def snapshot(rt,route):
    if route=='legacy':
        rt.create_agent('workspace','agent')
        ws=rt.get_workspace('workspace');reg=ws.motif_regs['personal']
        graph=rt.private_graphs[rt._agent_key('workspace','agent')]
        return dict(motifs=[dict(id=m.motif_id,members=list(m.members),centroid=m.centroid,strength=m.strength,stability=m.stability_score,radius=reg._motif_radius(m)) for m in reg.motifs.values()],
                    sources={str(eid):dict(ent.payload) for eid,ent in graph.entities.items()})
    with rt.native_owner._query_operation(embedder=Encoder(),workspace_id='workspace'):
        return native_snapshot(rt)

def native_snapshot(rt):
    scope=rt._active_runtime('workspace').lookup_private('agent')
    with scope.open_readers() as r:
        conn=r._qualified_connection.connection;reader=NativeMotifRuntimeReader(conn)
        native=scope.memory_runtime_scope;fs=scope.fabric_routing_scope
        sources={str(m.eid):dict(payload=plain(m.payload),object_id=str(_current_memory(conn,native.legacy_source_namespace_id,m.eid)['object_id'])) for m in r.memory_enumeration.list_current()}
        oid_to_eid={v['object_id']:int(k) for k,v in sources.items()}
        rows=[]
        for m in reader.list_runtime_motifs(motif_alias_namespace_id=fs.motif_alias_namespace_id,domain_id='personal',semantic_scope_id=native.semantic_scope_id):
            members=reader.list_ordered_current_motif_members(m.motif_object_id)
            rows.append(dict(id=m.read_model.runtime_motif_id,object_id=str(m.motif_object_id),members=[oid_to_eid[str(x.member_object_id)] for x in members],relationships=[asdict(x) for x in members],
                             centroid=m.read_model.centroid,strength=m.read_model.strength,stability=m.read_model.stability_score,radius=reader.motif_radius(m.motif_object_id,expected_dimension=DIM)))
        return dict(motifs=rows,sources=sources)

def ingest(rt,step,vector,key=None,text=None):
    return rt.ingest('workspace','agent',text or f'Controlled related experience number {step}.',domain_id='personal',scope='private',step=step,
                     supplied_embedding=vector.tolist(),public_mutation_key=key or f'r21-{step}')

@pytest.mark.parametrize('route',['native','legacy'])
def test_ordinary_lifecycle(tmp_path,route):
    root,rt,cfg=setup(tmp_path,route);vectors=bank();save(tmp_path/'frozen_vectors.json',vectors)
    from torment_service.substrate.local_policy import local_request
    context=local_request(root,'fast-solo' if route=='native' else 'standard');context.__enter__()
    trace=[]
    try:
        for i,v in enumerate(vectors,1):
            response=ingest(rt,i,v);state=snapshot(rt,route)
            row=dict(step=i,response=response,state=state);trace.append(row)
            save(tmp_path/'trace.json',trace)
            if i%16==0:print(route,i,len(state['sources']),[(m['id'],len(m['members']),m['radius']) for m in state['motifs']],flush=True)
        before=snapshot(rt,route)
        repeat=ingest(rt,113,vectors[-1],text='Controlled related experience number 112.')
        reinforced=snapshot(rt,route)
        replay=ingest(rt,113,vectors[-1],text='Controlled related experience number 112.')
        replayed=snapshot(rt,route)
        rt.close();rt=reopen(root,cfg)
        restarted=snapshot(rt,route)
        continuation=ingest(rt,114,np.eye(DIM,dtype=np.float32)[127])
        final=snapshot(rt,route)
        save(tmp_path/'final.json',dict(before=before,repeat=repeat,reinforced=reinforced,replay=replay,replayed=replayed,restarted=restarted,continuation=continuation,final=final))
        if route=='native':assert replayed==reinforced
        else:assert replayed['motifs']==reinforced['motifs']
        if route=='native':assert restarted==replayed
        else:
            assert restarted['motifs']==replayed['motifs']
            # Legacy rehydrates/reclassifies these two process-local trajectory
            # diagnostics on load. The raw before/after records remain saved;
            # exact lost-trajectory continuation is not an existing guarantee.
            persistent=lambda s:{eid:{k:v for k,v in p.items() if k not in ('traj_label','traj_last_classify_step')} for eid,p in s['sources'].items()}
            assert persistent(restarted)==persistent(replayed)
        for row in trace:
            admitted={str(x['response']['eid']) for x in trace if x['step']<=row['step'] and x['response'].get('stored')}
            memberships={eid:[] for eid in admitted}
            for m in row['state']['motifs']:
                for eid in m['members']:
                    if str(eid) in memberships:memberships[str(eid)].append(m['id'])
            assert all(len(set(x))==1 for x in memberships.values()),memberships
    finally:
        rt.close();context.__exit__(None,None,None)
