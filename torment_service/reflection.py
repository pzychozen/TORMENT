"""Optional explicit Solo reflection with native thought retention/continuity."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import uuid

from . import reflection_sources


def _now():
    return datetime.now(timezone.utc).isoformat()


def _validate_result(result):
    if (not isinstance(result, dict) or not isinstance(result.get('text'), str)
            or not result['text'].strip() or result.get('stop_reason') not in ('stop', 'length')):
        raise ValueError("Invalid reflection response")


class ReflectionSession:
    def __init__(self, chat):
        self.chat = chat
        self.thread = None
        self.previous_threads = []
        self._loaded = False

    def _restore(self):
        if self._loaded:
            return
        from .reflection_memory import occurrences
        threads = {}
        for value in occurrences(self.chat.client):
            c = value['candidate']
            thread = threads.setdefault(c['thread_id'], dict(thread_id=c['thread_id'],
                mode=value['mode'], started_at=value['started_at'], candidates=[],
                originating_turn=value['originating_turn']))
            previous = thread['candidates'][-1] if thread['candidates'] else None
            if (c['ordinal'] != len(thread['candidates']) + 1 or c['previous_candidate_id'] !=
                    (previous['candidate_id'] if previous else None)):
                raise ValueError('Reflection continuation chain is incomplete')
            thread['candidates'].append(c)
            thread.update(evidence=deepcopy(c['evidence']), focus=value['focus'])
        if threads:
            self.previous_threads = list(threads.values())[:-1]
            self.thread = list(threads.values())[-1]
        self._loaded = True

    def inspect(self):
        self._restore()
        return dict(deepcopy(self.thread), previous_threads=deepcopy(self.previous_threads)) if self.thread else dict(status='no_reflection_thread')

    def discard(self):
        self.thread = None
        self.previous_threads = []
        self._loaded = True  # deselect, never erase durable thought occurrences

    def preview(self, *, manual=None, focus=None):
        return reflection_sources.collect(self.chat.client, manual=manual, focus=focus)

    def prepare(self, mode='incubation', *, focus=None, manual=None, continuing=False):
        """Prepare one owner-bound increment; the provider may be client-side."""
        from .reflection_adapter import render_chat_prompt
        from .reflection_adapter import verify_live_namespace
        from .reflection_options import for_chat
        self._restore()
        if self.chat.state is not None and self.chat.state.pending is not None:
            raise ValueError("Resolve the pending ordinary exchange before reflection")
        if continuing:
            if self.thread is None:
                raise ValueError("Start a reflection thread first")
            working = deepcopy(self.thread)
            mode = working['mode']
            focus = working['focus'] if focus is None else focus
            manual = [r['source']['eid'] for r in working['evidence']['records']]
        else:
            if mode not in ('incubation', 'continued_thought'):
                raise ValueError("Unknown reflection mode")
            working = dict(thread_id=uuid.uuid4().hex, mode=mode, started_at=_now(),
                           candidates=[], originating_turn=None)
            if mode == 'continued_thought':
                turn = self.chat.last_completed_turn
                if turn is None:
                    raise ValueError("Complete an ordinary conversation turn first")
                if any(r['source'].get('scope') != 'private' for r in turn['handoff']['records']):
                    raise ValueError("This initial Continued Thought path supports private evidence only; Deep/Archive requalification is not connected")
                working['originating_turn'] = deepcopy(turn)
                manual = list(dict.fromkeys(r['source']['eid'] for r in turn['handoff']['records']))
        option = 'dreaming' if mode == 'incubation' else 'continued_thought'
        if not for_chat(self.chat)[option]:
            raise ValueError('This reflection capability is disabled in the character configuration')
        if self.chat.state is None:
            raise ValueError('Reflection retention requires an adaptive owner session')
        start = time.perf_counter()
        packet = self.preview(manual=manual, focus=focus)
        if continuing:
            if packet['scope'] != working['evidence']['scope']:
                raise ValueError("The working thread belongs to a different owner")
            old = working['evidence']['records']
            identity = lambda row: tuple(row['source'].get(k) for k in
                ('home_instance_id', 'workspace_id', 'agent_id', 'scope', 'domain_id', 'eid', 'object_id'))
            if list(map(identity, old)) != list(map(identity, packet['records'])):
                raise ValueError('A bound source changed identity; no substitute is allowed')
            packet['current_source_records'] = deepcopy(packet['records'])
            packet['relationship_basis'] = 'Current qualified revisions; original records below remain historical snapshots.'
            packet['records'] = deepcopy(old)
            packet['selection'] = working['evidence']['selection']
        elif mode == 'continued_thought':
            # Keep the exact passages the completed turn actually saw separately
            # from today's current source. Ingestion after that turn may already
            # have reinforced it; do not assign the old text a new revision ID.
            rows = {r['source']['eid']: r for r in working['originating_turn']['handoff']['records']}
            for row in packet['records']:
                supplied = rows[row['source']['eid']]
                row.update(completed_conversation_text=supplied['text'],
                           conversation_source=deepcopy(supplied['source']),
                           conversation_binding_basis='qualified at original turn; revision not carried by chat handoff')
        working.update(evidence=deepcopy(packet), focus=focus)
        # Same authored identity renderer, without pretending the incubation
        # selection came from ordinary relevance ranking. No observer prompt.
        handoff = dict(status='ready', authored_identity=packet['authored_identity'], records=[],
                       character_guidance=packet['character_guidance'])
        system = render_chat_prompt(handoff, evidence={'records': []})
        task = ('Continue the unfinished thought from this conversation.' if mode == 'continued_thought'
                else 'Incubate these experiences and their relationships.')
        previous = working['candidates'][-1] if working['candidates'] else None
        if previous is not None and previous.get('memory_eid') is not None:
            # The previous synthesis is generated speech, but an admitted
            # source's current eligibility still applies before model delivery.
            self.preview(manual=[previous['memory_eid']])
        supplied = dict(mode=mode, task=task, optional_focus=focus,
            evidence=packet, originating_conversation=working['originating_turn'],
            previous_reflection=None if previous is None else dict(
                candidate_id=previous['candidate_id'], text=previous['text'], stop_reason=previous['stop_reason']),
            status='Internally generated character thought; its source experiences are not new observations.')
        message = task + '\n\n' + json.dumps(supplied, ensure_ascii=False, allow_nan=False)
        messages = [dict(role='user', content=message)]
        preparation = time.perf_counter() - start
        verify_live_namespace(self.chat.client.runtime, 'reflection-provider-entry')
        self.chat._record('reflection_request', dict(thread_id=working['thread_id'],
            system_prompt=system, messages=messages, max_tokens=self.chat.max_output_tokens,
            preparation_seconds=preparation))
        return dict(working=working, packet=packet, previous=previous, continuing=continuing,
                    preparation=preparation, system_prompt=system, messages=messages,
                    candidate_id=uuid.uuid4().hex)

    def run(self, mode='incubation', *, focus=None, manual=None, continuing=False):
        """Exactly one provider request. A failure leaves completed work intact."""
        prepared = self.prepare(mode, focus=focus, manual=manual, continuing=continuing)
        start = time.perf_counter()
        try:
            result = self.chat.provider.generate(system_prompt=prepared['system_prompt'], messages=prepared['messages'],
                                                max_tokens=self.chat.max_output_tokens)
            _validate_result(result)
        except BaseException:
            self.chat._record('reflection_failed', dict(thread_id=prepared['working']['thread_id'],
                                                       memory_submitted=False))
            raise
        return self.finish(prepared, result, generation_seconds=time.perf_counter()-start)

    def finish(self, prepared, result, *, generation_seconds):
        """Retain only this newly generated thought through the existing outbox."""
        _validate_result(result)
        working, packet, previous = prepared['working'], prepared['packet'], prepared['previous']
        candidate = dict(candidate_id=prepared['candidate_id'], generated_at=_now(),
            thread_id=working['thread_id'], ordinal=len(working['candidates']) + 1,
            text=result['text'], stop_reason=result['stop_reason'], raw_response=deepcopy(result),
            status='generated_character_thought', source_bindings=[deepcopy(r['source']) for r in packet['records']],
            evidence=deepcopy(packet), previous_candidate_id=None if previous is None else previous['candidate_id'],
            preparation_seconds=prepared['preparation'], generation_seconds=generation_seconds)
        if 'signature' in prepared:
            candidate['request_signature']=deepcopy(prepared['signature'])
        working['candidates'].append(candidate)
        if not prepared['continuing'] and self.thread is not None:
            self.previous_threads.append(deepcopy(self.thread))
        self.thread = working
        from .reflection_memory import retain
        retain(self.chat, candidate, working)
        self.chat._record('reflection_result', candidate)
        return deepcopy(candidate)

    def export(self, destination):
        from .reflection_privacy import thread_status
        from .reflection_adapter import PROJECT
        if self.thread is None:
            raise ValueError("No reflection thread to export")
        path = Path(destination).expanduser().resolve()
        home = Path(self.chat.config['home']).resolve()
        if (path == PROJECT or path.is_relative_to(PROJECT) or path == home or path.is_relative_to(home)
                or any((parent / 'ryuki.json').exists() or (parent / 'workshop.json').exists()
                       for parent in (path.parent, *path.parents))):
            raise ValueError("Export outside repositories and character homes")
        with path.open('x', encoding='utf-8') as stream:
            json.dump(dict(schema='nornweave.reflection-inspection/1',
                persistence='status only; private thought content omitted', thread=thread_status(self.inspect())),
                stream, ensure_ascii=False, allow_nan=False, indent=2)
        return str(path)


HELP = '''Reflection commands (optional; one generation per Run/Continue):
  /reflect run [focus text]       New automatic 4 recent + 4 older-strength incubation
  /reflect thought               Start from the last completed conversation
  /reflect continue [focus text] Continue the same sources and previous synthesis
  /reflect preview [focus text]  Inspect automatic selection; no generation
  /reflect select EID,EID        Inspect manual selection; no generation
  /reflect run-selected EID,EID  New incubation with explicit manual selection
  /reflect inspect               Retention/continuation status; private content omitted
  /reflect export PATH           Export status only (new external file)
  /reflect discard               Deselect this session's thread; no memory deletion
Results are retained automatically through native admission. Continue survives restart.
Inspection is read-only. No automatic provider scheduler is enabled.'''


def command(chat, text):
    if not (text.strip() == '/reflect' or text.strip().startswith('/reflect ')):
        return False
    if not hasattr(chat, '_reflection'):
        chat._reflection = ReflectionSession(chat)
    session = chat._reflection
    parts = text.strip().split(maxsplit=2)
    action = parts[1] if len(parts) > 1 else 'help'
    argument = parts[2] if len(parts) > 2 else None
    try:
        if action == 'help':
            print(HELP, flush=True)
            return True
        if action in ('run', 'thought', 'continue', 'run-selected'):
            manual = [int(e.strip()) for e in argument.split(',')] if action == 'run-selected' and argument else None
            if action == 'run-selected' and manual is None:
                raise ValueError('Supply comma-separated EIDs')
            result = session.run('continued_thought' if action == 'thought' else 'incubation',
                focus=argument if action in ('run', 'continue') else None, manual=manual,
                continuing=action == 'continue')
            print('\nPrivate reflection · ' + chat.config['character_name'], flush=True)
            print('[' + result['status'] + ('; output limit reached, continuation available' if result['stop_reason'] == 'length' else '') + ']', flush=True)
        elif action in ('preview', 'select'):
            if action == 'select' and not argument:
                raise ValueError('Supply comma-separated EIDs')
            result = session.preview(manual=[int(e.strip()) for e in argument.split(',')] if action == 'select' else None,
                                     focus=argument if action == 'preview' else None)
            from .reflection_privacy import source_status
            print(json.dumps(source_status(result), ensure_ascii=False, indent=2), flush=True)
        elif action == 'inspect':
            from .reflection_privacy import thread_status
            print(json.dumps(thread_status(session.inspect()), ensure_ascii=False, indent=2), flush=True)
        elif action == 'discard':
            session.discard()
            print('Working reflection discarded. Native memory unchanged.', flush=True)
        elif action == 'export' and argument:
            print('Reflection exported: ' + session.export(argument.strip('"')), flush=True)
        else:
            raise ValueError('Unknown reflection command; use /reflect help')
    except KeyboardInterrupt:
        print('Reflection interrupted. Prepared retention remains recoverable; inspect or retry the pending save before continuing.', flush=True)
    except Exception as exc:
        # Provider exceptions may contain credentials/request headers. Do not
        # print them; captures retain input/result, never provider secrets.
        print('Reflection unavailable (' + type(exc).__name__ + '). Completed work retained; inspect the thread and any pending save.', flush=True)
    return True
