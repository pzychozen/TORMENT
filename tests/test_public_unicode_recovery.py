"""R03: exact public evidence and canonical native retry remain distinct."""
from dataclasses import replace
from hashlib import sha256
import json,sqlite3,unicodedata
import pytest
from torment_service.public_runtime import close_public_runtime
from torment_service.substrate.native_public_ingest_executor import NativePublicIngestRequest
from torment_service.substrate.native_public_mutation_receipts import (
    NativePublicMutationReceiptStore,PublicMutationIdempotencyConflict,PublicMutationRecoveryRequired,
    PublicMutationReceiptError,_decode_payload,_encode_payload,_digest,_decode_reservation,_decode_prepared)
from torment_service.substrate.canonical_intent import canonical_intent_text
from torment_service.public_mutation_identity import normalize_public_mutation_key,derive_native_operation_key
from test_p9d_i3b0_native_materialization_fencing import _native_runtime
from test_substrate_derived_memory import _database,_request as derived_request,_payload
from torment_service.substrate.derived_memory import NativeDerivedMemoryCreationService
from torment_service.substrate.errors import SubstrateIdempotencyConflict

NFD='cafe\u0301';NFC=unicodedata.normalize('NFC',NFD)
def evidence(rt):
    with sqlite3.connect(str(rt.native_owner.authority_facts.core_database_path)) as con:
        return con.execute('SELECT idempotency_key,canonical_intent_json FROM operations ORDER BY idempotency_key').fetchall()
def request(text,key='cle\u0301',**kw):
    return dict(workspace_id='orchard',agent_id='aria',text=text,public_mutation_key=key,
                step=7,domain_id='personal',supplied_embedding=[1.,0.,0.],scope='private',**kw)
def prepared(rt):
    rows=dict(evidence(rt)); reserved=[v for k,v in rows.items() if ':RESERVED:' in k]
    return [_decode_prepared(v,_decode_reservation(reserved[0])) for k,v in rows.items() if ':PREPARED:' in k]
def check_source(rt,text,key,attribution=None):
    p=prepared(rt)[0]
    # The established summary path folds whitespace. Original occurrence text
    # is a separate Nornweave source, not a demand to change summarization.
    assert p.summary==' '.join(text.split())
    if attribution is not None:assert p.flexible_payload['nornweave_chat_exchange']==attribution
    receipts=NativePublicMutationReceiptStore(rt.native_owner)
    if hasattr(receipts,'list_history'):
        h=receipts.list_history('orchard','aria')['records'][-1]
        assert h['original_text']==text and h['write_id']==key
        if attribution is not None:assert h['chat_attribution']==attribution

@pytest.mark.parametrize('text',[NFC,NFD])
@pytest.mark.parametrize('stage',[None,'RESERVED','COGNITION_STARTED','PREPARED','source','POST_WRITE','precommit_canonical_failure'])
def test_public_exact_retry_and_interruption(tmp_path,monkeypatch,text,stage):
    home,rt=_native_runtime(tmp_path,monkeypatch);q=request(text);calls=[]
    original=rt.cognition_fabric.kernel.process
    def process(*a,**kw):calls.append(1);return original(*a,**kw)
    monkeypatch.setattr(rt.cognition_fabric.kernel,'process',process)
    try:
        if stage:
            kwargs={'_test_storage_stop_after':stage} if stage in ('source','precommit_canonical_failure') else {'_test_interrupt_after':stage}
            if stage=='precommit_canonical_failure':
                with pytest.raises(RuntimeError):
                    rt._executor.execute(NativePublicIngestRequest(**q),**kwargs,_test_interrupt_after='POST_WRITE')
                first=rt.ingest(**q)
                assert not first.get('stored')
                before=evidence(rt);assert rt.ingest(**q)==first and evidence(rt)==before
                return
            with pytest.raises(RuntimeError):rt._executor.execute(NativePublicIngestRequest(**q),**kwargs)
        if stage=='COGNITION_STARTED':
            before=evidence(rt)
            with pytest.raises(PublicMutationRecoveryRequired):rt.ingest(**q)
            assert evidence(rt)==before and calls==[];return
        result=rt.ingest(**q);assert result['stored'] or result['reinforced']
        check_source(rt,text,q['public_mutation_key'])
        before=evidence(rt);count=len(calls)
        assert rt.ingest(**q)==result and evidence(rt)==before and len(calls)==count==1
    finally:close_public_runtime(home)

