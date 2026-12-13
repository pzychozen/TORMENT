"""Explicit motif participation controls; no geometry or admission policy.

Absent declarations retain existing behavior: motif memory participates, and
the domain's existing auto_merge_motifs policy still decides automatic merging.
An explicit merging selection overrides only that Boolean, never its gates.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Mapping, Any


@dataclass(frozen=True)
class MotifOptions:
    memory: bool = True
    merging: bool | None = None

    def __post_init__(self):
        if type(self.memory) is not bool:
            raise ValueError('Motif memory must be Boolean')
        if self.merging is not None and type(self.merging) is not bool:
            raise ValueError('Motif merging must be Boolean or inherited')

    def policy(self, original: Mapping[str, Any]) -> dict[str, Any]:
        policy = dict(original)
        if not self.memory:
            policy['auto_merge_motifs'] = False
        elif self.merging is not None:
            policy['auto_merge_motifs'] = self.merging
        return policy

    def payload(self):
        return {'memory': self.memory, 'merging': self.merging}


def from_environment(environment=None) -> MotifOptions:
    environment = os.environ if environment is None else environment
    def boolean(name, default):
        value = environment.get(name)
        if value is None:
            return default
        if value not in ('0', '1'):
            raise ValueError(name + ' must be 0 or 1')
        return value == '1'
    return MotifOptions(boolean('TORMENT_MOTIF_MEMORY_ENABLE', True),
                        boolean('TORMENT_MOTIF_MERGE_ENABLE', None))


def bind_owner(owner, workspace_id, agent_id, options):
    """Bind an explicit host selection before opening that character's service."""
    if not isinstance(options, MotifOptions):
        raise TypeError('Expected MotifOptions')
    selections = vars(owner).setdefault('_motif_character_options', {})
    key = (workspace_id, agent_id)
    if key in selections and selections[key] != options:
        raise ValueError('Close the character runtime before changing motif options')
    selections[key] = options


def with_launch_choices(options, *, memory=None, merging=None):
    """Explicit session choices; absent arguments preserve the authored export."""
    if memory not in (None, 'on', 'off') or merging not in (None, 'on', 'off', 'inherit'):
        raise ValueError('Invalid motif launch choice')
    return MotifOptions(options.memory if memory is None else memory == 'on',
                        options.merging if merging is None else None if merging == 'inherit' else merging == 'on')


def for_owner(owner, workspace_id: str, agent_id: str) -> MotifOptions:
    selections = vars(owner).get('_motif_character_options', {})
    selected = selections.get((workspace_id, agent_id))
    return from_environment() if selected is None else selected


def from_prepared(prepared) -> MotifOptions:
    # Old operations keep their original contract even after an option changes.
    value = prepared.debug.get('motif_options')
    return MotifOptions() if value is None else MotifOptions(**dict(value))


def is_motif_anchor(record: Mapping[str, Any]) -> bool:
    """Recognize existing stored provenance, never infer it from wording."""
    payload = record.get('payload') or {}
    value = dict(payload, **record)
    kind = value.get('type') or value.get('mtype')
    return (kind == 'identity_anchor' and not value.get('canon', False)
            and (value.get('anchor_source') == 'motif_cluster'
                 or (value.get('anchor_origin') == 'derived' and bool(value.get('anchor_for_motif')))))


def seed_was_motifless(native_owner) -> bool:
    """Only the admitted immutable Genesis declaration can authorize this shape."""
    completion = vars(native_owner).get('_genesis_completion')
    return completion is not None and completion.expanded_intent.payload().get('motif_memory_enabled') is False
