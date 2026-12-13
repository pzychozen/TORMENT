"""Existing disabled-Character Genesis fixture; actual public ingestion and kernel."""
from pathlib import Path
import json
import numpy as np
from torment_service.fabric import TormentFabric
from torment_service import public_runtime as public
from torment_service.substrate.genesis_contracts import GenesisIntent
from torment_service.substrate.genesis_recovery import recover_active_native_genesis
from torment_service.substrate.local_policy import local_request
from torment_service.substrate.native_public_mutation_receipts import NativePublicMutationReceiptStore
from test_native_genesis_administration import intent_for,prepare
from test_native_genesis_character import run_bundle
from test_native_genesis_membership import run_memberships
from test_native_genesis_completion import run_seal
from test_native_genesis_recovery import activate_fixture,owner_for
from test_native_genesis_onboarding import DeterministicTestEmbedder,request_payload,run_driver

class FixtureFabric(TormentFabric):
    def __init__(self,*a,**kw):
        super().__init__(*a,**kw);self.kernel.embedder=DeterministicTestEmbedder()

def setup(parent,coupling='propose',mode='standard'):
    parent.mkdir(parents=True,exist_ok=True);root=parent/'root'
    from torment_service.substrate.genesis_onboarding import NativeGenesisOnboardingRequest,prepare_intent_plan
    from torment_service.domain_policy_setup import prepare_policy_setup,execute_policy_setup
    value=request_payload(root,False);value['agent']['identity_seed']['coupling_mode']=coupling
    value['workspace']['ordered_domains']=['personal'];value['agent']['private_motif_domain_id']='personal'
    intent=prepare_intent_plan(NativeGenesisOnboardingRequest.from_payload(value),intent_path=parent/'intent.json')
    run_driver(intent,parent/'intent.json')
    completion=recover_active_native_genesis(data_root=root).completion
    policy=dict(data_root=root,workspace_id='workspace',posture='solo_private_v1',request_path=parent/'policy.json')
    prepare_policy_setup(**policy);execute_policy_setup(**policy)
    cfg=public.PublicRuntimeConfiguration(completion.qualified_deployment_profile)
    from torment_service.substrate import local_policy
    if mode=='fast-solo' and hasattr(local_policy,'receipt_upgrade_access'):
        from torment_service.substrate.local_policy import receipt_upgrade_access
        from torment_service.substrate import receipt_progress
        with receipt_upgrade_access(root):
            owner=owner_for(root,completion)
            try:receipt_progress.migrate(NativePublicMutationReceiptStore(owner),'workspace','agent')
            finally:owner.close()
    return root,cfg,intent

def open_runtime(root,cfg,mode='standard'):
    public.TormentFabric=FixtureFabric
    with local_request(root,mode):return public.create_public_runtime(root,cfg)

def request(key='first',text='A new research observation was recorded.'):
    return dict(workspace_id='workspace',agent_id='agent',text=text,domain_id='personal',
        public_mutation_key=key,step=7,scope='private',supplied_embedding=[1.,0.,0.])

def identity_path(root):return root/'workspaces/workspace/agents/agent/identity.json'
def proposals(root):
    p=root/'workspaces/workspace/domains/personal/proposals.jsonl'
    return [json.loads(line) for line in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []
