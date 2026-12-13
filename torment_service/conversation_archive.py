"""Archive knowledge appended to, never substituted for, selected experience.

The existing assembler decides which whole Archive passages fit after the
unchanged ordinary system context. Its estimate/defaults are not a tokenizer
limit; conversation history and provider output limits are unchanged.
"""
from copy import deepcopy
from inspect import signature
import json
import logging

log = logging.getLogger(__name__)


def hive_memory_prompt(agent, query):
    """Exact existing generated Hive renderer before the Archive appendix."""
    character = query.get('character_context') or {}
    parts = ['You are ' + agent['name'] + '.', 'Conversational prompt role: ' + agent['role']]
    if character:
        parts.append('TORMENT Character context:\n' + json.dumps(character, ensure_ascii=False))
    hits = query.get('hits', query.get('results', []))
    if hits:
        parts.append('Retrieved memory:\n' + json.dumps(hits, ensure_ascii=False))
    if query.get('collective_context'):
        parts.append('Collective context:\n' + json.dumps(query['collective_context'], ensure_ascii=False))
    return '\n\n'.join(parts)


def render_archive(context):
    if not context or not context.get('passages'):
        return ''
    return 'Archive documents (document knowledge):\n' + json.dumps(context['passages'], ensure_ascii=False)


def prepare_archive(runtime, cfg, question, ordinary_prompt, *, cache):
    from torment_service import thinking_controller
    if not thinking_controller._ARCHIVE_RECALL_ENABLE:
        return None
    context = dict(status='unavailable', workspace_id=cfg['workspace'], agent_id=cfg['agent'],
        passages=[], filter_excluded=[])
    if runtime is None:
        context['reason'] = 'No adaptive native owner is loaded'
        return context
    from torment_service.archive_access import get_archive_store, retrieve_accounted, filter_archive
    from torment_service.retrieval_assembler import assemble_context, _estimate_tokens, BLOCK_ARCHIVE
    try:
        store = get_archive_store(runtime, cfg['workspace'], cfg['agent'], cache=cache)
        hits, excluded = filter_archive(retrieve_accounted(store, question))
        budget = signature(assemble_context).parameters['token_budget'].default
        reserved = _estimate_tokens(ordinary_prompt)
        remaining = max(0, budget - reserved)
        assembled = assemble_context(core_hits=[], archive_hits=hits, token_budget=remaining)
        by_id = {str(h['chunk_id']): h for h in hits}
        passages = []
        for block in assembled.blocks[BLOCK_ARCHIVE]:
            hit = by_id[block['chunk_id']]
            passages.append(dict(label='A' + str(len(passages) + 1), basis='document_knowledge',
                source=dict(workspace_id=cfg['workspace'], agent_id=cfg['agent'], memory_class='archive',
                    doc_id=hit['doc_id'], doc_title=hit['doc_title'], chunk_id=hit['chunk_id'],
                    section_path=deepcopy(hit.get('section_path', [])), section_title=hit.get('section_title', '')),
                text=block['text'], score=block['score']))
        context.update(status='ready', passages=passages, filter_excluded=excluded,
            assembly_budget=budget, ordinary_estimated_tokens=reserved, remaining_budget=remaining,
            archive_tokens_used=assembled.tokens_used, selection_log=assembled.selection_log)
    except Exception as exc:
        # The pre-existing optional /retrieve lane also fails soft. Never fill
        # a failed document lane with another owner's data or an ordinary query.
        log.warning('Optional Archive conversation recall unavailable: %s', type(exc).__name__)
        context['reason'] = type(exc).__name__
    return context
