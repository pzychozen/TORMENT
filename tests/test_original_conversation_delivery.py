"""Original creator + native HTTP. Engineering replies are explicitly fixtures.

Real CPU BGE/Claude execution evidence is separate in FUNCTIONAL_18. These tests
use the existing F17 authorized-owner fixture, never invented character seeds.
"""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import ast
import json
import pickle
import subprocess
import pytest

from test_collective_publication_native_recovery import runtime
from torment_service.substrate.native_public_outcomes import NativeWriteObservation

EVIDENCE = Path(r'C:\TORMENT\diagnostics\FUNCTIONAL_18_ORIGINAL_CONVERSATION_20261212')


@pytest.fixture(scope='session')
def exports(tmp_path_factory):
    out=tmp_path_factory.mktemp('original_creator')
    subprocess.run(['node',str(EVIDENCE/'creator.js'),str(out)],check=True,capture_output=True,text=True)
    return out


def client(exports,mode='hive'):
    ns={'__name__':'generated_engineering_fixture'}
    exec((exports/(mode+'_client.py')).read_text(encoding='utf-8'),ns)
    return ns


def complete(payload,effect='no_change',execution='completed'):
    observation=NativeWriteObservation()
    observation.events=[dict(event='begin',workspace_id=payload['workspace_id'],agent_id=payload['agent_id'],
        scope='private',domain_id=payload.get('domain_id','personal'),native_operation_key='labelled-unit-fixture'),
        dict(event='complete',execution=execution,stored=effect=='new_memory',reinforced=effect=='reinforcement',
             eid=None if effect=='no_change' else 2)]
    return dict(memory_outcome=observation.as_dict())


@pytest.mark.parametrize('mode',['solo','hive'])
@pytest.mark.parametrize('effect',['new_memory','reinforcement','no_change'])
@pytest.mark.parametrize('execution',['completed','replayed','recovered_prepared'])
def test_completed_effects(exports,mode,effect,execution):
    ns=client(exports,mode);p=dict(workspace_id='w',agent_id='a',domain_id='d')
    assert ns['completed_memory_effect'](complete(p,effect,execution),p)==effect


@pytest.mark.parametrize('field,value',[('workspace_id','foreign'),('agent_id','builder'),('domain_id','foreign'),
    ('scope','shared'),('receipt_stage','PREPARED'),('status','uncertain'),('execution','invented'),
    ('original_effect','unknown'),('eid',2)])
def test_unconfirmed_and_foreign_outcomes(exports,field,value):
    ns=client(exports);p=dict(workspace_id='w',agent_id='researcher',domain_id='research')
    result=complete(p);result['memory_outcome'][field]=value
    assert ns['completed_memory_effect'](result,p) is None


@pytest.mark.parametrize('failure',[{},dict(stored=True),dict(stored=False),ConnectionError('lost reply')])
def test_generated_broadcast_preserves_exact_pending(exports,failure):
    ns=client(exports);ns['CONFIG']['mode']='broadcast';writes=[];calls=[];queries=[]
    class Transport:
        def post(self,path,payload,key=None):
            if path.endswith('/query'):queries.append(payload);return {'hits':[]}
            assert path=='/agent/chat/exchange';writes.append((deepcopy(payload),key))
            if len(writes)==1:
                if isinstance(failure,Exception):raise failure
                return failure
            return complete(payload,'no_change' if payload['agent_id']=='researcher' else 'reinforcement')
    c=ns['HiveClient'](transport=Transport(),provider=lambda a,s,m:calls.append(a['agent_id']) or 'Declared fixture reply.',emit=lambda _:None)
    assert not c.submit('Declared engineering message.')
    assert c.progress()==[('researcher','PENDING_WRITE'),('builder','NOT_ATTEMPTED')]
    assert not c.submit('Must not replace pending original')
    assert c.retry() and writes[0]==writes[1] and calls==['researcher','builder'] and len(queries)==2
    assert c.progress()==[('researcher','COMPLETE'),('builder','COMPLETE')]


