"""Original collective calculations and native operation publication recovery."""
from argparse import Namespace
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import importlib.util
import json
import types
import numpy as np
import pytest

from torment_service import collective_field as cf, collective_proposals as cp, collective_models as cm
from torment_service import collective_publication as pub
from torment_service.proposals import ProposalRegistry
from torment_service.substrate import native_collective_publication as recovery

BEFORE=Path(r'C:\TORMENT\diagnostics\SYSTEM_RECONSTRUCTION_20261208\repair_r24p_266\before/N/character_runtime/torment_service')


@pytest.fixture(autouse=True)
def release_reference_imports():
    yield
    import sys
    for name in tuple(sys.modules):
        if name.startswith('torment_service._original_r24p_'):
            sys.modules.pop(name)

def original(module):
    spec=importlib.util.spec_from_file_location('torment_service._original_r24p_'+module,BEFORE/(module+'.py'))
    result=importlib.util.module_from_spec(spec)
    import sys
    sys.modules[spec.name]=result;spec.loader.exec_module(result)
    return result

def packet(agent,i,**kw):
    return cm.ResonancePacket(packet_id='pkt_'+str(i),ts=100+i,workspace_id='lab',agent_id=agent,
        domain_id='research',source_eid=i,cycle_stage='S2',identity_state='s3',motifs=['a'],
        state_symbol='star',loop_type='loop',**kw)

@pytest.mark.parametrize('condition',['match','zero','below','cooldown','eviction','ties','alignment'])
def test_convergence_calculation_matches_original(tmp_path,monkeypatch,condition):
    old=original('collective_field');clock=types.SimpleNamespace(time=lambda:1000)
    monkeypatch.setattr(old,'time',clock);monkeypatch.setattr(cf,'time',clock)
    monkeypatch.setattr(cm,'_new_id',lambda prefix:prefix+'_exact')
    before=old.CollectiveField('lab',str(tmp_path/'old'));after=cf.CollectiveField('lab',str(tmp_path/'new'))
    a=packet('researcher',1);b=packet('builder',2);u=np.array([1.,0.,0.],dtype=np.float32)
    v=u.copy()
    if condition=='zero':v*=0
    if condition=='below':v=np.array([0.,1.,0.],dtype=np.float32)
    if condition=='alignment':b.cycle_stage='S5';b.state_symbol=None;b.motifs=[]
    for field in (before,after):
        field.append_packet(deepcopy(a),u)
        if condition=='cooldown':field._event_cooldowns[field._pair_key(a.agent_id,b.agent_id,a.domain_id)]=999
        if condition=='ties':field.append_packet(packet('third',3),u)
        if condition=='eviction':field._recent_max=1
    original_state=deepcopy(after._recent_packets);original_embeddings=deepcopy(after._recent_embeddings)
    planned,cooldown=after.plan_packet(b,v)
    assert after._recent_packets==original_state
    assert all(np.array_equal(after._recent_embeddings[k],value) for k,value in original_embeddings.items())
    expected=before.append_packet(b,v);actual=after.append_packet(b,v)
    project=lambda x:None if x is None else x.to_dict()
    assert project(planned)==project(expected)==project(actual)
    assert after._event_cooldowns==before._event_cooldowns
    assert [x.to_dict() for x in after._recent_packets]==[x.to_dict() for x in before._recent_packets]

@pytest.mark.parametrize('condition',['draft','confidence','persistence','proposed','cooldown','pending','registry_error','prepare_error','no_registry'])
def test_bridge_planning_matches_original(tmp_path,monkeypatch,condition):
    old=original('collective_proposals');clock=types.SimpleNamespace(time=lambda:1000)
    monkeypatch.setattr(old,'time',clock);monkeypatch.setattr(cp,'time',clock)
    event=dict(event_id='cev_original',domain_id='research',ts_end=1000,confidence=.9,
        dominant_motifs=['a'],participating_agents=['builder','researcher'],semantic_overlap=.95)
    class Registry:
        def list_pending(self,**kw):
            if condition=='registry_error':raise OSError('ordinary unavailable registry check')
            return [types.SimpleNamespace(note='collective_source')]*5 if condition=='pending' else []
        def prepare(self,**kw):
            if condition=='prepare_error':raise ValueError('ordinary prepare failure')
            return types.SimpleNamespace(proposal_id='original-proposal',**kw)
        submit=prepare
    before=old.CollectiveProposalBridge(str(tmp_path/'old'),'lab')
    after=cp.CollectiveProposalBridge(str(tmp_path/'new'),'lab')
    for bridge in (before,after):
        if condition!='persistence':bridge.tracker.record_event(dict(event,event_id='older'))
        if condition=='proposed':bridge.tracker.record_proposed(event['event_id'],'another-domain')
        if condition=='cooldown':bridge.tracker.record_proposed('older','research')
    if condition=='confidence':event['confidence']=.5
    registry=None if condition=='no_registry' else Registry()
    old_result=before.maybe_draft_proposal(event,registry,np.ones(3,dtype=np.float32))
    raw=Path(after.tracker._log_path).read_bytes() if Path(after.tracker._log_path).exists() else b''
    result,records,proposal,failure=after.plan_proposal(event,registry,np.ones(3,dtype=np.float32))
    assert failure is None and result.to_dict()==old_result.to_dict()
    assert (Path(after.tracker._log_path).read_bytes() if Path(after.tracker._log_path).exists() else b'')==raw
    assert len(records)==(2 if result.drafted else 1)
    assert (proposal is None)==(result.proposal_id is None)

