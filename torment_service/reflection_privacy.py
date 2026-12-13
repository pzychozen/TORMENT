"""User-facing diagnostics omit private thoughts; native/model inputs stay exact."""
from copy import deepcopy
import hashlib


def candidate_status(candidate):
    keys=('candidate_id','thread_id','ordinal','status','stop_reason','memory_eid','write_id')
    return dict({k:deepcopy(candidate[k]) for k in keys if k in candidate},private_content_omitted=True)


def thread_status(thread):
    if not isinstance(thread,dict):return None
    result={k:deepcopy(thread[k]) for k in ('status','thread_id','mode','started_at') if k in thread}
    if 'candidates' in thread:result['candidates']=[candidate_status(c) for c in thread['candidates']]
    if 'previous_threads' in thread:result['previous_threads']=[thread_status(t) for t in thread['previous_threads']]
    origin=thread.get('originating_turn')
    if isinstance(origin,dict) and isinstance(origin.get('original_occurrence'),dict):
        result['originating_turn']=dict(original_occurrence={k:deepcopy(origin['original_occurrence'][k]) for k in ('home_instance_id','workspace_id','agent_id','domain_id','eid','write_id') if k in origin['original_occurrence']})
    result['private_content_omitted']=True
    return result


def source_status(packet):
    """Selection can be inspected without serializing recalled thought bodies."""
    return dict(status=packet.get('status','ready'),scope=deepcopy(packet.get('scope')),
                records=[dict(source={k:deepcopy(r['source'][k]) for k in ('home_instance_id','workspace_id','agent_id','scope','domain_id','eid') if k in r['source']},
                              label=r.get('label')) for r in packet.get('records',[])],private_content_omitted=True)


def source_is_thought(record):
    source=record.get('source')
    return (record.get('basis')=='character_thought' or 'character_thought' in record
            or 'nornweave_reflection' in record or isinstance(source,dict) and 'thought' in source)


def safe_capture(event,payload):
    """Optional user capture is not an export of private reflection internals."""
    if event.startswith('reflection_'):
        return dict(event_status='private_reflection',private_content_omitted=True,
                    **{k:deepcopy(payload[k]) for k in ('thread_id','status','stop_reason','memory_submitted') if k in payload})
    def sensitive(v):
        if isinstance(v,dict):
            return (source_is_thought(v) or 'nornweave_reflection' in v or 'reflection' in v
                    or any(sensitive(x) for x in v.values()))
        return isinstance(v,list) and any(sensitive(x) for x in v)
    if sensitive(payload):
        # Keep original provider inputs internally; an exported prompt can expose
        # the same private thought again even if the separate source row is hidden.
        return dict(private_content_omitted=True,event_status='contains_private_thought_context',
                    **{k:deepcopy(payload[k]) for k in ('session_id','turn_id','step','status') if k in payload})
    return payload
