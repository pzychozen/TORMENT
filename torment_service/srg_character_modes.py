"""R08 authored SRG mode configuration, separate from immutable identity.

No semantic inference: vocabulary is explicit, except the original vocabulary
for explicitly selected playful/protector/self modes. See the operational manual.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from .external_owner_json import logical_id, read_optional_owner, strict_object

SCHEMA = "torment.srg-character-modes/1"

# Original example vocabulary, unchanged; independent of engine environment.
CHARACTER_MODE_KEYWORDS = {
    "playful": {
        "playful", "mischievous", "curious", "enthusiastic", "imaginative",
        "spark", "delight", "whimsical", "lighthearted", "tease",
    },
    "protector": {
        "fierce", "protective", "guardian", "strong", "defend",
        "loyal", "vigilant", "shield", "resolve", "intensity",
    },
    "self": {
        "bond", "identity", "core", "soul", "true", "authentic",
        "essence", "fundamental", "deep", "real",
    },
}


def _word(value):
    return isinstance(value, str) and re.fullmatch(r"[^\W\d_]+", value, re.UNICODE) is not None


def validate_modes(modes):
    """Validate a small configuration, never alter memory or character state."""
    if not isinstance(modes, (list, tuple)):
        raise ValueError("SRG modes must be a list")
    result = []
    for row in modes:
        if not isinstance(row, dict) or set(row) != {"name", "band", "vocabulary"}:
            raise ValueError("Each SRG mode needs name, band and vocabulary")
        name, band, vocabulary = row["name"], row["band"], row["vocabulary"]
        if not isinstance(name, str) or not name.strip() or name != name.strip():
            raise ValueError("SRG mode names must be nonempty trimmed labels")
        if type(band) is not int or band not in (0, 1, 2):
            raise ValueError("Creator SRG modes map to bands 0, 1 and 2")
        if not isinstance(vocabulary, (list, tuple)) or not all(_word(w) for w in vocabulary):
            raise ValueError("SRG vocabulary must contain individual words")
        words = sorted({w.casefold() for w in vocabulary})
        if len(words) == 1:
            raise ValueError("Associated vocabulary requires at least two distinct words; omit it for whole-label recognition")
        result.append(dict(name=name, band=band, vocabulary=words))
    if len(result) > 3 or len({r['band'] for r in result}) != len(result):
        raise ValueError("Each creator band has at most one authored mode")
    return result


def modes_from_selections(selections):
    if selections is None:
        return []
    if not isinstance(selections, dict) or selections.get("schema") != "torment.creator-selection/1":
        raise ValueError("Unsupported Complete Creator Selections")
    fields = selections.get("fields")
    vocabulary = selections.get("srg_mode_vocabulary", {})
    if not isinstance(fields, dict) or not isinstance(vocabulary, dict):
        raise ValueError("Invalid SRG creator selections")
    labels = [fields.get("srg-mode" + str(band), "") for band in range(3)]
    if not all(isinstance(name, str) for name in labels):
        raise ValueError("SRG mode labels must be strings")
    labels = [name.strip() for name in labels]
    if set(vocabulary) - set(labels):
        raise ValueError("SRG vocabulary names an unconfigured mode")
    rows = []
    for band, name in enumerate(labels):
        if name:
            words = vocabulary.get(name, sorted(CHARACTER_MODE_KEYWORDS.get(name.casefold(), ())))
            rows.append(dict(name=name, band=band, vocabulary=words))
    return validate_modes(rows)


def recognize_mode(text, modes):
    """Two distinct word hits, or a whole label when no vocabulary is defined.

    More than one qualifying mode is ambiguous; no score or first-item tie-break.
    Case-insensitive Unicode matching never changes the original experience text.
    """
    words = set(re.findall(r"[^\W\d_]+", text.casefold(), re.UNICODE))
    found = []
    for row in modes:
        vocabulary = row["vocabulary"]
        if vocabulary:
            matches = len(words.intersection(vocabulary)) >= 2
        else:
            matches = re.search(r"(?<!\w)" + re.escape(row["name"].casefold()) + r"(?!\w)", text.casefold()) is not None
        if matches:
            found.append(row["name"])
    return found[0] if len(found) == 1 else ""


def _section_json(text, title, *, optional=False):
    headings = list(re.finditer(r"^## ([^\r\n]+)\r?$", text, re.M))
    indices = [i for i, h in enumerate(headings) if h[1].strip() == title]
    if not indices and optional:
        return None
    if len(indices) != 1:
        raise ValueError("Expected exactly one creator section: " + title)
    i = indices[0]
    section = text[headings[i].end():headings[i+1].start() if i+1 < len(headings) else len(text)]
    blocks = re.findall(r"^(`{3,})json\s*\r?\n(.*?)^\1\s*$", section, re.M | re.S)
    if len(blocks) != 1:
        raise ValueError("Expected exactly one JSON block: " + title)
    return strict_object(blocks[0][1].encode('utf-8'))


def modes_from_export(raw, workspace_id, agent_id):
    """Read the existing full export; never execute its shell/code examples."""
    text = raw.decode("utf-8-sig")
    selections = _section_json(text, "Complete Creator Selections", optional=True)
    if selections is None:
        return []
    request = _section_json(text, "1. Native Genesis Request", optional=True)
    if request is None:
        request = _section_json(text, "1. Save Genesis v2 request", optional=True)
    if request is None:
        # Historical legacy exports have no Genesis JSON. Their complete
        # selection block already stores the identifiers used by the creator.
        # Mirror that existing identifier derivation; never evaluate shell code.
        fields = selections.get('fields', {})
        deployment = selections.get('deployment')
        def agent_name(name):
            return re.sub(r'[^a-z0-9_]', '', re.sub(r'\s+', '_', name.lower()))
        headings = set(re.findall(r'^## ([^\r\n]+)\r?$', text, re.M))
        if deployment == 'solo' and {'1. Create Workspace', '2. Create Agent + Seed'} <= headings:
            name = fields.get('char-name', '').strip()
            declared_workspace = fields.get('workspace-id', '').strip() or re.sub(r'[^a-z0-9_]', '', re.split(r'\s+', name)[0].lower()) or 'ws1'
            declared_agents = {agent_name(name)} if name else set()
        elif deployment == 'hivemind' and {'Workspace', 'Agents'} <= headings:
            declared_workspace = fields.get('hive-workspace-id', '').strip() or 'collective'
            declared_agents = {agent_name(a['name']) for a in selections.get('hive_agents', [])}
        else:
            raise ValueError('No supported creator ownership declaration')
    else:
        agents = request.get('agents', [request.get('agent', {})])
        declared_workspace = request.get('workspace', {}).get('workspace_id')
        declared_agents = {a.get('agent_id') for a in agents}
    if declared_workspace != workspace_id or agent_id not in declared_agents:
        raise ValueError("SRG creator export belongs to another workspace or agent")
    return modes_from_selections(selections)


def _path(root, workspace_id, agent_id):
    workspace_id = logical_id(workspace_id, "workspace_id")
    agent_id = logical_id(agent_id, "agent_id")
    return Path(root) / "workspaces" / workspace_id / "agents" / agent_id / "srg_modes.json"


def load_modes(root, workspace_id, agent_id):
    raw = read_optional_owner(_path(root, workspace_id, agent_id))
    if raw is None:
        return []
    value = strict_object(raw)
    if (set(value) != {'schema','workspace_id','agent_id','modes','source_path','source_sha256'}
            or value['schema'] != SCHEMA or value['workspace_id'] != workspace_id or value['agent_id'] != agent_id):
        raise ValueError("SRG configuration owner differs from requested agent")
    return validate_modes(value['modes'])


def import_export(root, workspace_id, agent_id, source):
    """Explicit configuration for an existing owner; no character creation."""
    from .identity import IdentityStore
    path = _path(root, workspace_id, agent_id)
    identity = IdentityStore.identity_from_strict_json((path.parent / 'identity.json').read_bytes())
    if (identity.workspace_id, identity.agent_id) != (workspace_id, agent_id):
        raise ValueError("SRG target identity differs from requested owner")
    source = Path(source).resolve();raw = source.read_bytes()
    value = dict(schema=SCHEMA, workspace_id=workspace_id, agent_id=agent_id,
                 modes=modes_from_export(raw, workspace_id, agent_id),
                 source_path=str(source), source_sha256=hashlib.sha256(raw).hexdigest())
    encoded = (json.dumps(value, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
    if read_optional_owner(path) == encoded:
        return value
    fd, temp = tempfile.mkstemp(prefix='.srg_modes-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as file:
            file.write(encoded);file.flush();os.fsync(file.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):os.unlink(temp)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root', required=True)
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--agent', required=True)
    parser.add_argument('--export', dest='source', required=True)
    args = parser.parse_args()
    result = import_export(args.data_root, args.workspace, args.agent, args.source)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