def test_preserved_summary_prompts_provider_and_config(exports):
    def tree(path,names,*,current=False):
        module=ast.parse(path.read_text(encoding='utf-8'))
        if current:
            # FUNCTIONAL-21 adds only these exact optional delivery branches.
            # Validate their syntax, then retain the complete original comparison.
            by_name={n.name:n for n in module.body if isinstance(n,ast.FunctionDef)}
            if 'build_summary' in names:
                fn=by_name['build_summary']
                expected=ast.parse('if PAIRED_MEMORY_SUMMARIES:return build_paired_summary(user_msg,reply,CHARACTER_NAME)').body[0]
                assert ast.dump(fn.body[0])==ast.dump(expected)
                fn.body.pop(0)
            if 'format_memories' in names:
                # F22 carries the existing thought provenance into the Solo
                # formatter. Assert that exact data-only branch; all ordinary
                # formatting below still matches the historical implementation.
                fn=by_name['format_memories']
                loop=next(n for n in fn.body if isinstance(n,ast.For))
                expected=ast.parse("if 'character_thought' in h:\n    summary='character_thought source='+json.dumps(h['character_thought'],ensure_ascii=False)+' text='+json.dumps(summary,ensure_ascii=False)").body[0]
                assert ast.dump(loop.body[1])==ast.dump(expected)
                loop.body.pop(1)
            if 'system_prompt' in names:
                fn=by_name['system_prompt']
                expected=ast.parse("appendix=render_archive(query.get('archive_context'))\nif appendix:parts.append(appendix)\nreturn (chr(10)*2).join(parts)").body
                assert [ast.dump(n) for n in fn.body[-3:]]==[ast.dump(n) for n in expected]
                fn.body[-3:]=ast.parse("return '\\n\\n'.join(parts)").body
        return {n.name:ast.dump(n,include_attributes=False) for n in module.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names}
    for mode,names in [('solo',['build_summary','format_memories','format_character_context','format_drift_note']),
                       ('hive',['call_provider','provider_text','system_prompt'])]:
        assert tree(exports/(mode+'_client.py'),names,current=True)==tree(EVIDENCE/'before_final'/(mode+'_client.py'),names)
        current=json.loads((exports/(mode+'_request.json')).read_text())
        # FUNCTIONAL-20 adds exactly the explicit default-ON motif declaration.
        # Every authored field, policy and numerical setting remains identical.
        assert current.pop('motif_memory_enabled') is True
        assert current==json.loads((EVIDENCE/'before_final'/(mode+'_request.json')).read_text())
    ns=client(exports,'solo');writes=[]
    class Reply:
        def raise_for_status(self):pass
        def json(self):return complete(writes[-1][1]['json'])
    old=ns['requests'].post
    try:
        ns['requests'].post=lambda *a,**kw:writes.append((a,kw)) or Reply()
        u='Opening. '+'u'*400+' user e\u0301 tail';r='Answer. '+'r'*700+' reply e\u0301 tail';summary=ns['build_summary'](u,r)
        result=ns['t_ingest'](u,r,summary,3,idempotency_key='exact-key')
        p=writes[0][1]['json'];assert p['user_text']==u and p['assistant_text']==r and p['supplied_summary']==summary
        assert 'tail' not in summary and result['memory_outcome']['original_effect']=='no_change'
    finally:ns['requests'].post=old


def test_executor_existing_numerical_and_recovery_flow_unchanged():
    """Qualify exact persistence hooks, then compare the entire original flow."""
    root=Path(__file__).parents[1]
    rel='torment_service/substrate/native_public_ingest_executor.py'
    before=ast.parse((EVIDENCE/'before/T'/rel).read_text(encoding='utf-8'))
    after=ast.parse((root/rel).read_text(encoding='utf-8'))
    old=next(n for n in ast.walk(before) if isinstance(n,ast.FunctionDef) and n.name=='execute')
    new=next(n for n in ast.walk(after) if isinstance(n,ast.FunctionDef) and n.name=='_execute_observed')
    # FUNCTIONAL-19 deliberately adds operation-bound persistence at these
    # exact interfaces. Match their complete syntax and multiplicity; do not
    # broadly ignore new branches, calls or arbitrary continuation code.
    authorized = {
        "preflight=getattr(self,'_continuation_preflight',None)": (None, 1),
        "if preflight is not None:preflight(request)": (None, 1),
        "factory=getattr(self,'_continuation_carrier_factory',None)": (None, 1),
        "continuation=None if factory is None else factory(reservation,prepared,request)": (None, 1),
        "prepared=self._receipts.write_prepared(reservation,prepared,continuation=continuation)":
            ("prepared=self._receipts.write_prepared(reservation,prepared)", 1),
        "callback=getattr(self,'_continuation_completed',None)": (None, 2),
        "if callback is not None:callback(request)": (None, 2),
    }
    replacements={ast.dump(ast.parse(code).body[0],include_attributes=False):
        (None if replacement is None else ast.parse(replacement).body[0],count)
        for code,(replacement,count) in authorized.items()}
    seen={key:0 for key in replacements}
    class ExactPersistenceHooks(ast.NodeTransformer):
        def visit(self,n):
            key=ast.dump(n,include_attributes=False)
            if key in replacements:
                seen[key]+=1
                return deepcopy(replacements[key][0])
            return super().visit(n)
    new=ExactPersistenceHooks().visit(new)
    assert seen=={key:count for key,(_,count) in replacements.items()}
    class RemoveAdditions(ast.NodeTransformer):
        def visit_Expr(self,n):
            if isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Name) and n.value.func.id=='observe_native_write':return None
            return self.generic_visit(n)
        def visit_Call(self,n):
            if isinstance(n.func,ast.Attribute) and n.func.attr=='reserve':n.keywords=[k for k in n.keywords if k.arg!='source']
            return self.generic_visit(n)
    new=RemoveAdditions().visit(new);new.name='execute'
    assert ast.dump(new,include_attributes=False)==ast.dump(old,include_attributes=False)


