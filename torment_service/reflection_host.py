"""Per-owner Hive adapter for the existing reflection session and native outbox.

Provider execution stays in the generated client. Preparation is read-only;
completed results use the existing thought channel, not a parallel memory store.
"""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import time

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict


class ReflectionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    workspace_id: str
    agent_id: str
    domain_id: str
    action: str
    request_id: str | None = None
    mode: str = 'incubation'
    focus: str | None = None
    manual: list[int] | None = None
    continuing: bool = False
    result: dict | None = None


class ReflectionClient:
    def __init__(self, runtime, config):
        self.runtime, self.config = runtime, config
        from torment_service.request_context import RequestContext
        self.request_context = RequestContext(client_id='native-hive-reflection',trust_tier=.6,
            workspace_id=config['workspace'],agent_id=config['agent'])

    def context(self):
        from .reflection_adapter import character_context
        from .reflection_measurement import saved_character_measurement
        from .reflection_adapter import verify_live_namespace
        c=self.config;self.request_context.require_trust('query')
        value=character_context(self.runtime,c)
        value['experience_measurement']=saved_character_measurement(self.runtime,c)
        verify_live_namespace(self.runtime,'hive-reflection-context')
        return dict(ok=True,allowed=True,operation='character_context',result=value,
            experience_mode=c['experience_mode'],home_instance_id=c['home_instance_id'],
            workspace_id=c['workspace'],agent_id=c['agent'])

    def submit_reflection(self,text,step,reflection,*,idempotency_key):
        from .reflection_host import ThoughtRuntime
        from .reflection_memory import unpack
        from torment_service.spine import SpineRequest,submit_task
        from torment_service.substrate.native_public_outcomes import capture_native_write
        c=self.config;unpack(reflection,c,text)
        proxy=ThoughtRuntime(self.runtime,c,reflection,text)
        req=SpineRequest(workspace_id=c['workspace'],agent_id=c['agent'],operation='ingest',mode='fast',
            payload=dict(text=text,step=step,scope='private',domain_id=c['private_domain']),idempotency_key=idempotency_key)
        with capture_native_write() as observed:
            response=submit_task(req,proxy,self.request_context).to_dict()
        response.update(home_instance_id=c['home_instance_id'],workspace_id=c['workspace'],agent_id=c['agent'],
            memory_outcome=observed.as_dict())
        return response


class OwnerSession:
    from .reflection_submission import Submission
    _submit_pending=Submission._submit_pending
    recover_pending=Submission.recover_pending

    def __init__(self,runtime,config):
        from .reflection_state import ChatState
        from .reflection import ReflectionSession
        self.config=config;self.client=ReflectionClient(runtime,config)
        Path(config['home']).mkdir(parents=True,exist_ok=True)
        self.state=ChatState(config).__enter__()
        self.baseline_reader=lambda rt,cfg: host_step(rt,cfg)
        self.max_output_tokens=1024  # unchanged generated Hive Claude allowance
        self.last_completed_turn=None
        self._reflection=ReflectionSession(self)
        self.prepared=None

    def _record(self,event,value):
        pass  # immutable response/evidence is retained by the native occurrence

    def close(self):
        self.state.__exit__(None,None,None)

    def latest_conversation(self):
        """Exact retained conversation; never invent its lost query snapshot."""
        from .conversation_exchange import parse_exchange,ATTRIBUTION_KEY
        from .reflection_records import completed_records
        from .conversation_recall import fetch_eligible_original
        c=self.config
        for reservation,prepared,completed in reversed(completed_records(self.client.runtime,c)):
            source=reservation.payload.get('source')
            if source is None or prepared.scope!='private' or prepared.domain_id!=c['private_domain']:
                continue
            eid=completed.get('eid') if completed.get('stored') or completed.get('reinforced') else None
            if type(eid) is not int:continue
            decoded=parse_exchange(source['text'],prepared.flexible_payload.get(ATTRIBUTION_KEY),character_name=c['character_name'])
            if decoded is None:continue
            scope=dict(home_instance_id=c['home_instance_id'],workspace_id=c['workspace'],agent_id=c['agent'],scope='private',domain_id=c['private_domain'],eid=eid)
            if fetch_eligible_original(self.client.runtime,c,dict(scope,text=source['text'])) is None:continue
            return dict(user_text=decoded['user_text'],assistant_text=decoded['assistant_text'],
                original_occurrence=dict(**scope,write_id=source['write_id'],original_text=source['text']),
                handoff=dict(records=[dict(source=scope,text=source['text'])]),
                evidence_basis='Retained typed exchange; prior query context is not reconstructed.')
        raise ValueError('Complete and retain an ordinary typed conversation first')



