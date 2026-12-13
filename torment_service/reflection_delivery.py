from copy import deepcopy

def project_thoughts(cfg, query):
    """Use Solo's compact thought provenance without delivering opaque receipts.

    Only project already-selected own private thoughts; preserve ranking, text
    and nonlocal/Deep/collective evidence. The stored occurrence is untouched.
    """
    from .reflection_memory import KEY, thought_source
    result = deepcopy(query)
    for row in result.get('hits',result.get('results',[])):
        if (KEY in row and row.get('scope') == 'private'
                and row.get('workspace_id') == cfg['workspace']
                and row.get('agent_id') == cfg['agent']
                and row.get('domain_id') == cfg['private_domain']):
            row['character_thought'] = thought_source(row.pop(KEY),cfg)
    return result
