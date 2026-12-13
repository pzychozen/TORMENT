"""Qualified postselection original delivery for original native Solo/Hive.

Reuses FUNCTIONAL-04/09 creation, audience and eligibility laws. Original
TORMENT has no Nornweave accepted-history ordinal ledger: creation is established
by its existing source operation and exact receipts, never by invented order.
"""
from copy import deepcopy
import json
import sqlite3
def fetch_eligible_original(runtime, config, source):
    """Fetch one exact EID through the admitted native lane's witness law.

These two private methods are intentionally pinned to the vendored upstream
contract: _ensure_snapshot admits current eligible vector rows, and
_batch_project_current_rows validates revision, scope and integrity together in
one read transaction. No direct SQLite payload lookup can bypass those checks.
"""
    owner = runtime.native_owner
    resource = getattr(owner, '_admitted_runtime', None)
    # Expanded recall already owns a qualified receipt phase. Continued Thought
    # may enter between phases. Keep the former's exact transaction/lifetime;
    # own a read phase only for the latter. Both factories validate the owner,
    # operation capability and current source, and close their query context.
    current = None if resource is None else resource._phase
    factory = owner.open_query_context if current is not None else owner._query_operation
    with factory(
            embedder=runtime.cognition_fabric.kernel.embedder,
            workspace_id=config["workspace"]) as context:
        lane = context.private_lane(config["workspace"], config["agent"])
        vector = lane._runtime
        snapshot = vector._ensure_snapshot()
        if snapshot is None:
            raise RuntimeError("Native eligibility snapshot is unavailable")
        rows = [row for row in snapshot.rows if row.eid == source["eid"]]
        if not rows:
            return None
        if len(rows) != 1:
            raise RuntimeError("Native EID has ambiguous eligibility witnesses")
        projected = vector._batch_project_current_rows(tuple(rows))
        if projected is None or len(projected) != 1:
            raise RuntimeError("Native source changed during eligibility qualification")
        native = projected[0]
        payload = dict(native.payload)
        for name in ("workspace_id", "agent_id", "scope", "domain_id", "eid"):
            if name in payload and payload[name] != source[name]:
                raise RuntimeError("Native source contradicts the qualified private identity")
        # Preserve the private search and public context hard gates as well as
        # native witness eligibility. History replaces ranking, never authority.
        if str(payload.get("user_id", "")) != str(config["agent"]):
            return None
        if payload.get("memory_class") in {"baton", "reference", "environment", "closure"}:
            return None
        from torment_service.governance import filter_llm_facing, SURFACE_LLM_CONTEXT
        if not filter_llm_facing([payload], surface=SURFACE_LLM_CONTEXT)["results"]:
            return None
        payload.update({name: source[name] for name in
                        ("workspace_id", "agent_id", "scope", "domain_id", "eid")})
        payload["native_summary"] = payload.get("summary", payload.get("text", ""))
        payload.update(text=source["text"], summary=source["text"],
                       retrieval_method="accepted_move_history",
                       nornweave_source=dict(source), score=None)
        return payload
def _audience(facts, record, config):
    """The full input was addressed to this character, before summarization."""
    if any(facts.get(k) != v for k, v in dict(workspace_id=config['workspace'],
            agent_id=config['agent'], scope='private', domain_id=config.get('private_domain','personal')).items()):
        return False
    provenance = facts.get('provenance', {})
    if (provenance.get('source_type') != 'user_input'
            or provenance.get('write_path') != 'direct_ingest'
            or provenance.get('parent_eids')):
        return False
    marker = facts.get('flexible_payload', {}).get('nornweave_chat_exchange')
    if marker is not None:
        from .conversation_exchange import parse_exchange
        return parse_exchange(record['original_text'], marker,
                              character_name=config['character_name']) is not None
    # An unmarked legacy composite does not establish its speakers.
    return not config.get('creator_hive') and not record['original_text'].startswith('User said: ')