def test_historical_receipt_does_not_acquire_invented_source(runtime):
    from torment_service.public_mutation_identity import derive_native_operation_key,normalize_public_mutation_key
    from torment_service.substrate.native_public_ingest_executor import NativePublicIngestRequest,_fingerprint
    from torment_service.substrate.native_public_mutation_receipts import _key,PublicMutationReceiptError,_validate_source
    _,rt,_=runtime
    req=NativePublicIngestRequest(workspace_id='repair_hive',agent_id='researcher',scope='private',
        domain_id='research',text='The original receipt did not retain this text.',public_mutation_key='older-e\u0301',step=1,
        tri_mod={'write_mult':3.0})
    key=derive_native_operation_key(operation='ingest',workspace_id=req.workspace_id,agent_id=req.agent_id,
        key=normalize_public_mutation_key(req.public_mutation_key))
    receipts=rt._executor._receipts
    # Established old reservation API: no source member. Neither this call nor
    # a later retry edits its original fingerprint, bytes or digest.
    prior=receipts.reserve(workspace_id=req.workspace_id,agent_id=req.agent_id,operation='ingest',
        native_operation_key=key,public_request_fingerprint=_fingerprint(req,version='v2'),
        general_proposal_recovery=True,collective_publication_recovery=True)
    before=receipts._read(req.workspace_id,req.agent_id,_key('RESERVED',key))
    first=rt._executor.execute(req);assert first['stored'] is False
    assert rt._executor.execute(req)==first
    after=receipts.lookup_reservation(workspace_id=req.workspace_id,agent_id=req.agent_id,native_operation_key=key)
    assert 'source' not in after.payload and after.digest==prior.digest
    assert receipts._read(req.workspace_id,req.agent_id,_key('RESERVED',key))==before
    wrong=dict(prior.payload,source=dict(schema='NORNWEAVE_PUBLIC_WRITE_SOURCE_V1',write_id='foreign-key',text=req.text))
    with pytest.raises(PublicMutationReceiptError,match='source identity'):_validate_source(wrong)


