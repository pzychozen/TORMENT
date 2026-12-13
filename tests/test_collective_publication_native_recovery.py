"""Original kernel/public writer: authorized identities, deterministic engineering lane.

Real CPU BGE/Claude and HTTP evidence is separate in FUNCTIONAL_17.
"""
import json,re
from copy import deepcopy
from pathlib import Path
import numpy as np
import pytest
from torment_service.substrate import native_collective_publication as recovery
from torment_service.substrate import genesis_onboarding as g
from torment_service.public_runtime import create_public_runtime,close_public_runtime,PublicRuntimeConfiguration
from torment_service.substrate.native_retention_contract import deployment_profile_from_payload
from torment_service import domain_policy_setup
from torment_service.embeddings import HashEmbedding
from test_native_genesis_onboarding import run_driver

EVIDENCE=Path(r'C:\TORMENT\diagnostics\FUNCTIONAL_17_ORIGINAL_COLLECTIVE_20261212')

@pytest.fixture
def runtime(tmp_path,monkeypatch):
 export=(EVIDENCE/'hive_original.md').read_text(encoding='utf-8')
 for k in list(__import__('os').environ):
  if k.startswith('TORMENT_'):monkeypatch.delenv(k)
 for k,v in re.findall(r'^set "(\w+)=(.*?)"',export,re.M):
  if k.startswith('TORMENT_') and v and '%' not in v:monkeypatch.setenv(k,v)
 monkeypatch.setenv('TORMENT_EMBED_PROVIDER','hash')
 from torment_service.substrate.genesis_fence import canonical_genesis_root
 payload=json.loads((EVIDENCE/'request.json').read_text());root=tmp_path/'home';payload['data_root_identity']=str(canonical_genesis_root(root))
 for lane in (payload['profile_choice'],payload['representation_lane']):
  prefix='representation_' if lane is payload['profile_choice'] else ''
  lane[prefix+'provider']='hash';lane[prefix+'model']='hash:384:torment'
 intent=g.prepare_intent_plan(g.NativeGenesisOnboardingRequest.from_payload(payload),intent_path=tmp_path/'intent.json')
 result=run_driver(intent,tmp_path/'intent.json',embedder=HashEmbedding())
 policy=dict(data_root=root,workspace_id='repair_hive',posture='hivemind_initial_v1',request_path=tmp_path/'policy.json')
 domain_policy_setup.prepare_policy_setup(**policy);domain_policy_setup.execute_policy_setup(**policy)
 config=PublicRuntimeConfiguration(effective_profile=deployment_profile_from_payload(result['qualified_deployment_profile']))
 rt=create_public_runtime(root,config)
 try:yield root,rt,config
 finally:close_public_runtime(root)

def request(owner,key,*,step=10,axis=0):
 v=np.eye(384,dtype=np.float32)[axis]
 return dict(workspace_id='repair_hive',agent_id=owner,text='The copper signal cable connects the sensor and amplifier.',domain_id='research',scope='private',step=step,public_mutation_key=key,supplied_embedding=v.tolist())

def kernel_state(rt):
 # Original process-local kernel snapshots: no Nornweave carrier assumption.
 import pickle
 return {k:pickle.dumps(v,protocol=5) for k,v in rt.cognition_fabric._kernel_contexts.items()}