def test_public_exact_identity_and_distinct_experiences(tmp_path,monkeypatch):
    home,rt=_native_runtime(tmp_path,monkeypatch)
    try:
        q=request(NFD);rt.ingest(**q);before=evidence(rt)
        for changes in [dict(text=NFC),dict(extra_payload={'note':NFD}),dict(step=8)]:
            with pytest.raises(PublicMutationIdempotencyConflict):rt.ingest(**dict(q,**changes))
            assert evidence(rt)==before
        # Equal logical step/content are two new occurrences, even if a canonical
        # memory is reinforced. NFC/NFD opaque keys must not collapse.
        for key in [unicodedata.normalize('NFC',q['public_mutation_key']),'new-experience']:
            rt.ingest(**dict(q,public_mutation_key=key))
        reserved=[_decode_payload(v) for k,v in evidence(rt) if ':RESERVED:' in k]
        assert len({v['native_operation_key'] for v in reserved})==3
        store=NativePublicMutationReceiptStore(rt.native_owner)
        if hasattr(store,'list_history'):
            records=store.list_history('orchard','aria')['records'];assert len(records)==3
            assert [r['original_text'] for r in records]==[NFD]*3
    finally:close_public_runtime(home)

def test_attributed_decomposed_sources(tmp_path,monkeypatch):
    home,rt=_native_runtime(tmp_path,monkeypatch)
    # Structural speaker-attribution fixture; no model call or invented character.
    name='Speaker e\u0301';user='User cafe\u0301';reply='Reply cafe\u0301'
    text='User said: '+json.dumps(user,ensure_ascii=False)+'\n'+name+' generated reply: '+json.dumps(reply,ensure_ascii=False)
    marker=dict(schema='nornweave.chat-exchange/1',character_name=name,text_sha256=sha256(text.encode()).hexdigest())
    q=request(text,extra_payload={'nornweave_chat_exchange':marker})
    try:
        with pytest.raises(RuntimeError):rt._executor.execute(NativePublicIngestRequest(**q),_test_interrupt_after='PREPARED')
        result=rt.ingest(**q);check_source(rt,text,q['public_mutation_key'],marker)
        before=evidence(rt);assert rt.ingest(**q)==result and evidence(rt)==before
    finally:close_public_runtime(home)

def test_receipt_codec_is_local_and_legacy_bytes_unchanged():
    p=dict(schema='TORMENT_PUBLIC_MUTATION_RECEIPT_V1',source={'text':NFC})
    assert _encode_payload(p)==canonical_intent_text(p)
    assert _digest(p)==sha256(canonical_intent_text(p).encode()).hexdigest()
    q=dict(p,source={'text':NFD,'cle\u0301':NFD})
    wire=_encode_payload(q);assert _decode_payload(wire)==q and canonical_intent_text(json.loads(wire))==wire
    assert canonical_intent_text(NFD)==canonical_intent_text(NFC)
    assert _encode_payload(q)!=_encode_payload(p)
    for field,value in [('source',{'text':'tampered'}),('public_exact_payload',{'schema':'wrong','json':'{}'})]:
        bad=json.loads(wire);bad[field]=value
        with pytest.raises(PublicMutationReceiptError):_decode_payload(canonical_intent_text(bad))

def test_public_reinforced_occurrence_recovery(tmp_path,monkeypatch):
    home,rt=_native_runtime(tmp_path,monkeypatch)
    try:
        first=rt.ingest(**request(NFD,'first'))
        q=request(NFD,'second')
        with pytest.raises(RuntimeError):rt._executor.execute(NativePublicIngestRequest(**q),_test_interrupt_after='POST_WRITE')
        second=rt.ingest(**q);assert second['reinforced'] and second['eid']==first['eid']
        before=evidence(rt);assert rt.ingest(**q)==second and evidence(rt)==before
        store=NativePublicMutationReceiptStore(rt.native_owner)
        if hasattr(store,'list_history'):
            records=store.list_history('orchard','aria')['records']
            assert [r['original_text'] for r in records]==[NFD,NFD]
            assert [r['write_id'] for r in records]==['first','second']
    finally:close_public_runtime(home)

