"""Replaceable Hive client working state, never native retrieval evidence.

The generated client embeds this standalone module. The byte-lock and staged
fsync/replace protocol follow chat_state.py; a Solo pending exchange cannot
represent a partially completed multi-owner broadcast. No memory is admitted here.
"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import stat


class ChatStateError(RuntimeError):
    """No content-bearing details should cross the operator error boundary."""


class ChatAlreadyOpen(ChatStateError):
    pass


def _reject_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        raise ChatStateError("Chat state cannot use links or reparse points")


def _lock(handle):
    handle.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(handle):
    handle.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class HiveClientState:
    schema = 'torment.hive-client-session/1'

    def __init__(self, directory, binding, initial):
        self.binding = deepcopy(binding)
        if directory == 'auto':
            root = Path(os.environ.get('LOCALAPPDATA') or os.environ.get('XDG_STATE_HOME') or Path.home()/'.local/state')
            scope = {k:binding[k] for k in ('home_instance_id','workspace_id','mode','client_owner')}
            key = hashlib.sha256(json.dumps(scope,sort_keys=True).encode()).hexdigest()
            directory = root/'TORMENT'/'conversation_clients'/key
        self.directory = Path(directory).absolute()
        self.path = self.directory/'state.json'
        self.staging = self.directory/'state.json.pending'
        self.handle = None
        self.failed = False
        _reject_link(self.directory)
        self.directory.mkdir(parents=True,exist_ok=True)
        lock = self.directory/'session.lock';_reject_link(lock)
        handle = lock.open('a+b',buffering=0)
        try:
            if os.fstat(handle.fileno()).st_size == 0:
                handle.write(b'\0');os.fsync(handle.fileno())
            try:_lock(handle)
            except OSError:raise ChatAlreadyOpen('Another client is using this session checkpoint') from None
            self.handle = handle
            _reject_link(self.path);_reject_link(self.staging)
            if self.path.exists():
                value=json.loads(self.path.read_text(encoding='utf-8'))
                if value.get('schema')!=self.schema or value.get('binding')!=self.binding:
                    raise ChatStateError('Client checkpoint belongs to another home, owner or configuration')
                self.validate(value['session']);self.session=value['session']
            else:self.session=deepcopy(initial);self.validate(self.session)
            # Only a published state.json owns progress; staging cannot authorize it.
            if self.staging.exists():self.staging.unlink()
        except BaseException:
            if self.handle is not None:_unlock(handle);self.handle=None
            handle.close();raise

    def validate(self,s):
        agents={a['agent_id']:a for a in self.binding['config']['agents']}
        if (not isinstance(s,dict) or set(s)!={'selected','step','history','turn','reflection_pending'}
                or s['selected'] not in agents or type(s['step']) is not int or s['step']<0
                or set(s['history'])!=set(agents)):
            raise ChatStateError('Invalid client session')
        for messages in s['history'].values():
            if not isinstance(messages,list) or any(not isinstance(m,dict) or set(m)!={'role','content'}
                    or m['role'] not in ('user','assistant') or not isinstance(m['content'],str) for m in messages):
                raise ChatStateError('Invalid client working dialogue')
        turn=s['turn']
        if turn is not None:
            expected=list(agents) if self.binding['mode']=='broadcast' else [s['selected']]
            if (not isinstance(turn,dict) or turn.get('step')!=s['step'] or not isinstance(turn.get('text'),str)
                    or [e.get('agent_id') for e in turn.get('agents',[])]!=expected):
                raise ChatStateError('Invalid client turn ownership or ordering')
            unfinished=False
            for entry in turn['agents']:
                state=entry.get('state')
                if state not in ('COMPLETE','PENDING_WRITE','NOT_ATTEMPTED') or (unfinished and state=='COMPLETE'):
                    raise ChatStateError('Invalid client turn progression')
                if state=='PENDING_WRITE':
                    if unfinished:raise ChatStateError('Multiple pending broadcast recipients')
                    p=entry['pending'];payload=json.loads(p['payload_json']);a=agents[entry['agent_id']]
                    if (p['agent_id']!=a['agent_id'] or p['domain_id']!=a['domain']
                            or payload['agent_id']!=a['agent_id'] or payload['domain_id']!=a['domain']
                            or payload['workspace_id']!=self.binding['workspace_id'] or payload['step']!=turn['step']
                            or payload.get('user_text')!=turn['text'] or payload.get('assistant_text')!=p['reply']
                            or p.get('path')!='/agent/chat/exchange' or not isinstance(p.get('key'),str) or not p['key']
                            or type(entry.get('delivered')) is not bool):
                        raise ChatStateError('Pending exchange differs from its original owner or source')
                if state!='COMPLETE':unfinished=True
        reflection=s['reflection_pending']
        if reflection is not None:
            req=reflection['request'];a=agents.get(req.get('agent_id'))
            if (a is None or req.get('workspace_id')!=self.binding['workspace_id'] or req.get('domain_id')!=a['domain']
                    or req.get('agent_id')!=s['selected'] or not req.get('request_id')):
                raise ChatStateError('Pending reflection differs from its owner')

    def save(self,session):
        if self.handle is None or self.failed:raise ChatStateError('Client checkpoint is closed or requires reopening')
        self.validate(session)
        value=dict(schema=self.schema,binding=self.binding,session=session)
        raw=(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2)+'\n').encode('utf-8')
        try:
            with self.staging.open('wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
            os.replace(self.staging,self.path)
        except BaseException:
            # No further provider/write side effects after uncertain local publication.
            self.failed=True;raise
        finally:
            if self.staging.exists():self.staging.unlink()
        self.session=deepcopy(session)

    def close(self):
        handle,self.handle=self.handle,None
        if handle is not None:
            try:_unlock(handle)
            finally:handle.close()


class SoloClientState(HiveClientState):
    schema='torment.solo-client-session/1'
    def validate(self,s):
        if (not isinstance(s,dict) or set(s) not in ({'step','conversation','pending','delivered'},{'step','conversation','pending','delivered','reflection_pending'})
            or type(s['step']) is not int or s['step']<0 or type(s['delivered']) is not bool
            or not isinstance(s['conversation'],list)
            or any(not isinstance(m,dict) or set(m)!={'role','content'} or m['role'] not in ('user','assistant')
                or not isinstance(m['content'],str) for m in s['conversation'])):
            raise ChatStateError('Invalid Solo working session')
        p=s['pending']
        if p is not None:
            if (set(p)!={'user_text','assistant_text','summary','step','idempotency_key'}
                or p['step']!=s['step'] or any(not isinstance(p[k],str) or not p[k] for k in ('user_text','assistant_text','summary','idempotency_key'))):
                raise ChatStateError('Pending Solo exchange differs')

        reflection=s.get('reflection_pending')
        if reflection is not None:
            req=reflection['request']
            if (req.get('workspace_id')!=self.binding['workspace_id']
                    or req.get('agent_id')!=self.binding['config']['agent']
                    or not req.get('request_id') or not req.get('domain_id')):
                raise ChatStateError('Pending Solo reflection differs from its owner')
