"""Disposable fixtures for the Windows local gateway regression tests.

The deterministic three-value embedder comes from the original Genesis tests.
The separate release smoke uses real CPU BGE; these fixtures never load Qwen.
"""
import ctypes
import pytest
from torment_service import public_runtime as public
from torment_service.fabric import TormentFabric
from test_native_genesis_onboarding import DeterministicTestEmbedder

@pytest.fixture
def home(tmp_path,monkeypatch):
    from test_native_genesis_onboarding import request_payload,run_driver
    from torment_service.substrate.genesis_onboarding import NativeGenesisOnboardingRequest,prepare_intent_plan
    from torment_service.substrate.genesis_recovery import recover_active_native_genesis
    from types import SimpleNamespace
    root=tmp_path/'root';value=request_payload(root,True)
    value['workspace']['ordered_domains']=['personal']
    value['agent']['private_motif_domain_id']='personal'
    intent=prepare_intent_plan(NativeGenesisOnboardingRequest.from_payload(value),intent_path=tmp_path/'intent.json')
    run_driver(intent,tmp_path/'intent.json',embedder=DeterministicTestEmbedder())
    sealed=SimpleNamespace(completion=recover_active_native_genesis(data_root=root).completion)
    class FixtureFabric(TormentFabric):
        def __init__(self,*a,**kw):
            super().__init__(*a,**kw);self.kernel.embedder=DeterministicTestEmbedder()
    monkeypatch.setattr(public,'TormentFabric',FixtureFabric)
    for k in ['CHARACTER_ENABLE','SRG_ENABLE','COMPRESS_ENABLE','HIVEMIND_ENABLE','SPINE_ENABLE','THINKING_ADVISORY']:
        monkeypatch.setenv('TORMENT_'+k,'1' if k=='CHARACTER_ENABLE' else '0')
    from torment_service.domain_policy_setup import prepare_policy_setup,execute_policy_setup
    kwargs=dict(data_root=root,workspace_id='workspace',posture='solo_private_v1',request_path=tmp_path/'policy.json')
    prepare_policy_setup(**kwargs);execute_policy_setup(**kwargs)
    cfg=public.PublicRuntimeConfiguration(sealed.completion.qualified_deployment_profile)
    return root,cfg

def legacy(tmp_path):
    root=tmp_path/'legacy';p=root/'workspaces/preexisting/workspace_meta.json'
    p.parent.mkdir(parents=True);p.write_text('{"workspace_id":"preexisting"}')
    return root,public.create_public_runtime(root)


class ReleaseSwitch:
    def __init__(self,api):self.api=api;self.fail=True;self.calls=[]
    def __getattr__(self,k):return getattr(self.api,k)
    def CloseHandle(self,h):
        self.calls.append(h)
        if self.fail:ctypes.set_last_error(5);return 0
        return self.api.CloseHandle(h)