@pytest.mark.parametrize('entry',['commit','recover'])
def test_native_composition_canonical_retry(tmp_path,entry):
    from test_substrate_memory_motif_composition import _database as database,_request as make
    from torment_service.substrate.memory_motif_composition import NativeMemoryMotifCompositionService
    values=database(tmp_path);con=values['connection']
    try:
        service=NativeMemoryMotifCompositionService(con);q=make(values,summary=NFD)
        result=service.commit(service.prepare_plan(q));before=list(con.iterdump())
        if entry=='commit':again=service.commit(service.prepare_plan(q))
        else:again=service.recover_committed(q)
        assert again==result and list(con.iterdump())==before
        assert service.recover_committed(replace(q,summary=NFC))==result
        with pytest.raises(SubstrateIdempotencyConflict):service.recover_committed(replace(q,summary='changed'))
    finally:values['qualified'].close()

def test_native_reinforcement_provenance_retry(tmp_path):
    from test_substrate_memory_reinforcement import _database as database,_source,_request as make
    from torment_service.substrate.memory_reinforcement import NativeMemoryReinforcementService
    from torment_service.substrate.provenance import NativeProvenanceRecord
    values=database(tmp_path);con=values['connection']
    try:
        source,e1=_source(values)
        provenance=NativeProvenanceRecord('DIRECT','user_input','user','DIRECT','KNOWN',1,2,'INPUT',NFD)
        q=replace(make(values,source,e1),direct_ingest_provenance_backfill=provenance)
        service=NativeMemoryReinforcementService(con)
        with pytest.raises(RuntimeError):service.reinforce(q,_test_stop_after='source')
        result=service.reinforce(q);before=list(con.iterdump())
        assert service.reinforce(q)==result and list(con.iterdump())==before
        with pytest.raises(SubstrateIdempotencyConflict):
            service.reinforce(replace(q,direct_ingest_provenance_backfill=replace(provenance,descriptive_notes='changed')))
    finally:values['qualified'].close()

def test_typed_successor_canonical_retry(tmp_path):
    from torment_service.substrate.derived_memory import NativeTypedMemorySuccessorRequest,NativeTypedMemorySuccessorService,IdentityAnchorLifecyclePatch
    from torment_service.substrate.native_world_runtime import WorldDiagnosticSuccessorMaterialization
    values=_database(tmp_path);con=values['connection']
    try:
        created=NativeDerivedMemoryCreationService(con).create(derived_request(values))
        # An admitted textual diagnostic carrier, not a new trajectory class or
        # any change to the world's classifier/integrator.
        diagnostic=WorldDiagnosticSuccessorMaterialization.create(predecessor_revision_id=created.source.memory_revision_id,
            predecessor_revision_ordinal=1,traj_label=NFD,traj_last_classify_step=7)
        q=NativeTypedMemorySuccessorRequest(legacy_source_namespace_id=values['alias'],eid=0,
            expected_revision_id=created.source.memory_revision_id,expected_representation_id=created.representation_id,
            idempotency_namespace_id=values['idempotency'],idempotency_key='successor',expected_dimension=3,
            patch=IdentityAnchorLifecyclePatch.weak_old(anchor_superseded_by=9,last_reinforced=1200),world_diagnostic_materialization=diagnostic)
        service=NativeTypedMemorySuccessorService(con)
        with pytest.raises(RuntimeError):service.publish_identity_anchor_lifecycle(q,_test_stop_after='source')
        result=service.publish_identity_anchor_lifecycle(q);before=list(con.iterdump())
        assert service.publish_identity_anchor_lifecycle(q)==result and list(con.iterdump())==before
        # Diagnostic materialization is natively canonical, unlike original
        # public experience text. Its existing payload_contribution stays NFC.
        assert _payload(con,result.source.revision_id)['traj_label']==NFC
    finally:values['qualified'].close()

@pytest.mark.parametrize('stop',[None,'source','pending','expectation','ready'])
def test_native_derived_retry_uses_native_canonical_law(tmp_path,stop):
    values=_database(tmp_path);con=values['connection']
    try:
        service=NativeDerivedMemoryCreationService(con);q=derived_request(values,summary=NFD)
        if stop:
            with pytest.raises(RuntimeError):service.create(q,_test_stop_after=stop)
        result=service.create(q)
        before=list(con.iterdump());assert service.create(q)==result;assert list(con.iterdump())==before
        # Native serialization considers these equivalent; public request identity
        # above deliberately does not. Source payload is never replaced by retry.
        assert service.create(replace(q,summary=NFC))==result and list(con.iterdump())==before
        with pytest.raises(SubstrateIdempotencyConflict):service.create(replace(q,summary='different'))
    finally:values['qualified'].close()
