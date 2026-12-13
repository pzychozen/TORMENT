"""Existing Nornweave reflection contracts adapted to original native owners.

Pure rendering, source envelopes and JSON/outbox helpers retain their accepted
definitions. No Nornweave kernel or host chronology is loaded.
"""
from pathlib import Path
from copy import deepcopy
from dataclasses import asdict
import hashlib,json
PROJECT=Path(__file__).resolve().parents[1]
SCOPE_FIELDS=('home_instance_id','workspace_id','agent_id')
def _text(v):return isinstance(v,str) and bool(v.strip())

def read_json(path):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("Duplicate JSON field")
            value[key] = item
        return value
    def invalid_constant(_):
        raise ValueError("Nonfinite JSON value")
    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      object_pairs_hook=unique, parse_constant=invalid_constant)

def external_home(value):
    home = Path(value).expanduser().resolve()
    if home == PROJECT or home.is_relative_to(PROJECT):
        raise ValueError("Keep the runtime home and stores outside this checkout")
    return home

def verify_live_namespace(runtime, boundary):
    """Fresh experimental namespace observation before releasing host data."""
    session = vars(runtime).get('_live_session') if runtime is not None else None
    if session is not None:
        session.namespace_boundary(boundary)

def _context(response):
    if not isinstance(response, dict) or response.get("ok") is not True or response.get("allowed") is not True:
        raise ValueError("context_refused_or_missing")
    if response.get("operation") != "character_context":
        raise ValueError("invalid_context")
    scope = {key: response.get(key) for key in SCOPE_FIELDS}
    if not all(_text(value) for value in scope.values()):
        raise ValueError("invalid_context_scope")
    result = response.get("result")
    mode = response.get("experience_mode")
    if not isinstance(result, dict) or mode not in ("adaptive", "authored_only") or result.get("experience_mode") != mode or result.get("home_instance_id") != scope["home_instance_id"]:
        raise ValueError("invalid_context")
    identity = result.get("identity")
    if isinstance(identity, dict) and identity.get("status") == "disabled":
        source = identity.get("source")
        if (identity.get("basis") != "disabled_character_configuration"
                or identity.get("seed_id") != "" or identity.get("seed_text") != ""
                or not _text(identity.get("character_name")) or not isinstance(source, dict)
                or any(source.get(key) != value for key,value in scope.items())
                or source.get("basis") != identity["basis"] or source.get("field") != "character.mode"
                or not _text(source.get("configuration_sha256"))):
            raise ValueError("invalid_disabled_character_source")
        return result, mode, scope
    if not isinstance(identity, dict) or identity.get("status") != "available" or identity.get("basis") != "authored_definition":
        raise ValueError("authored_identity_unavailable")
    source = identity.get("source")
    if not isinstance(source, dict) or any(source.get(key) != value for key, value in scope.items()):
        raise ValueError("invalid_identity_scope")
    if source.get("basis") != "authored_definition" or source.get("field") != "seed_text" or not _text(source.get("definition_sha256")) or not _text(identity.get("seed_id")) or source.get("seed_id") != identity["seed_id"] or not _text(identity.get("seed_text")) or not _text(identity.get("character_name")):
        raise ValueError("invalid_identity_source")
    return result, mode, scope

def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        allow_nan=False, separators=(",", ":")).encode("utf-8")).hexdigest()

def render_chat_prompt(handoff, *, evidence=None):
    """Ordinary conversation: identity, existing guidance, and recalled data."""
    if handoff.get("status") != "ready":
        raise ValueError("Governed character evidence is unavailable")
    identity = handoff["authored_identity"]
    lines = ["You are " + identity["character_name"] + "."]
    if identity.get("status") != "disabled":
        lines.extend(["[Identity]", identity["seed_text"]])
    guidance = handoff.get("character_guidance", {})
    preamble = guidance.get("seed_preamble")
    if preamble and preamble != identity["seed_text"]:
        lines.extend(["[Runtime identity context]", preamble])
    if guidance.get("recommendations"):
        lines.extend(["[Runtime guidance]", *guidance["recommendations"]])
    if guidance.get("drift_summary"):
        lines.extend(["[Runtime drift context]", guidance["drift_summary"]])
    return "\n".join(lines)

def character_context(runtime,cfg):
    identity=runtime.create_agent(cfg['workspace'],cfg['agent'])
    seed_id=identity.seed.get('seed_id')
    if cfg.get('character_enabled') is False:
        source=dict(basis='disabled_character_configuration',home_instance_id=cfg['home_instance_id'],
            workspace_id=cfg['workspace'],agent_id=cfg['agent'],field='character.mode',
            configuration_sha256=_digest(dict(character_enabled=False,authored_definition=cfg['authored_definition'])))
        return dict(experience_mode='adaptive',home_instance_id=cfg['home_instance_id'],identity=dict(
            status='disabled',basis=source['basis'],seed_id='',seed_text='',character_name=cfg['character_name'],source=source))
    definition=cfg['authored_definition']
    if (not isinstance(definition,dict) or definition.get('owner_agent_id')!=cfg['agent']
            or definition.get('seed_id')!=seed_id):
        raise ValueError('Qualified authored definition is unavailable')
    source=dict(basis='authored_definition',home_instance_id=cfg['home_instance_id'],
        workspace_id=cfg['workspace'],agent_id=cfg['agent'],seed_id=seed_id,
        definition_sha256=_digest(definition),field='seed_text')
    return dict(experience_mode='adaptive',home_instance_id=cfg['home_instance_id'],
        identity=dict(status='available',basis='authored_definition',seed_id=seed_id,
            character_name=definition['character_name'],seed_text=definition['seed_text'],
            configuration=deepcopy(definition),source=source))