@pytest.mark.parametrize('cut',['PLAN','AFTER_PACKET','EFFECT_PACKET','LIVE_PACKET','AFTER_EVENT','LIVE_COOLDOWN','AFTER_PATTERN','APPLIED'])
def test_original_event_boundaries(runtime,monkeypatch,cut,tmp_path):
 root,rt,config=runtime
 assert rt.ingest(**request('researcher','first'))['stored']
 field=rt.cognition_fabric._get_collective_field('repair_hive');bridge=rt.cognition_fabric._get_proposal_bridge('repair_hive')
 plans=[]
 def stop(name,plan):
  if name==cut:plans.append(deepcopy(plan));raise RuntimeError('qualified interruption')
 q=request('builder','original-e\u0301')
 with monkeypatch.context() as m:
  m.setattr(recovery,'_stage',stop)
  with pytest.raises(RuntimeError,match='qualified interruption'):rt.ingest(**q)
 def never(*a,**kw):raise AssertionError('completed cognition or frozen decision repeated')
 with monkeypatch.context() as m:
  m.setattr(rt._executor,'_prepare',never);m.setattr(field,'plan_packet',never);m.setattr(bridge,'plan_proposal',never)
  result=rt.ingest(**q)
 assert result['stored'] and len(field.all_packets())==2 and len(field.recent_events())==1
 assert len(field._recent_packets)==2 and len(field._recent_embeddings)==2 and len(field._event_cooldowns)==1
 from torment_service.collective_publication import read_rows
 assert len(read_rows(bridge.tracker._log_path))==1
 before=deepcopy((field.all_packets(),field.recent_events(),field._event_cooldowns,read_rows(bridge.tracker._log_path)))
 assert rt.ingest(**q)==result
 assert (field.all_packets(),field.recent_events(),field._event_cooldowns,read_rows(bridge.tracker._log_path))==before
 (tmp_path/'RESULT.json').write_text(json.dumps(dict(cut=cut,plans=plans,result=result,packets=before[0],events=before[1]),default=str,indent=2))

def test_cross_owner_settlement_cold_recovery_and_old_completed_parent(runtime,monkeypatch):
 root,rt,config=runtime;plans=[];q=request('researcher','interrupted')
 def stop(name,plan):
  if name=='AFTER_PACKET':plans.append(deepcopy(plan));raise RuntimeError('published interruption')
 with monkeypatch.context() as m:
  m.setattr(recovery,'_stage',stop)
  with pytest.raises(RuntimeError):rt.ingest(**q)
 original_prepare=rt._executor._prepare;owners=[]
 def observed(req):owners.append(req.agent_id);return original_prepare(req)
 with monkeypatch.context() as m:
  m.setattr(rt._executor,'_prepare',observed)
  second=rt.ingest(**request('builder','independent'))
 assert second['stored'] and owners==['builder']
 field=rt.cognition_fabric._get_collective_field('repair_hive');packets=deepcopy(field.all_packets())
 assert len(packets)==2 and packets[0]==plans[0]['packet']
 close_public_runtime(root);rt=create_public_runtime(root,config)
 def never(*a,**kw):raise AssertionError('cold recovery repeated cognition')
 with monkeypatch.context() as m:
  m.setattr(rt._executor,'_prepare',never)
  result=rt.ingest(**q);assert rt.ingest(**q)==result
 field=rt.cognition_fabric._get_collective_field('repair_hive')
 assert field.all_packets()==packets and not field._recent_embeddings and not field._event_cooldowns
 assert rt.ingest(**request('researcher','new-experience',step=11,axis=1))['stored']

