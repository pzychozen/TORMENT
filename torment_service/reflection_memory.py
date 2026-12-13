"""Reflection occurrences use native PREPARED/COMPLETE and selective admission.

No additional store, vector index or mutation lifecycle. The exact generated
occurrence survives even when the native stochastic gate returns NO_WRITE.
Only admitted memories enter ordinary ranked recall.
"""
from copy import deepcopy
import base64
import hashlib
import json
from datetime import datetime, timezone

KEY = 'nornweave_reflection'
SCHEMA = 'nornweave.character-thought/1'


def binding(config):
    result = {k: config[v] for k, v in (('home_instance_id', 'home_instance_id'),
            ('workspace_id', 'workspace'), ('agent_id', 'agent'), ('character_name', 'character_name'))}
    if config.get('creator_hive'):
        result['domain_id'] = config['private_domain']
    return result


def pack(config, candidate, working):
    value = dict(candidate=deepcopy(candidate), mode=working['mode'], focus=working['focus'],
                 started_at=working['started_at'], originating_turn=working['originating_turn'])
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
    # Canonical native records normalize Unicode. An opaque UTF-8 envelope
    # preserves the original response and evidence without altering that contract.
    return dict(schema=SCHEMA, **binding(config), candidate_id=candidate['candidate_id'],
                thread_id=candidate['thread_id'], sha256=hashlib.sha256(raw).hexdigest(),
                utf8_b64=base64.b64encode(raw).decode('ascii'))


def unpack(marker, config, text=None):
    if (not isinstance(marker, dict) or marker.get('schema') != SCHEMA
            or any(marker.get(k) != v for k, v in binding(config).items())):
        raise ValueError('Reflection occurrence belongs to another author/home')
    raw = base64.b64decode(marker['utf8_b64'], validate=True)
    if hashlib.sha256(raw).hexdigest() != marker['sha256']:
        raise ValueError('Reflection occurrence digest differs')
    value = json.loads(raw.decode('utf-8'))
    c = value['candidate']
    if (c['candidate_id'] != marker['candidate_id'] or c['thread_id'] != marker['thread_id']
            or not isinstance(c['text'], str) or not c['text'].strip()
            or (text is not None and c['text'] != text)
            or c['stop_reason'] not in ('stop', 'length')
            or value['mode'] not in ('incubation', 'continued_thought')):
        raise ValueError('Reflection occurrence differs from generated result')
    for source in c['source_bindings']:
        if (source.get('scope') != 'private'
                or (config.get('creator_hive') and source.get('domain_id') != config['private_domain'])
                or any(source.get(k) != marker[k] for k in ('home_instance_id', 'workspace_id', 'agent_id'))):
            raise ValueError('Reflection parent belongs to another owner')
    return value


def thought_source(marker, config):
    """Compact attribution of an already-selected thought; no source search."""
    thought = unpack(marker, config)['candidate']
    return dict(author=config['character_name'], origin='internally_generated',
        candidate_id=thought['candidate_id'], thread_id=thought['thread_id'],
        stop_reason=thought['stop_reason'], parent_sources=deepcopy(thought['source_bindings']))


def ingest_arguments(marker, config, text, step):
    from torment_service.provenance_v1 import ProvenanceV1, SOURCE_DERIVED, WRITE_REFLECTION_WRITEBACK
    value = unpack(marker, config, text)
    c = value['candidate']
    provenance = ProvenanceV1(source_type=SOURCE_DERIVED, source_role='character',
        write_path=WRITE_REFLECTION_WRITEBACK,
        parent_eids=list(dict.fromkeys(s['eid'] for s in c['source_bindings'])),
        created_at_step=step, created_at_ts=datetime.fromisoformat(c['generated_at']).astimezone(
            timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        session_id=c['thread_id'], character_name=config['character_name'],
        notes='Internally generated thought; source relationships are not new observations.')
    # Existing supplied-summary interface: the generated synthesis itself is the
    # representation, not an invented first-sentence summary or a new algorithm.
    # Check the existing native translation contract BEFORE the host prepares an
    # operation. Full timestamp precision remains in the immutable occurrence.
    from torment_service.substrate.fabric_translation import translate_provenance_v1
    translate_provenance_v1(provenance)
    return dict(provenance=provenance.to_dict(), supplied_summary=text, extra_payload={KEY: deepcopy(marker)})


def occurrences(client):
    """Read completed, owner-qualified receipts in their native publication order.

    This is continuity/inspection, never an alternate retrieval candidate lane.
    No writes, source replay or numerical cognition occur here.
    """
    from .reflection_records import completed_records
    config = client.config
    result = []
    for reservation, prepared, completed in completed_records(client.runtime, config):
        marker = prepared.flexible_payload.get(KEY)
        if marker is None:
            continue
        value = unpack(marker, config)
        if prepared.scope != 'private' or prepared.domain_id != config['private_domain']:
            raise ValueError('Reflection receipt is outside private memory')
        eid = completed.get('eid') if completed.get('stored') or completed.get('reinforced') else None
        value['candidate'].update(native_operation_key=reservation.native_operation_key,
            native_result=deepcopy(completed), memory_eid=eid, status='retained_character_thought')
        result.append(value)
    return result



def retain(chat, candidate, working):
    if chat.state is None:
        raise ValueError('Automatic thought retention requires the adaptive Solo outbox')
    marker = pack(chat.config, candidate, working)
    baseline = chat.baseline_reader(chat.client.runtime, chat.config)
    pending = chat.state.prepare(candidate['text'], baseline, reflection=marker)
    outcome = chat._submit_pending()
    candidate['retention'] = outcome
    candidate['write_id'] = pending['turn_id']
    candidate['memory_eid'] = outcome.get('eid')
    candidate['status'] = ('retained_character_thought' if outcome['status'] == 'completed'
                           else 'retention_pending')
    return outcome


