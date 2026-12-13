"""Accepted explicit reflection commands; storage belongs to the existing client outbox."""
import json

class ReflectionCommands:
    def reflect(self, argument):
        self._ready()
        action,_,arg=argument.strip().partition(" ")
        if not action or action=="help":
            self.emit("/reflect run [focus] | thought | continue [focus] | preview [focus] | select EIDs | run-selected EIDs | inspect | export PATH | retry | cancel | discard")
            return True
        if self.turn is not None and action not in ("inspect","preview","select","export"):
            self.emit("Resolve the ordinary pending turn first.");return False
        agent=self.by_id[self.selected]
        base=dict(workspace_id=self.workspace,agent_id=agent["agent_id"],domain_id=agent["domain"])
        try:
            if action in ('cancel','discard'):
                result=self.transport.post('/agent/reflection',dict(base,action=action))
                if action=='cancel':self.reflection_pending=None;self._save()
                self.emit(json.dumps(result,ensure_ascii=False));return True
            if action in ("inspect","preview","select","export"):
                payload=dict(base,action="inspect" if action in ("inspect","export") else "preview")
                if action=="preview" and arg:payload['focus']=arg
                if action=="select":payload['manual']=[int(x.strip()) for x in arg.split(',')]
                result=self.transport.post('/agent/reflection',payload)
                if action=="export":
                    with open(arg.strip('"'),'x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2)
                    self.emit("Reflection inspection exported.")
                else:self.emit(json.dumps(result,ensure_ascii=False,indent=2))
                return True
            if action=="retry" and self.reflection_pending is None:
                self.emit(json.dumps(self.transport.post('/agent/reflection',dict(base,action='retry')),ensure_ascii=False,indent=2));return True
            if self.reflection_pending is None:
                if action not in ('run','thought','continue','run-selected'):raise ValueError('Unknown reflection command')
                req=dict(base,action='prepare',request_id=str(self.key_factory()),mode='continued_thought' if action=='thought' else 'incubation',continuing=action=='continue')
                if action in ('run','continue') and arg:req['focus']=arg
                if action=='run-selected':req['manual']=[int(x.strip()) for x in arg.split(',')]
                self.reflection_pending=dict(request=req,result=None)
                self._save()
            elif action!='retry':
                self.emit("Use /reflect retry to settle the existing request.");return False
            pending=self.reflection_pending;req=pending['request'];agent=self.by_id[req['agent_id']]
            if pending['result'] is None:
                prepared=self.transport.post('/agent/reflection',req)
                if prepared.get('status')=='completed':
                    self.emit('Private reflection retained.');self.reflection_pending=None;self._save();return True
                try:pending['result']=self.reflection_provider(agent,prepared['system_prompt'],prepared['messages'])
                except BaseException:
                    self.transport.post('/agent/reflection',dict(base,action='cancel'))
                    self.reflection_pending=None
                    self._save()
                    raise
                self._save()
            response=self.transport.post('/agent/reflection',dict(req,action='complete',result=pending['result']))
            self.emit(agent['name']+" · Private reflection retained; content is internal.")
            self.reflection_pending=None
            self._save()
            if response['candidate']['stop_reason']=='length':self.emit("Output limit reached; retained unfinished thought can be continued.")
            return True
        except Exception as error:
            self.emit("Reflection unavailable ("+type(error).__name__+"). Completed work is preserved; /reflect retry resumes an unsettled result.")
            return False


class SoloReflectionCommands(ReflectionCommands):
    def __init__(self,workspace,agent,name,domain,pending,save,transport,provider):
        self.workspace=workspace;self.selected=agent
        self.by_id={agent:dict(agent_id=agent,name=name,domain=domain)}
        self.reflection_pending=pending;self._save=save;self.transport=transport
        self.reflection_provider=provider;self.emit=print;self.turn=None
        import uuid
        self.key_factory=lambda:uuid.uuid4().hex
    def _ready(self):pass