class HiveReflection:
    def __init__(self,runtime,configs):
        self.runtime=runtime;self.configs={(c['workspace'],c['agent']):c for c in configs};self.sessions={}
        try:
            for key,c in self.configs.items():
                if any(c['reflection_options'].values()) or (Path(c['home'])/'chat/state.json').exists():
                    with self.access(c):
                        session=OwnerSession(runtime,c);self.sessions[key]=session
                        outcome=session.recover_pending()
                        if outcome and outcome['status']!='completed':
                            raise RuntimeError('Hive thought retention remains pending; no new service')
        except BaseException:self.close();raise

    def access(self,c):
        from contextlib import contextmanager
        @contextmanager
        def held():
            with self.runtime._numerical_continuity.access(c['workspace'],c['agent']):yield
        return held()

    def close(self):
        for s in self.sessions.values():s.close()
        self.sessions.clear()

    def ensure_ordinary(self,c):
        session=self.sessions.get((c['workspace'],c['agent']))
        if session and (session.prepared is not None or session.state.pending is not None):
            raise HTTPException(409,'Finish/retry or cancel this owner\'s pending reflection before another ordinary write')

    def handle(self,req,ctx):
        from .reflection_privacy import candidate_status,thread_status,source_status
        from .reflection_memory import occurrences,unpack
        c=self.configs.get((req.workspace_id,req.agent_id))
        if c is None or req.domain_id!=c['private_domain']:raise HTTPException(403,'Reflection owner/domain differs')
        if req.action not in ('prepare','complete','retry','cancel','discard','inspect','preview'):raise HTTPException(422,'Unknown reflection action')
        ctx.require_trust('query' if req.action in ('inspect','preview') else 'ingest')
        with self.access(c):
            session=self.sessions.get((c['workspace'],c['agent']))
            if session is None:
                if req.action=='inspect':return dict(status='disabled',thread=None)
                raise HTTPException(409,'Both reflection capabilities are disabled')
            session.client.request_context=ctx
            r=session._reflection
            if req.action=='inspect':return dict(thread=thread_status(r.inspect()),pending=session.state.pending is not None,prepared_id=None if session.prepared is None else session.prepared['candidate_id'])
            if req.action=='preview':return source_status(r.preview(manual=req.manual,focus=req.focus))
            if req.action=='retry':
                outcome=session.recover_pending()
                return dict(outcome={k:outcome[k] for k in ('status','original_effect','eid','notice') if outcome and k in outcome},thread=thread_status(r.inspect()))
            if req.action=='cancel':
                if session.state.pending is not None:raise HTTPException(409,'Durably prepared thought must be recovered')
                session.prepared=None
                return dict(status='cancelled_unsaved_request')
            if req.action=='discard':
                self.ensure_ordinary(c)
                r.discard()
                return dict(status='working_thread_deselected',native_memory_unchanged=True)
            if not req.request_id or len(req.request_id)>128:raise HTTPException(422,'An exact reflection request identity is required')
            # Completed-response retries are resolved from authoritative receipts,
            # including after restart. No content-based deduplication.
            completed=next((v['candidate'] for v in occurrences(session.client) if v['candidate']['candidate_id']==req.request_id),None)
            if completed is not None:
                if req.action=='prepare' and completed.get('request_signature')!=dict(mode=req.mode,focus=req.focus,manual=req.manual,continuing=req.continuing):
                    raise HTTPException(409,'Changed request under completed reflection identity')
                if req.action=='complete' and completed['raw_response']!=req.result:raise HTTPException(409,'Changed result under completed reflection identity')
                return dict(status='completed',candidate=candidate_status(completed),replayed=True)
            pending=session.state.pending
            if pending is not None:
                existing=unpack(pending['reflection'],c)['candidate']
                if req.action!='complete' or existing['candidate_id']!=req.request_id or existing['raw_response']!=req.result:
                    raise HTTPException(409,'Resolve the original pending thought')
                outcome=session.recover_pending()
                if outcome['status']!='completed':raise HTTPException(503,'Thought retained in outbox; retry original result')
                return dict(status='completed',candidate=candidate_status(r.inspect()['candidates'][-1]),replayed=True)
            if req.action=='prepare':
                signature=dict(mode=req.mode,focus=req.focus,manual=req.manual,continuing=req.continuing)
                if session.prepared is not None:
                    p=session.prepared
                    if p['candidate_id']!=req.request_id or p['signature']!=signature:raise HTTPException(409,'Another reflection is prepared for this owner')
                else:
                    if req.mode=='continued_thought' and not req.continuing:session.last_completed_turn=session.latest_conversation()
                    p=r.prepare(req.mode,focus=req.focus,manual=req.manual,continuing=req.continuing)
                    p.update(candidate_id=req.request_id,signature=signature,prepared_at=time.perf_counter())
                    session.prepared=p
                return dict(status='prepared',request_id=p['candidate_id'],system_prompt=p['system_prompt'],messages=p['messages'],max_tokens=session.max_output_tokens)
            p=session.prepared
            if p is None or p['candidate_id']!=req.request_id:raise HTTPException(409,'Preparation unavailable; no result or source is invented')
            result=r.finish(p,req.result,generation_seconds=time.perf_counter()-p['prepared_at'])
            session.prepared=None
            if result['status']=='retention_pending':raise HTTPException(503,'Thought retained in outbox; retry original result')
            return dict(status='completed',candidate=candidate_status(result),replayed=False)