def test_atomic_failure_distinguishes_no_effect_success_and_uncertainty(tmp_path,monkeypatch):
    path=tmp_path/'records.jsonl';a=dict(packet_id='a');b=dict(packet_id='b')
    pub.publish_row(path,a,identity=('packet_id',));before=path.read_bytes()
    original_replace=pub._replace_if_exact_predecessor_locked
    with monkeypatch.context() as m:
        m.setattr(pub,'_replace_if_exact_predecessor_locked',lambda *a:(_ for _ in ()).throw(OSError('before replacement')))
        assert pub.publish_row(path,b,identity=('packet_id',),fail_soft=True)['status']=='FAILED'
    assert path.read_bytes()==before
    def late(*args):original_replace(*args);raise OSError('after publication')
    with monkeypatch.context() as m:
        m.setattr(pub,'_replace_if_exact_predecessor_locked',late)
        assert pub.publish_row(path,b,identity=('packet_id',),fail_soft=True)['status']=='PUBLISHED'
    assert len(pub.read_rows(path))==2
    with pytest.raises(pub.PublicationConflict):pub.publish_row(path,dict(b,wrong=True),identity=('packet_id',))
    path.write_bytes(path.read_bytes()+b'{broken')
    with pytest.raises(pub.PublicationConflict):pub.publish_row(path,dict(packet_id='c'),identity=('packet_id',))

def test_frozen_unicode_bytes_survive_native_canonical_key_order(tmp_path):
    import base64
    from torment_service.substrate.native_public_mutation_receipts import _encode_payload,_decode_payload,_SCHEMA
    value=dict(packet_id='original',summary='Speaker e\u0301: a remembered café.',agent_id='researcher')
    row=pub.jsonl_bytes(value)
    plan=dict(schema=_SCHEMA,packet=value,rows_utf8=dict(PACKET=base64.b64encode(row).decode('ascii')))
    decoded=_decode_payload(_encode_payload(plan))
    assert decoded==plan and list(decoded['packet'])!=list(value)
    path=tmp_path/'packets.jsonl'
    pub.publish_row(path,value,identity=('packet_id',),encoded=row)
    before=path.read_bytes()
    outcome=pub.publish_row(path,decoded['packet'],identity=('packet_id',),encoded=base64.b64decode(decoded['rows_utf8']['PACKET']))
    assert outcome['already_present'] and path.read_bytes()==before
    with pytest.raises(pub.PublicationConflict):
        pub.publish_row(path,decoded['packet'],identity=('packet_id',))

def test_tracker_unpublished_live_effect_is_once_and_not_cold_reconstructed(tmp_path):
    bridge=cp.CollectiveProposalBridge(str(tmp_path),'lab')
    row=dict(type='pattern',pattern_key='research|a',event_id='event',domain_id='research',motifs=['a'],ts=2**40)
    bridge.tracker.apply_native_record('original-operation',row)
    bridge.tracker.apply_native_record('original-operation',row)
    bridge.tracker.finish_native_record('original-operation',row,False)
    bridge.tracker.refresh()
    assert bridge.tracker.count_recent('research',['a'],7200)==1
    cold=cp.CollectiveProposalBridge(str(tmp_path),'lab')
    assert cold.tracker.count_recent('research',['a'],7200)==0

def test_concurrent_original_and_recovery_writers_preserve_every_prefix(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from torment_service.proposals import ShareProposal
    field=cf.CollectiveField('lab',str(tmp_path));registry=ProposalRegistry(str(tmp_path),'lab','research')
    field.append_packet(packet('researcher',1),None)
    prefix=Path(field._packets_path).read_bytes()
    values=[packet('researcher' if i%2 else 'builder',i) for i in range(2,14)]
    def write(value):
        if int(value.packet_id.split('_')[-1])%2:field.append_packet(value,None)
        else:
            for _ in range(2):pub.publish_row(field._packets_path,value.to_dict(),identity=('packet_id',))
    with ThreadPoolExecutor(max_workers=4) as workers:list(workers.map(write,values))
    raw=Path(field._packets_path).read_bytes();assert raw.startswith(prefix)
    assert {r['packet_id'] for r in pub.read_rows(field._packets_path)}=={p.packet_id for p in values}|{'pkt_1'}
    assert len(pub.read_rows(field._packets_path))==13
    proposals=[registry.prepare('researcher','same',np.ones(3,dtype=np.float32),'collective_echo',.9,.9) for _ in range(8)]
    def publish(i):
        p=proposals[i]
        if i%2:registry.publish_prepared(p)
        else:pub.publish_row(registry.path,asdict(p),identity=('proposal_id',),encoded=registry.proposal_bytes(p))
    with ThreadPoolExecutor(max_workers=4) as workers:list(workers.map(publish,range(8)))
    assert set(registry.apply_events())=={p.proposal_id for p in proposals}