def test_native_http_conversation_replay_recovery_and_owners(runtime,exports,monkeypatch,tmp_path):
    from fastapi.testclient import TestClient
    from torment_service import app as service,conversation
    from torment_service.public_runtime import create_public_runtime,close_public_runtime
    from torment_service.substrate.native_public_mutation_receipts import _key,_decode_prepared
    from torment_service.conversation_exchange import parse_exchange,ATTRIBUTION_KEY
    root,rt,config=runtime
    # Real original native service routes; only the runtime binding is supplied
    # from the qualified engineering fixture instead of a listening socket.
    class Binding:
        def runtime(self):return rt
        def close(self):pass  # fixture owns close/reopen
        def __getattr__(self,name):return getattr(rt,name)
    monkeypatch.setattr(service,'fabric',Binding())
    original=conversation.ExchangeRuntime.ingest
    def boundary(self,*a,**kw):
        if self.req.agent_id=='researcher':kw['tri_mod']={'write_mult':3.0}
        return original(self,*a,**kw)
    monkeypatch.setattr(conversation.ExchangeRuntime,'ingest',boundary)
    ns=client(exports);evidence=[];writes=[];calls=[];lost=[True]
    def states():return pickle.dumps((rt.cognition_fabric.agent_states,rt.cognition_fabric._kernel_contexts),protocol=5)
    def source(payload,result):
        outcome=result['memory_outcome'];receipts=rt._executor._receipts
        reservation=receipts.lookup_reservation(workspace_id=payload['workspace_id'],agent_id=payload['agent_id'],native_operation_key=outcome['native_operation_key'])
        prepared=_decode_prepared(receipts._read(payload['workspace_id'],payload['agent_id'],_key('PREPARED',reservation.native_operation_key)),reservation)
        decoded=parse_exchange(reservation.payload['source']['text'],dict(prepared.flexible_payload)[ATTRIBUTION_KEY])
        assert decoded==dict(user_text=payload['user_text'],assistant_text=payload['assistant_text'],character_name=ns['CONFIG']['agents'][0 if payload['agent_id']=='researcher' else 1]['name'])
        assert prepared.agent_id==payload['agent_id'] and prepared.domain_id==payload['domain_id']
        return dict(source=reservation.payload['source'],prepared_summary=prepared.summary,attribution=dict(prepared.flexible_payload)[ATTRIBUTION_KEY])
    with TestClient(service.app) as http:
        class Bridge:
            def post(self,path,payload,key=None):
                r=http.post(path,json=payload,headers={'Idempotency-Key':key} if key else {});assert r.status_code==200,r.text
                value=r.json()
                if path.endswith('/exchange'):
                    writes.append((deepcopy(payload),key));evidence.append(dict(result=value,source=source(payload,value)))
                    if lost[0]:lost[0]=False;raise ConnectionError('completed response lost')
                return value
        c=ns['HiveClient'](transport=Bridge(),provider=lambda a,s,m:calls.append(a['agent_id']) or 'Declared fixture reply with cafe\u0301 and a literal "User said:".',emit=print)
        assert not c.submit('A copper detector. '+('Extra sentence. '*25)+'final user cafe\u0301')
        assert evidence[0]['result']['memory_outcome']['original_effect']=='no_change';saved=states()
        assert not c.switch('builder') and c.retry() and states()==saved and calls==['researcher']
        assert writes[0]==writes[1] and evidence[-1]['result']['memory_outcome']['execution']=='replayed'
        p,k=writes[0];r=http.post('/agent/chat/exchange',json=dict(p,user_text='changed'),headers={'Idempotency-Key':k})
        assert r.status_code==409 and states()==saved
        assert c.switch('builder') and c.submit('The distinctive blue telescope detects the signal.')
        assert c.last_turn['agents'][0]['memory_effect']=='new_memory'
        assert c.submit('The distinctive blue telescope detects the signal.')
        assert c.last_turn['agents'][0]['memory_effect']=='reinforcement'
        c.mode='broadcast';assert c.submit('A violet lamp lights the optical bench.')
        assert c.progress()==[('researcher','COMPLETE'),('builder','COMPLETE')]
        r=http.post('/agent/chat/exchange',json=dict(p,character_name='Builder'),headers={'Idempotency-Key':'forged-name'})
        assert r.status_code==422
        r=http.post('/agent/chat/exchange',json=dict(p,domain_id='engineering'),headers={'Idempotency-Key':'wrong-domain'})
        assert r.status_code>=400
        # A new typed exchange stops at PREPARED; exact retry finishes without
        # cognition. The original kernel's process-local limitations stay intact.
        execute=rt._executor.execute
        with monkeypatch.context() as m:
            m.setattr(rt._executor,'execute',lambda request,**kw:execute(request,_test_interrupt_after='PREPARED',**kw))
            r=http.post('/agent/chat/exchange',json=p,headers={'Idempotency-Key':'prepared-new'})
            assert r.status_code>=400
        saved=states()
        with monkeypatch.context() as m:
            m.setattr(rt._executor,'_prepare',lambda *a,**kw:pytest.fail('Repeated prepared cognition'))
            r=http.post('/agent/chat/exchange',json=p,headers={'Idempotency-Key':'prepared-new'})
            assert r.status_code==200,r.text
            assert r.json()['memory_outcome']['execution']=='recovered_prepared' and states()==saved
            evidence.append(dict(result=r.json(),source=source(p,r.json())))
    # Reopen the real native core, replay creation/reinforcement/NO_WRITE. No
    # claim of exact original-kernel numerical continuation after process loss.
    close_public_runtime(root);rt=create_public_runtime(root,config)
    with TestClient(service.app) as http,monkeypatch.context() as m:
        m.setattr(rt._executor,'_prepare',lambda *a,**kw:pytest.fail('Restart replay repeated cognition'))
        for payload,key in (writes[0],writes[2],writes[3]):
            r=http.post('/agent/chat/exchange',json=payload,headers={'Idempotency-Key':key})
            assert r.status_code==200,r.text
            assert r.json()['memory_outcome']['execution']=='replayed'
            evidence.append(dict(result=r.json(),source=source(payload,r.json())))
    (tmp_path/'APPLICATION_EVIDENCE.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
