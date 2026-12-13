"""R18 admitted public-path identity/recovery; original Genesis engineering fixture."""
import copy,json,sqlite3,unicodedata,hashlib
import numpy as np
import pytest
from test_r21_lifecycle import setup,reopen,snapshot,save,DIM
from torment_service.substrate.local_policy import local_request
from torment_service.substrate.native_public_ingest_executor import (
    NativePublicIngestRequest,NativePublicIngestInterruption,_fingerprint,_fingerprint_v1,_fingerprint_version)
from torment_service.substrate.native_public_mutation_receipts import (
    PublicMutationIdempotencyConflict,PublicMutationRecoveryRequired,_decode_reservation,_decode_prepared)
from torment_service.public_mutation_identity import PublicMutationKeyError

@pytest.fixture(autouse=True)
def isolate_engineering_factory(monkeypatch):
    # R21's standalone helper assigns this factory directly. Restore it so
    # later REST tests retain their own established embedding dimension.
    from torment_service import public_runtime
    monkeypatch.setattr(public_runtime,'TormentFabric',public_runtime.TormentFabric)

def request():
    v=np.zeros(DIM,dtype=np.float32);v[0]=1
    return dict(workspace_id='workspace',agent_id='agent',text='The cafe\u0301 lantern and é sign.',step=1,
        domain_id='personal',scope='private',supplied_embedding=v.tolist(),public_mutation_key='r18-cle\u0301',
        tri_mod=dict(write_mult=1.,survival_steps=200.,tearing_risk=.2,seed_pos0=[1.,2.,3.]))

def evidence(rt):
    with sqlite3.connect(str(rt.native_owner.authority_facts.core_database_path)) as c:
        return c.execute('SELECT idempotency_key,canonical_intent_json FROM operations ORDER BY idempotency_key').fetchall()

def reservation(rt):
    return _decode_reservation(next(v for k,v in evidence(rt) if ':RESERVED:' in k))

@pytest.mark.parametrize('stage',['RESERVED','COGNITION_STARTED','PREPARED','POST_WRITE','COMPLETE'])
@pytest.mark.parametrize('field,value',[('write_mult',2.),('survival_steps',0.),('seed_pos0',[3.,2.,1.])])
def test_new_fingerprint_conflict_before_cognition(tmp_path,monkeypatch,stage,field,value):
    root,rt,cfg=setup(tmp_path,'native');q=request();calls=[];original=rt._executor._prepare
    def prepare(req):calls.append(req);return original(req)
    monkeypatch.setattr(rt._executor,'_prepare',prepare)
    try:
      with local_request(root,'fast-solo'):
        if stage=='COMPLETE':rt.ingest(**q)
        else:
            execute=rt._executor.execute
            with monkeypatch.context() as patch:
                patch.setattr(rt._executor,'execute',lambda req:execute(req,_test_interrupt_after=stage))
                with pytest.raises(NativePublicIngestInterruption):rt.ingest(**q)
        before=evidence(rt);n=len(calls);changed=copy.deepcopy(q);changed['tri_mod'][field]=value
        assert _fingerprint_v1(NativePublicIngestRequest(**changed))==_fingerprint_v1(NativePublicIngestRequest(**q))
        assert reservation(rt).public_request_fingerprint.startswith('public-ingest/v2/')
        with pytest.raises(PublicMutationIdempotencyConflict):rt.ingest(**changed)
        assert len(calls)==n and evidence(rt)==before
        save(tmp_path/'conflict.json',dict(stage=stage,original=q,changed=changed,receipts=before,prepare_calls=n))
    finally:rt.close()

@pytest.mark.parametrize('stage',['RESERVED','PREPARED','source','POST_WRITE','COMPLETE'])
def test_new_exact_retry_restart_and_distinct_experience(tmp_path,monkeypatch,stage):
    root,rt,cfg=setup(tmp_path,'native');q=request()
    try:
      with local_request(root,'fast-solo'):
        if stage=='COMPLETE':first=rt.ingest(**q)
        else:
            execute=rt._executor.execute
            kw={'_test_storage_stop_after':'source'} if stage=='source' else {'_test_interrupt_after':stage}
            with monkeypatch.context() as patch:
                patch.setattr(rt._executor,'execute',lambda req:execute(req,**kw))
                with pytest.raises(RuntimeError):rt.ingest(**q)
        rt.close();rt=reopen(root,cfg);result=rt.ingest(**q)
        if stage=='COMPLETE':assert result==first
        roles=rt.cognition_fabric.role_store.load('workspace','agent').to_dict();assert roles['samples']==1
        before=evidence(rt);state=snapshot(rt,'native');assert rt.ingest(**q)==result
        assert evidence(rt)==before and snapshot(rt,'native')==state
        assert rt.cognition_fabric.role_store.load('workspace','agent').to_dict()==roles
        # Different opaque spelling is a distinct experience even at identical logical step/content.
        q2=copy.deepcopy(q);q2['public_mutation_key']=unicodedata.normalize('NFC',q['public_mutation_key'])
        second=rt.ingest(**q2);assert second['stored'] and second['reinforced']
        assert rt.cognition_fabric.role_store.load('workspace','agent').samples==2
        assert len([k for k,v in evidence(rt) if ':RESERVED:' in k])==2
        assert all('public-mutation/v1/' in k for k,v in evidence(rt) if ':RESERVED:' in k)
        save(tmp_path/'recovery.json',dict(stage=stage,first=result,second=second,receipts=evidence(rt),state=snapshot(rt,'native')))
    finally:rt.close()

