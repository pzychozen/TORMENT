"""Explicit new deployment contract for native event retention.

The historical seven-field profile remains closed and byte-compatible. This
contract is for newly admitted roots; it does not migrate existing homes.
"""
from dataclasses import dataclass,fields
from typing import Mapping

from .deployment_types import QualifiedDeploymentProfile,DeploymentAuthorityError

NATIVE_RETENTION_CONTRACT = 'torment.native-event-retention/1'


@dataclass(frozen=True)
class NativeRetentionDeploymentProfile(QualifiedDeploymentProfile):
    retention_contract: str

    def __post_init__(self):
        super().__post_init__()
        if self.retention_contract != NATIVE_RETENTION_CONTRACT:
            raise DeploymentAuthorityError('unknown native retention contract')
        if self.compression_enabled is not self.deep_memory_enabled:
            raise DeploymentAuthorityError('native event retention requires matching compression and deep ownership')

    @property
    def is_qualified(self):
        return self.retention_contract == NATIVE_RETENTION_CONTRACT and self.compression_enabled is self.deep_memory_enabled


def deployment_profile_from_payload(value):
    if not isinstance(value,Mapping):
        raise DeploymentAuthorityError('deployment profile must be an object')
    kind = NativeRetentionDeploymentProfile if 'retention_contract' in value else QualifiedDeploymentProfile
    if set(value) != {field.name for field in fields(kind)}:
        raise DeploymentAuthorityError('deployment profile fields differ from its contract')
    return kind(**dict(value))


def validate_genesis_profile_choice(value):
    if not isinstance(value,dict):
        raise ValueError('Genesis profile choice must be an object')
    original={'compression_enabled','deep_memory_enabled','representation_provider','representation_model','representation_dimension'}
    expected=original | ({'retention_contract'} if 'retention_contract' in value else set())
    if set(value) != expected:
        raise ValueError('Genesis profile choice fields differ from its contract')
    # Reuse the typed profile for all representation and flag validation. These
    # placeholders are not persisted; the owner supplies actual digests later.
    profile=deployment_profile_from_payload(dict(value,admitted_scope_plan_digest='0'*64,external_owner_digest='0'*64))
    if not profile.is_qualified:
        raise ValueError('Genesis requires compression and deep memory disabled')
    return dict(value)


def native_retention_enabled(profile):
    return isinstance(profile,NativeRetentionDeploymentProfile) and profile.is_qualified and profile.compression_enabled