def _creating_originals(connection, namespace, receipts, cfg):
    """Original receipt codecs qualify creation without adding a history clock."""
    from .substrate import native_public_mutation_receipts as r
    rows = connection.execute(
        'SELECT idempotency_key,operation_kind,canonical_intent_json FROM operations '
        'WHERE idempotency_namespace_id=? AND idempotency_key LIKE ?',
        (namespace.bytes, r._PREFIX + ':%')).fetchall()
    kinds = dict(RESERVED=r._RESERVED_KIND, COGNITION_STARTED=r._COGNITION_STARTED_KIND,
                 PREPARED=r._PREPARED_KIND, COMPLETE=r._COMPLETE_KIND)
    grouped = {}
    for key, kind, raw in rows:
        prefix, stage, operation = key.split(':', 2)
        if prefix != r._PREFIX or kinds.get(stage) != kind or not operation:
            raise ValueError('Receipt identity differs')
        grouped.setdefault(operation, {})[stage] = raw
    originals = {}
    scope = receipts._receipt_scope(cfg['workspace'], cfg['agent'])
    for key, stages in grouped.items():
        reservation = r._decode_reservation(stages['RESERVED'])
        if (reservation.workspace_id != cfg['workspace'] or reservation.agent_id != cfg['agent']
                or reservation.native_operation_key != key or reservation.payload['native_core_id'] != receipts.core_id):
            raise ValueError('Receipt owner differs')
        if 'COGNITION_STARTED' in stages:r._decode_stage(stages['COGNITION_STARTED'], reservation, 'COGNITION_STARTED')
        if 'COMPLETE' not in stages:continue
        outer = r._decode_prepared_payload(stages['PREPARED'], reservation)
        prepared = r._decode_prepared(stages['PREPARED'], reservation)
        result = r._decode_complete(stages['COMPLETE'], reservation,
            expected_prepared_digest=outer['prepared_digest'],
            expected_continuation_digest=(outer.get('continuation') or {}).get('digest'))
        source = reservation.payload.get('source')
        if (result.get('stored') is not True or result.get('reinforced') is not False
                or prepared.scope != 'private' or prepared.domain_id != cfg['private_domain'] or source is None):
            continue
        eid = result.get('eid')
        if type(eid) is not int or not prepared.allow_write:raise ValueError('Creation result differs')
        aliases = connection.execute('SELECT object_id FROM legacy_object_aliases WHERE '
            'legacy_source_namespace_id=? AND alias_kind=? AND alias_value=?',
            (scope.runtime_scope.legacy_source_namespace_id.bytes, 'EID', str(eid))).fetchall()
        if len(aliases) != 1:continue
        object_id = aliases[0][0]
        first = connection.execute('SELECT payload_text FROM object_revisions WHERE object_id=? '
            "AND existence_state='EXISTS' ORDER BY revision_ordinal LIMIT 1", (object_id,)).fetchone()
        facts = outer['prepared']['facts']
        if first is None or json.loads(first[0]).get('summary') != facts['summary']:continue
        outputs = connection.execute('SELECT p.canonical_intent_json FROM operation_outputs o '
            'JOIN operations p ON p.operation_id=o.operation_id WHERE o.object_id=? '
            'AND p.idempotency_namespace_id=?', (object_id, namespace.bytes)).fetchall()
        expected = 'NATIVE_FABRIC_NEW_MEMORY:SOURCE:' + key + ':STORAGE'
        if not any(json.loads(v[0]).get('request', {}).get('request_key') == expected for v in outputs):continue
        record = dict(original_text=source['text'], native_operation_key=key, write_id=source['write_id'])
        originals.setdefault(eid, []).append((record, facts))
    return originals


def expand_query(runtime, cfg, query):
    """Preserve selection/order and every nonlocal/Deep/collective row in place."""
    from .substrate.native_public_mutation_receipts import NativePublicMutationReceiptStore
    result = deepcopy(query);key = 'hits' if 'hits' in result else 'results'
    selected = [];audit = [];out = []
    receipts = NativePublicMutationReceiptStore(runtime.native_owner)
    if receipts.core_id != cfg['home_instance_id']:raise ValueError('Native core differs')
    with receipts._open(cfg['workspace'], cfg['agent']) as (connection, namespace):
        version = connection.execute('PRAGMA data_version').fetchone()[0]
        for index, row in enumerate(result.get(key, [])):
            entry = dict(index=index, eid=row.get('eid'), outcome='unchanged_nonlocal_or_derived');audit.append(entry)
            own = (row.get('scope') == 'private' and row.get('workspace_id') == cfg['workspace']
                and row.get('agent_id') == cfg['agent'] and row.get('user_id', cfg['agent']) == cfg['agent']
                and row.get('domain_id') == cfg['private_domain'] and type(row.get('eid')) is int)
            if not own:out.append(row);continue
            source = dict(workspace_id=cfg['workspace'],agent_id=cfg['agent'],scope='private',
                          domain_id=cfg['private_domain'],eid=row['eid'],text=row['summary'])
            current = fetch_eligible_original(runtime,cfg,source)
            if current is None:entry['outcome']='current_memory_ineligible';continue
            row['summary']=current['native_summary'];out.append(row)
            entry['outcome']='summary';selected.append((row,current,entry))
        connection.execute('BEGIN')
        try:
            originals = _creating_originals(connection,namespace,receipts,cfg)
            for row,current,entry in selected:
                candidates = originals.get(row['eid'], [])
                if len(candidates)!=1:entry['reason']='creating_occurrence_unestablished';continue
                record,facts = candidates[0]
                if not _audience(facts,record,cfg):entry['reason']='full_passage_audience_unestablished';continue
                if current.get('type')!='episode' or current['native_summary']!=facts['summary']:
                    entry['reason']='original_summary_no_longer_current';continue
                row['summary']=record['original_text']
                entry.update(outcome='expanded',write_id=record['write_id'],native_operation_key=record['native_operation_key'])
        except (ValueError,RuntimeError,KeyError,TypeError,sqlite3.Error):
            for row,current,entry in selected:
                row['summary']=current['native_summary'];entry.update(outcome='summary',reason='full_passage_authority_unavailable')
        finally:connection.execute('ROLLBACK')
        receipts._receipt_scope(cfg['workspace'],cfg['agent'])
        if connection.execute('PRAGMA data_version').fetchone()[0]!=version:
            raise RuntimeError('Sources changed during original preparation')
    result[key]=out;result['memory_recall']=dict(status='qualified',records=audit)
    return result