def test_exact_attributed_unicode_with_modulation(tmp_path):
    root,rt,cfg=setup(tmp_path,'native');q=request()
    # Original R03 structural attribution fixture; no character or speech generation.
    text='User said: "cafe\u0301"\nTest generated reply: "e\u0301 / é"'
    marker=dict(schema='nornweave.chat-exchange/1',character_name='Test',text_sha256=hashlib.sha256(text.encode()).hexdigest())
    q.update(text=text,extra_payload={'nornweave_chat_exchange':marker});q['tri_mod']['label-e\u0301']=1.
    try:
      with local_request(root,'fast-solo'):
        result=rt.ingest(**q);r=reservation(rt)
        p=_decode_prepared(next(v for k,v in evidence(rt) if ':PREPARED:' in k),r)
        assert dict(p.flexible_payload['nornweave_chat_exchange'])==marker
        assert 'label-e\u0301' in p.tri_mod and 'label-é' not in p.tri_mod
        if 'source' in r.payload:
            assert r.payload['source']['text']==text and r.payload['source']['write_id']==q['public_mutation_key']
            history=rt._executor._receipts.list_history('workspace','agent')['records']
            assert history[0]['original_text']==text and history[0]['chat_attribution']==marker
        before=evidence(rt);assert rt.ingest(**q)==result and evidence(rt)==before
        with pytest.raises(PublicMutationIdempotencyConflict):rt.ingest(**dict(q,text=unicodedata.normalize('NFC',text)))
        assert evidence(rt)==before
    finally:rt.close()

def test_v2_exact_serialization_and_version_selection():
    q=NativePublicIngestRequest(**request());from dataclasses import replace
    assert _fingerprint(q,version='v1')==_fingerprint_v1(q)
    assert _fingerprint_version(_fingerprint(q))=='v2' and _fingerprint_version(_fingerprint_v1(q))=='v1'
    assert _fingerprint(q)==_fingerprint(replace(q,tri_mod=dict(reversed(list(q.tri_mod.items())))))
    assert _fingerprint(replace(q,tri_mod=None))!=_fingerprint(replace(q,tri_mod={}))
    assert _fingerprint(replace(q,tri_mod={'e\u0301':1}))!=_fingerprint(replace(q,tri_mod={'é':1}))
    with pytest.raises(PublicMutationKeyError):_fingerprint(replace(q,tri_mod={'value':float('nan')}))
    # The historical version does not begin serializing previously omitted inputs.
    assert _fingerprint(replace(q,tri_mod={'value':float('nan')}),version='v1')==_fingerprint_v1(q)
    with pytest.raises(RuntimeError):_fingerprint_version('public-ingest/v3/'+'0'*64)

def test_reservation_lookup_is_read_only(tmp_path):
    root,rt,cfg=setup(tmp_path,'native')
    try:
      with local_request(root,'fast-solo'):
        before=evidence(rt)
        assert rt._executor._receipts.lookup_reservation(workspace_id='workspace',agent_id='agent',native_operation_key='absent') is None
        assert evidence(rt)==before
    finally:rt.close()

@pytest.mark.parametrize('stage',['RESERVED','PREPARED','COMPLETE'])
def test_repeatable_legacy_receipt_compatibility(tmp_path,monkeypatch,stage):
    # Test-only old fingerprint producer; the receipt writer and all mathematics
    # are real. Separate external evidence contains pre-edit application receipts.
    from torment_service.substrate import native_public_ingest_executor as module
    root,rt,cfg=setup(tmp_path,'native');q=request();current=module._fingerprint
    try:
      with local_request(root,'fast-solo'):
        with monkeypatch.context() as old:
            old.setattr(module,'_fingerprint',lambda req,**kw:module._fingerprint_v1(req))
            if stage=='COMPLETE':rt.ingest(**q)
            else:
                execute=rt._executor.execute
                old.setattr(rt._executor,'execute',lambda req:execute(req,_test_interrupt_after=stage))
                with pytest.raises(NativePublicIngestInterruption):rt.ingest(**q)
        before=dict(evidence(rt));assert _fingerprint_version(reservation(rt).public_request_fingerprint)=='v1'
        changed=copy.deepcopy(q);changed['tri_mod']['survival_steps']=0.
        assert current(NativePublicIngestRequest(**changed))!=current(NativePublicIngestRequest(**q))
        result=rt.ingest(**changed);after=dict(evidence(rt))
        assert all(after[k]==v for k,v in before.items())
        assert rt.ingest(**changed)==result and dict(evidence(rt))==after
        assert rt.cognition_fabric.role_store.load('workspace','agent').samples==1
        p=_decode_prepared(next(v for k,v in after.items() if ':PREPARED:' in k),reservation(rt))
        assert p.tri_mod['survival_steps']==(0. if stage=='RESERVED' else 200.)
        with pytest.raises(PublicMutationIdempotencyConflict):rt.ingest(**dict(changed,text='Different experience'))
        assert dict(evidence(rt))==after
    finally:rt.close()
