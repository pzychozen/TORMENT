"""Experimental semantic phases over the existing admitted local owner."""
from contextlib import contextmanager
from .errors import SubstrateConfigurationError

# Phase ownership is integral to the explicit fast-solo mode.


class AdmittedPhase:
    def __init__(self, resource, kind, workspace, agent):
        if kind not in {'read', 'write', 'receipt', 'post-write'}:
            raise SubstrateConfigurationError('unknown admitted semantic phase')
        self.resource, self.kind = resource, kind
        self.workspace, self.agent = workspace, agent
        self.epoch = resource.epoch
        self.operation = resource.require(workspace, agent)
        self.connection = resource.session.connections['rw']
        self.active = True
        self.snapshot = False
        self.lease = False

    def require(self, connection=None):
        r = self.resource
        r.require(self.workspace, self.agent, token=self.operation)
        if (not self.active or r._phase is not self or r.epoch is not self.epoch
                or self.connection is not r.session.connections.get('rw')
                or connection is not None and connection is not self.connection):
            raise SubstrateConfigurationError('semantic phase capability expired or foreign')
        if self.snapshot and not self.connection.in_transaction:
            raise SubstrateConfigurationError('semantic read snapshot ended prematurely')
        return self

    def begin(self):
        self.require()
        if self.kind == 'read':
            if self.connection.in_transaction:
                raise SubstrateConfigurationError('read phase cannot inherit another transaction')
            self.resource.session.borrow(self.resource.session.path, 'rw')
            self.lease = True
            # Existing live policy permits exactly this sole-borrower narrowing.
            # SQLite enforces read-only even for previously prepared statements.
            self.connection.execute('PRAGMA query_only=ON')
            self.connection.execute('BEGIN')
            self.snapshot = True
        self.resource.authorize('phase-'+self.kind+'-entry')

    def finish(self, successful):
        r = self.resource
        try:
            for context in tuple(r.owner._contexts):
                if getattr(context, '_phase', None) is self:
                    context.close()
            if self.snapshot:
                if successful and not r.session.failure:
                    self.require()
                    # Stop claiming the snapshot before COMMIT's after-guard.
                    self.snapshot = False
                    self.connection.execute('COMMIT')
                elif self.connection.in_transaction:
                    self.snapshot = False
                    self.connection.execute('ROLLBACK')
        finally:
            try:
                if self.lease:
                    self.lease = False
                    self.connection.close()
            finally:
                self.active = False
                r._phase = None


@contextmanager
def phase(resource, kind, workspace=None, agent=None):
    resource.require(workspace, agent)
    current = resource._phase
    if current is not None:
        current.require()
        if current.kind != kind:
            raise SubstrateConfigurationError('a different semantic phase must end before this phase')
        yield current
        return
    current = AdmittedPhase(resource, kind, workspace, agent)
    resource._phase = current
    ok = False
    try:
        current.begin()
        yield current
        ok = True
    except BaseException:
        resource.session.invalidate('semantic phase failed: '+kind)
        raise
    finally:
        current.finish(ok)
    # Independent observation after the read snapshot/borrow has really ended.
    resource.authorize('phase-'+kind+'-release')


def read_snapshot(connection):
    from .live_session import current_session
    session = current_session()
    resource = None if session is None else getattr(session, '_admitted_runtime', None)
    current = None if resource is None else getattr(resource, '_phase', None)
    if current is None or current.kind != 'read' or not current.snapshot:
        return None
    return current.require(connection)