def test_original_collective_proposal_identity_after_interrupted_publication(runtime,monkeypatch):
 import time
 from torment_service.proposals import ProposalRegistry
 from torment_service.collective_publication import read_rows
 root,rt,config=runtime;u=np.eye(384,dtype=np.float32)[0];v=.9*u+np.sqrt(1-.9**2)*np.eye(384,dtype=np.float32)[1]
 def experience(owner,key,step,vector):
  # Public supplied-modulation fixture, not a claim about natural kernel phases.
  # The unmodified original kernel produced confidence .56 in the preserved
  # natural-phase run, correctly declining a proposal. Use its existing input
  # seam to reach the eligible publication branch without changing thresholds.
  return dict(request(owner,key,step=step),supplied_embedding=vector.tolist(),
      tri_mod={'cycle_stage':2.0,'identity_state':7.0})
 for owner,key,step,vector in [('researcher','a1',7,v),('builder','b1',9,v),('builder','b2',10,u)]:
  result=rt.ingest(**experience(owner,key,step,vector));assert result['stored'] and not result['reinforced']
 field=rt.cognition_fabric._get_collective_field('repair_hive')
 remaining=31-(time.time()-max(field._event_cooldowns.values()))
 if remaining>0:time.sleep(remaining)
 q=experience('researcher','original-proposal',11,u);plans=[]
 def cut(name,plan):
  if name=='AFTER_PROPOSAL':plans.append(deepcopy(plan));raise RuntimeError('proposal published before effect receipt')
 with monkeypatch.context() as m:
  m.setattr(recovery,'_stage',cut)
  with pytest.raises(RuntimeError,match='proposal published'):rt.ingest(**q)
 assert len(plans)==1;plan=plans[0];registry=ProposalRegistry(str(root),'repair_hive','research')
 original_id=plan['proposal']['proposal_id'];assert original_id in registry.apply_events()
 def never(*a,**kw):raise AssertionError('proposal decision or cognition repeated')
 with monkeypatch.context() as m:
  m.setattr(rt._executor,'_prepare',never);m.setattr(recovery.NativeCollectivePublication,'_plan',never)
  result=rt.ingest(**q);assert rt.ingest(**q)==result
 assert len(registry.apply_events())==1 and original_id in registry.apply_events()
 bridge=rt.cognition_fabric._get_proposal_bridge('repair_hive');rows=read_rows(bridge.tracker._log_path)
 assert len([x for x in rows if x['type']=='proposed' and x['event_id']==plan['event']['event_id']])==1

def test_disabled_collective_mode_does_not_enroll_solo_or_create_field(runtime):
 import sqlite3
 from torment_service.substrate.native_public_mutation_receipts import _decode_payload
 root,rt,config=runtime;rt.cognition_fabric._hivemind_enable=False
 assert rt.ingest(**request('researcher','disabled'))['stored']
 with sqlite3.connect(rt.native_owner.authority_facts.core_database_path) as c:
  rows=c.execute('SELECT idempotency_key,canonical_intent_json FROM operations').fetchall()
 assert not any('NATIVE_COLLECTIVE_PUBLICATION' in key for key,_ in rows)
 for key,raw in rows:
  if ':RESERVED:' in key:assert 'collective_publication_recovery_contract' not in _decode_payload(raw)
 assert not (root/'workspaces/repair_hive/collective').exists()

def test_frozen_publication_survives_disabled_next_session(runtime,monkeypatch):
 root,rt,config=runtime;q=request('researcher','enabled-then-disabled');plans=[]
 def cut(name,plan):
  if name=='AFTER_PACKET':plans.append(deepcopy(plan));raise RuntimeError('original enrolled packet')
 with monkeypatch.context() as m:
  m.setattr(recovery,'_stage',cut)
  with pytest.raises(RuntimeError):rt.ingest(**q)
 rt.cognition_fabric._hivemind_enable=False
 assert rt.ingest(**q)['stored']
 field=rt.cognition_fabric._get_collective_field('repair_hive')
 assert field.all_packets()==[plans[0]['packet']]

def test_historical_unenrolled_receipt_keeps_original_replay_contract(runtime,monkeypatch):
 from torment_service.substrate.native_public_mutation_receipts import NativePublicMutationReceiptStore
 from torment_service.substrate.native_public_ingest_executor import NativePublicIngestInterruption
 root,rt,config=runtime;q=request('researcher','historical-parent')
 reserve=NativePublicMutationReceiptStore.reserve;execute=rt._executor.execute
 def historical(self,**kw):kw['collective_publication_recovery']=False;return reserve(self,**kw)
 with monkeypatch.context() as m:
  m.setattr(NativePublicMutationReceiptStore,'reserve',historical)
  m.setattr(rt._executor,'execute',lambda req:execute(req,_test_interrupt_after='POST_WRITE'))
  with pytest.raises(NativePublicIngestInterruption):rt.ingest(**q)
 field=rt.cognition_fabric._get_collective_field('repair_hive');assert len(field.all_packets())==1
 result=rt.ingest(**q);assert len(field.all_packets())==2
 assert rt.ingest(**q)==result and len(field.all_packets())==2
