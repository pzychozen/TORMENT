"""Admitted Genesis resources are not cached permissions.

Historical qualification belongs to admission/audit. Current authority belongs
to short use/effect observations. Private-owner bindings remain distinct.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import os
from pathlib import Path
import threading
from uuid import UUID
from dataclasses import dataclass
from types import MappingProxyType

from ..diagnostic_query_timing import timed
from .errors import SubstrateConfigurationError

from .local_policy import enabled
_maintenance_owner = ContextVar('5ab_closed_maintenance_owner',default=None)




@dataclass(frozen=True)
class AdmittedOwnerScope:
    """An immutable private-owner binding, never numerical or mutable authority."""
    epoch: object
    workspace: str
    agent: str
    scope: object


class AdmittedRuntime:
    def __init__(self, owner, session, *, allow_roster=False):
        from .genesis_recovery import recover_active_native_genesis, _project_recovered_genesis_workspace
        from .root_profile import RootProfileGenerationRef
        self.owner, self.session = owner, session
        self.epoch = object()
        self._checking = False
        self._auditing = False
        self.phase_enabled = True
        self._phase = None
        self.statistics = dict(current_authorizations=0, internal_accesses=0,
                               schema_capabilities=0, full_audits=0)
        self.authority = recover_active_native_genesis(data_root=owner.authority_facts.data_root,
            expected_completion=owner._genesis_completion)
        from .production_native_owner import _resolve_exact_agreement, _native_agreement_parts
        self.agreement = _resolve_exact_agreement(owner.authority_facts.data_root, owner._effective_profile)
        state, witness = _native_agreement_parts(self.agreement)
        if state != self.authority.selector_state or witness != self.authority.core_inspection.witness:
            raise SubstrateConfigurationError('admitted Genesis agreement changed')
        self.completion = self.authority.completion
        value = self.completion.expanded_intent.payload()
        agents = self.completion.expanded_intent.initial_agents()
        if not agents or (len(agents) != 1 and not allow_roster):
            raise SubstrateConfigurationError('admitted runtime requires one Genesis character')
        self.workspace = value['workspace']['workspace_id']
        self.agent = agents[0]['agent_id'] if len(agents) == 1 else None
        self.runtime = _project_recovered_genesis_workspace(self.authority,self.workspace)
        self.owner_scopes = MappingProxyType({a['agent_id']: AdmittedOwnerScope(
            self.epoch, self.workspace, a['agent_id'], self.runtime.lookup_private(a['agent_id']))
            for a in agents})
        if len(self.owner_scopes) != len(agents):
            raise SubstrateConfigurationError('duplicate admitted private owner')
        self.profile = RootProfileGenerationRef(**{
            k: UUID(v) if k.endswith('_id') else v
            for k,v in self.completion.root_profile.payload().items()})
        self._members = None
        self._current_authority_rows = None
        # Historical recovery above and LiveSession's full pre-transaction
        # qualification have succeeded. Failed current admission poisons the
        # same owner and is unwound by the factory; it never publishes runtime.
        session._admitted_runtime = self
        self.authorize('admission-current')

    def require(self, workspace=None, agent=None, token=None):
        self.owner._require_open()
        # Structural/physical evidence belongs to the retained session. Current
        # SQL authority is checked at public, phase and transaction boundaries;
        # nested capability checks do not reconstruct that same observation.
        self.session.require_owned()
        if (workspace is not None and workspace != self.workspace
                or agent is not None and agent not in self.owner_scopes):
            raise SubstrateConfigurationError('admitted operation belongs to another scope')
        current = getattr(self.session,'_operation_token',None)
        if current is None or token is not None and token is not current:
            raise SubstrateConfigurationError('admitted operation capability expired')
        return current

    def private_owner(self, workspace, agent):
        self.require(workspace, agent)
        scope = self.owner_scopes[agent]
        if scope.epoch is not self.epoch:
            raise SubstrateConfigurationError('private owner capability expired')
        return scope

    def resources(self, workspace=None):
        self.require(workspace)
        self.statistics['internal_accesses'] += 1
        return self.runtime

    def finish_operation(self, token):
        """Revoke and close even a context its internal caller forgot to close."""
        errors=[]
        for context in tuple(self.owner._contexts):
            if getattr(context,'_operation_token',None) is token:
                try:context.close()
                except BaseException as exc:errors.append(('admitted context',exc))
        if errors:
            from .live_cleanup import LiveCleanupError
            self.session.invalidate('operation context cleanup failed')
            raise LiveCleanupError(errors,released=False,session=self.session)

    def schema(self, connection):
        if self._auditing or self.session._internal:
            return None
        if connection not in self.session.connections.values():
            return None
        if not self._checking:
            self.require()
        self.session.require_owned()
        self.statistics['schema_capabilities'] += 1
        return self.session.schema

    def revalidate(self, *, with_authority=False):
        self.require()
        self.authorize('native-authority-use')
        return (self.agreement, self.authority) if with_authority else self.agreement

    @timed('admitted.current_authorization')
    def authorize(self, label):
        if self._checking or self._auditing:
            return
        self._checking = True
        c = None
        transaction = False
        try:
            self.session.guard()
            from . import deployment_selector as selector
            from .deployment_core_maintenance import contained_core_path, inspect_contained_core_deployment
            from .genesis_recovery import _verify_external
            from .root_scope_membership import RootScopeMembershipReader, ROOT_SCOPE_MEMBERSHIP_KIND
            from .runtime_binding import _validate_scope_bindings
            from .fabric_native_routing import _validate_production_routing_scopes
            root = self.authority.data_root
            paths = selector.selector_paths(root)
            selector._read_marker(paths)
            state = selector.read_selector_state(data_root=root)
            if state != self.authority.selector_state:
                raise SubstrateConfigurationError('current selector changed; close and requalify')
            selected = contained_core_path(data_root=root,core_relative_path=state.core_relative_path,require_exists=True)
            if selected != self.session.path:
                raise SubstrateConfigurationError('selected file differs from admitted file')
            if paths.core_root.is_symlink() or not paths.core_root.is_dir():
                raise SubstrateConfigurationError('controlled core namespace changed')
            candidates = [p for p in sorted(paths.core_root.iterdir(),key=lambda p:p.name) if p.suffix.lower()=='.db']
            if len(candidates)>selector._MAX_CONTROLLED_CORES:
                raise SubstrateConfigurationError('controlled core inspection bound exceeded')
            found = False
            for p in candidates:
                if p.is_symlink() or not p.is_file():
                    raise SubstrateConfigurationError('controlled core entry is invalid')
                actual = contained_core_path(data_root=root,core_relative_path=p.name,require_exists=True)
                if actual == selected:
                    found = True
                else:
                    other = inspect_contained_core_deployment(data_root=root,core_relative_path=p.name)
                    if other.core_role!='STAGING' or other.deployment_state.value!='LEGACY_ACTIVE':
                        raise SubstrateConfigurationError('unselected core asserts authority')
            if not found:
                raise SubstrateConfigurationError('selected core is absent from inventory')
            _verify_external(root,self.completion)
            # Use the relevant writer transaction if already active. Otherwise
            # own a short snapshot, ending it before returning or releasing data.
            c = self.session.connections['rw']
            c._leases += 1
            if not c.in_transaction:
                c.execute('BEGIN')
                transaction = True
            m = self.session.schema
            if c.execute('SELECT core_id,core_role,schema_id,schema_major,schema_minor FROM core_metadata').fetchall()!=[(m.core_id,m.core_role,m.schema_id,m.schema_major,m.schema_minor)]:
                raise SubstrateConfigurationError('current core identity or catalog version changed')
            if c.execute('SELECT deployment_state,referenced_core_id FROM deployment_metadata').fetchall()!=[('NATIVE_ACTIVE',m.core_id)]:
                raise SubstrateConfigurationError('current selected-core authority changed')
            records = RootScopeMembershipReader(c).recover(self.profile)
            all_ids = {r[0] for r in c.execute('SELECT relationship_id FROM relationships WHERE relationship_kind=?',(ROOT_SCOPE_MEMBERSHIP_KIND,))}
            if all_ids != {r.relationship_id.bytes for r in records} or not all(r.active for r in records):
                raise SubstrateConfigurationError('current membership is retired, foreign or unavailable')
            if self._members is not None and records != self._members:
                raise SubstrateConfigurationError('current membership revision or identity changed')
            # The membership reader projects a subset of the current revision.
            # Also retain its current existence/governance/authority fields and
            # exact endpoint closure, without rescanning historical receipts.
            current_rows = (
                c.execute('SELECT o.*,r.* FROM objects o JOIN object_revisions r ON r.object_revision_id=o.current_revision_id WHERE o.object_kind=? OR o.object_id=? ORDER BY o.object_id',
                    ('ROOT_NATIVE_PROFILE_GENERATION',self.profile.profile_object_id.bytes)).fetchall(),
                c.execute('SELECT m.*,r.* FROM relationships m JOIN relationship_revisions r ON r.relationship_revision_id=m.current_revision_id WHERE m.relationship_kind=? ORDER BY m.relationship_id',
                    (ROOT_SCOPE_MEMBERSHIP_KIND,)).fetchall(),
                c.execute('SELECT e.* FROM relationships m JOIN relationship_revision_endpoints e ON e.relationship_revision_id=m.current_revision_id WHERE m.relationship_kind=? ORDER BY e.relationship_revision_id,e.endpoint_ordinal',
                    (ROOT_SCOPE_MEMBERSHIP_KIND,)).fetchall())
            if self._current_authority_rows is not None and current_rows!=self._current_authority_rows:
                raise SubstrateConfigurationError('current profile/membership state or endpoint closure changed')
            _validate_scope_bindings(c,tuple(x.memory_runtime_scope for x in self.runtime.scopes))
            _validate_production_routing_scopes(c,tuple(x.fabric_routing_scope for x in self.runtime.scopes))
            if self._members is None:self._members=records
            if self._current_authority_rows is None:self._current_authority_rows=current_rows
            if transaction:
                c.execute('COMMIT'); transaction=False
            if selector.read_selector_state(data_root=root)!=state:
                raise SubstrateConfigurationError('selector changed during current authorization')
            _verify_external(root,self.completion)
            self.session.guard()
            self.statistics['current_authorizations'] += 1
        except BaseException:
            self.session.invalidate('admitted current authority refused: '+label)
            raise
        finally:
            if c is not None:
                try:
                    if transaction and c.in_transaction:c.execute('ROLLBACK')
                finally:c._leases -= 1
            self._checking = False
            self.session.finish_failed_operation()

    @timed('admitted.full_audit')
    def audit(self):
        # No rebinding on terminal authority conflict. Original recovery rereads
        # historical activation, seed proof and schema, on fresh connections.
        from .production_native_owner import _resolve_exact_agreement, _native_agreement_parts, _recover_genesis_runtime
        self._auditing = True
        try:
            current = _resolve_exact_agreement(self.authority.data_root,self.owner._effective_profile)
            state,witness = _native_agreement_parts(current)
            recovered = _recover_genesis_runtime(self.authority.data_root,self.completion)
            if state!=self.authority.selector_state or witness!=self.authority.core_inspection.witness or recovered!=self.authority:
                raise SubstrateConfigurationError('terminal Genesis audit conflicts with admitted owner')
            self.statistics['full_audits'] += 1
        finally:self._auditing=False


def admitted(owner):
    return getattr(owner,'_admitted_runtime',None)


def admitted_schema(connection):
    from .live_session import current_session
    session=current_session()
    resource=getattr(session,'_admitted_runtime',None)
    return None if resource is None else resource.schema(connection)


@contextmanager
def owner_operation(owner, workspace=None, agent=None, *, kind='write'):
    resource=admitted(owner)
    if resource is None:
        yield None
        return
    with resource.session.operation():
        resource.require(workspace,agent)
        if resource.phase_enabled:
            from .admitted_phase import phase
            with phase(resource,kind,workspace,agent):
                yield resource
            return
        resource.authorize('operation-entry')
        yield resource
        resource.authorize('operation-release')


@contextmanager
def closed_maintenance(data_root):
    """Explicit local maintenance ownership; never queues or drains a session."""
    from .live_session import HomeLock
    root=Path(data_root).resolve()
    current=_maintenance_owner.get()
    if current is not None:
        if current!=(root,threading.get_ident()):
            raise SubstrateConfigurationError('maintenance cannot cross home or thread')
        yield
        return
    lock=HomeLock(root,exclusive=True)
    token=_maintenance_owner.set((root,threading.get_ident()))
    try:yield
    finally:
        _maintenance_owner.reset(token)
        lock.close()


def root_maintenance(function):
    """Standard administration may coexist as before, but excludes a fast owner."""
    @wraps(function)
    def call(*args, **kwargs):
        from .local_policy import administrative_access
        with administrative_access(kwargs['data_root']):
            return function(*args, **kwargs)
    return call


def require_closed_maintenance(connection):
    """Low-level admin APIs require the protocol too, including other threads."""
    if not enabled():return
    current=_maintenance_owner.get()
    if current is None or current[1]!=threading.get_ident():
        raise SubstrateConfigurationError('explicit closed-owner maintenance is required')
    rows=connection.execute('PRAGMA database_list').fetchall()
    main=[Path(row[2]).resolve(strict=True) for row in rows if row[1]=='main' and row[2]]
    if len(main)!=1 or main[0].parent!=(current[0]/'substrate/cores').resolve(strict=True):
        raise SubstrateConfigurationError('maintenance connection belongs to another home/core namespace')


@contextmanager
def definition_write(store):
    from .local_policy import administrative_access
    with administrative_access(store.data_dir):
        yield


@contextmanager
def identity_write(store, identity):
    """Keep ordinary mutable overlays; stable identity edits are maintenance."""
    if not enabled():
        from .local_policy import administrative_access
        with administrative_access(store.data_dir):
            yield
        return
    from .live_session import current_session
    resource=getattr(current_session(),'_admitted_runtime',None)
    if resource is None:
        with closed_maintenance(store.data_dir):yield
        return
    resource.require(identity.workspace_id,identity.agent_id)
    if Path(store.data_dir).resolve()!=resource.authority.data_root:
        raise SubstrateConfigurationError('identity store belongs to another home')
    current=store.read_strict_for_onboarding(identity.workspace_id,identity.agent_id,allow_runtime_overlay=True)
    # Validate the proposed mutable shape before publishing it, while the
    # existing owner/root checks and stable projection still govern authority.
    from ..external_owner_json import owner_bytes
    store.identity_from_strict_json(owner_bytes(identity.to_dict()),allow_runtime_overlay=True)
    if current is None or store.stable_identity_projection(current)!=store.stable_identity_projection(identity):
        raise SubstrateConfigurationError('close the admitted owner before stable identity maintenance')
    resource.authorize('identity-overlay-effect')
    yield