def host_step(runtime,cfg):
    state=runtime._numerical_continuity.states[cfg['agent']]
    return 0 if state is None else state['host_step']


class ThoughtRuntime:
    """Exact accepted thought admission metadata, bound to the original owner."""
    def __init__(self,runtime,config,reflection,text):
        self.runtime,self.config,self.reflection,self.text=runtime,config,reflection,text
    def __getattr__(self,name):return getattr(self.runtime,name)
    def ingest(self,workspace_id,agent_id,text,**kwargs):
        from .reflection_memory import ingest_arguments
        c=self.config
        if ((workspace_id,agent_id,text)!=(c['workspace'],c['agent'],self.text)
            or kwargs.get('scope')!='private' or kwargs.get('domain_id')!=c['private_domain']
            or any(kwargs.get(k) is not None for k in ('provenance','extra_payload','supplied_summary'))):
            raise ValueError('Reflection differs from its host-bound occurrence')
        kwargs.update(ingest_arguments(self.reflection,c,text,kwargs.get('step',0)))
        return self.runtime.ingest(workspace_id,agent_id,text,**kwargs)


def install(runtime):
    from dataclasses import asdict
    from .reflection_options import configured
    from .fabric import _agent_dir
    choices=configured();continuity=vars(runtime).get('_numerical_continuity')
    if not runtime.native_mode or continuity is None:
        if any(choices.values()):raise RuntimeError('Reflection requires the original native numerical host')
        return None
    configs=[]
    for agent in continuity.agents:
        workspace=continuity.workspace
        with continuity.access(workspace,agent):
            identity=runtime.create_agent(workspace,agent)
            authored=runtime.native_owner._genesis_completion.expanded_intent.initial_agent(agent)['character']
            domain=runtime._private_motif_domain(workspace,agent)
            if domain is None:domain=runtime.get_workspace(workspace).domains[0]
            config=dict(home=str(Path(_agent_dir(runtime.data_dir,workspace,agent))),
                home_instance_id=str(runtime.native_owner.authority_facts.core_id),workspace=workspace,
                agent=agent,private_domain=domain,character_name=identity.seed.get('character_name') or agent,
                character_enabled=bool(runtime.cognition_fabric._character_enable) and authored['mode']=='ENABLED',experience_mode='adaptive',
                creator_hive=True,reflection_options=dict(choices),authored_definition=deepcopy(authored.get('definition')))
            configs.append(config)
    manager=HiveReflection(runtime,configs);runtime._individual_reflection=manager
    return manager


def handle(req,request,*,service):
    from .auth import get_request_context
    ctx=get_request_context(request,workspace_id=req.workspace_id,agent_id=req.agent_id)
    runtime=service.fabric.runtime();manager=vars(runtime).get('_individual_reflection')
    if manager is None:raise HTTPException(409,'Native individual reflection is unavailable')
    try:return manager.handle(req,ctx)
    except (ValueError,RuntimeError) as error:
        raise HTTPException(409,'Reflection unavailable ('+type(error).__name__+'); exact pending result is preserved') from error
