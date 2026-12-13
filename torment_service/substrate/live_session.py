"""Qualified local/exclusive-host sessions. Never an authorization cache.

The owner retains one RO and one RW core connection. Logical owner, membership,
scope and eligibility reads still run. Full health/catalog qualification has a
bounded session lifetime; unexpected changes poison the session instead of
silently requalifying it. Standard hosts use operation-bounded thread ownership;
the existing fast-Solo owner retains its original session lifetime.
"""
from __future__ import annotations
from contextvars import ContextVar
from contextlib import contextmanager
from functools import wraps
import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
import sqlite3
import threading
import weakref

from .errors import SubstrateConfigurationError
from .live_cleanup import LiveCleanupError, LiveFilePin

_current = ContextVar('experimental_live_native_session', default=None)
# Selected only by the explicit local-session entrypoint.
_FAILED_CLEANUPS = set()  # keep partial startup failures explicitly reachable


def current_session():
    return _current.get()


from .home_ownership import HomeLock


class LiveCursor(sqlite3.Cursor):
    def execute(self, sql, parameters=()):
        c = self.connection
        command = sql.lstrip().split(None,1)[0].upper() if sql.strip() else ''
        cleanup = command == 'ROLLBACK' and c._session.failure is not None
        if not cleanup:
            c._check()
        elif threading.get_ident() != c._session.thread or c._session._closed:
            raise SubstrateConfigurationError('rollback belongs to another/closed owner')
        if command in {'BEGIN','SAVEPOINT','COMMIT','END'}:
            c._session.transaction_boundary(c, 'before', command)
        try:
            result = super().execute(sql, parameters)
            # Exhaust the statement so a retained cursor cannot hide external
            # commits behind an implicit SQLite read transaction. No results
            # are shared between operations; the existing consumer gets them.
            self._rows = super().fetchall() if self.description is not None else []
            self._offset = 0
            if command in {'BEGIN','COMMIT','END','ROLLBACK','RELEASE'} and not cleanup:
                c._session.transaction_boundary(c, 'after', command)
            return result
        except sqlite3.Error:
            c._session.invalidate('SQLite statement failure')
            raise

    def executemany(self, sql, parameters):
        self.connection._check()
        try:
            result = super().executemany(sql, parameters)
            self._rows, self._offset = [], 0
            return result
        except sqlite3.Error:
            self.connection._session.invalidate('SQLite batch failure')
            raise

    def executescript(self, *args, **kwargs):
        raise SubstrateConfigurationError('scripts are not an ordinary live operation')

    def fetchone(self):
        self.connection._check()
        if self._offset >= len(self._rows):
            return None
        row = self._rows[self._offset]
        self._offset += 1
        return row

    def fetchmany(self, *args):
        self.connection._check()
        size = args[0] if args else self.arraysize
        end = len(self._rows) if size < 0 else self._offset + size
        rows = self._rows[self._offset:end]
        self._offset += len(rows)
        return rows

    def fetchall(self):
        self.connection._check()
        rows = self._rows[self._offset:]
        self._offset = len(self._rows)
        return rows

    def __next__(self):
        row = self.fetchone()
        if row is None:
            raise StopIteration
        return row

    def close(self):
        self._rows, self._offset = [], 0
        return super().close()


class LiveConnection(sqlite3.Connection):
    """Private physical resource, borrowed only by existing bounded contexts."""
    _session = None
    _leases = 0
    _temporary_read_only = False

    def _check(self):
        if self._session is not None and not self._session._internal:
            self._session.require_alive()
            if self._leases <= 0:
                raise SubstrateConfigurationError('live connection has no bounded borrower')

    def cursor(self, factory=LiveCursor):
        self._check()
        if factory is not LiveCursor:
            raise SubstrateConfigurationError('foreign cursor factory refused')
        cursor = super().cursor(factory)
        self._cursors.add(cursor)
        return cursor

    def execute(self, sql, parameters=()):
        if (self._session is not None and self._session.failure is not None
                and sql.lstrip().upper().startswith('ROLLBACK')):
            if threading.get_ident() != self._session.thread or self._session._closed:
                raise SubstrateConfigurationError('rollback belongs to another/closed owner')
            return sqlite3.Connection.execute(self, sql, parameters)
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql, parameters):
        return self.cursor().executemany(sql, parameters)

    def executescript(self, *args, **kwargs):
        raise SubstrateConfigurationError('scripts are not an ordinary live operation')

    def commit(self):
        self._check()
        self._session.transaction_boundary(self, 'before', 'commit-method')
        try:
            result = super().commit()
            self._session.transaction_boundary(self, 'after', 'commit-method')
            return result
        except sqlite3.Error:
            self._session.invalidate('SQLite commit failure')
            raise

    def rollback(self):
        # Cleanup must remain possible after invalidation.
        return super().rollback()

    def set_authorizer(self, callback):
        raise SubstrateConfigurationError('live owner owns its SQL policy')

    def close(self):
        if self._session is None:
            return super().close()
        if threading.get_ident() != self._session.thread:
            raise SubstrateConfigurationError('live connection cannot cross threads')
        if self._leases <= 0:
            if self._session._closed:
                return
            raise SubstrateConfigurationError('unbalanced live connection release')
        self._leases -= 1
        if self._leases == 0:
            errors = []
            for cursor in tuple(self._cursors):
                try:cursor.close()
                except BaseException as error:errors.append(('borrow cursor',error))
            try:in_transaction=self.in_transaction
            except BaseException as error:
                errors.append(('borrow transaction state',error));in_transaction=False
            if in_transaction:
                try:super().rollback()
                except BaseException as error:errors.append(('borrow rollback',error))
                errors.append(('open transaction',SubstrateConfigurationError('live operation left a transaction open')))
            try:
                if errors:
                    self._session.invalidate('borrow cleanup failed')
                if self._temporary_read_only and not self._session.failure:
                    self._session._internal = True
                    try:
                        sqlite3.Connection.execute(self,'PRAGMA query_only=OFF')
                        self._temporary_read_only = False
                    finally:
                        self._session._internal = False
                    self._session.guard()
            finally:
                self._session.finish_failed_operation()
            if errors:
                released=self._session._closed and (self._session.home_lock is None or self._session.home_lock.handle is None)
                raise LiveCleanupError(errors,released=released,session=self._session)

    def __enter__(self):
        self._check()
        return self

    def __exit__(self, kind, value, tb):
        if kind is None:
            self.commit()
        else:
            self.rollback()
        return False


class LiveSession:
    def __init__(self, path, *, expected_core_id=None, home_lock=None, manage_home_lock=True,
                 execution_policy='fast-solo'):
        if execution_policy not in ('standard', 'fast-solo'):
            raise SubstrateConfigurationError('unsupported retained execution policy')
        self.execution_policy = execution_policy
        self.path = Path(path).resolve(strict=True)
        self.thread = threading.get_ident()
        self._internal = True
        self._closed = False
        self.failure = None
        self.home_lock = home_lock
        self._manage_home_lock = manage_home_lock
        self._operation_depth = 0
        self._draining = False
        self._on_failure = None
        self._clean_close_callback = None
        self.cleanup_errors = []
        self.connections = {}
        self.pin = LiveFilePin(self.path)
        self._token = None
        self.schema = None
        self.qualification = None
        self.statistics = dict(guards=0, schema_reuses=0, runtime_reuses=0,
                               borrows_ro=0, borrows_rw=0, full_qualifications=0)
        if current_session() is not None:
            raise SubstrateConfigurationError('one local character session per owner thread')
        try:
            self.pin.__enter__()
            from .runtime_qualification import qualify_runtime
            self.qualification = qualify_runtime()
            self.engine = (sqlite3.sqlite_version, sqlite3.version, sqlite3.connect)
            from ..diagnostic_query_timing import sqlite_connect
            for mode in ('rw','ro'):
                c = sqlite_connect(f'{self.path.as_uri()}?mode={mode}',uri=True,
                    isolation_level=None,check_same_thread=True,factory=LiveConnection)
                c._session, c._leases, c._cursors = self, 0, weakref.WeakSet()
                self.connections[mode] = c
                if mode == 'rw':
                    from .connection import _configure_connection
                    _configure_connection(c,busy_timeout_ms=1000)
                else:
                    c.execute('PRAGMA foreign_keys=ON')
                    c.execute('PRAGMA query_only=ON')
                    c.execute('PRAGMA busy_timeout=1000')
                from .schema import validate_schema
                metadata = validate_schema(c)
                if self.schema is None:
                    self.schema = metadata
                elif metadata != self.schema:
                    raise SubstrateConfigurationError('live readers disagree on core schema')
                if expected_core_id is not None and metadata.core_id != expected_core_id.bytes:
                    raise SubstrateConfigurationError('live owner core identity differs')
                self.statistics['full_qualifications'] += 1
            self.version = self._version()
            self._connection_identities = dict(self.connections)
            self._write_scope = None
            for mode,c in self.connections.items():
                sqlite3.Connection.set_authorizer(c,self._authorizer(mode))
            self._internal = False
            self._token = _current.set(self)
            self.guard()
        except BaseException as startup_error:
            self.invalidate('live session startup failed')
            self._dispose(release_lock=self._manage_home_lock)
            startup_error.session = self
            raise

    def _authorizer(self, mode):
        ddl = {getattr(sqlite3,n) for n in (
            'SQLITE_CREATE_INDEX','SQLITE_CREATE_TABLE','SQLITE_CREATE_TEMP_INDEX',
            'SQLITE_CREATE_TEMP_TABLE','SQLITE_CREATE_TEMP_TRIGGER','SQLITE_CREATE_TEMP_VIEW',
            'SQLITE_CREATE_TRIGGER','SQLITE_CREATE_VIEW','SQLITE_DROP_INDEX','SQLITE_DROP_TABLE',
            'SQLITE_DROP_TEMP_INDEX','SQLITE_DROP_TEMP_TABLE','SQLITE_DROP_TEMP_TRIGGER',
            'SQLITE_DROP_TEMP_VIEW','SQLITE_DROP_TRIGGER','SQLITE_DROP_VIEW','SQLITE_ALTER_TABLE',
            'SQLITE_ATTACH','SQLITE_DETACH','SQLITE_REINDEX')}
        def authorize(action, arg1, arg2, database, trigger):
            if self._internal:
                return sqlite3.SQLITE_OK
            if (self._write_scope is not None and action in
                    {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE}
                    and (arg1, action) not in self._write_scope):
                self.invalidate('write outside the active collective publication')
                return sqlite3.SQLITE_DENY
            # The ordinary chat-step reader deliberately narrows its freshly
            # opened receipt connection to query-only. Preserve that operation
            # boundary on a retained writer, then restore its configured mode
            # only when that sole borrower has finished without a transaction.
            if action == sqlite3.SQLITE_PRAGMA and str(arg1).lower() == 'query_only' and str(arg2).lower() in {'on','1','true'}:
                c = self.connections[mode]
                if mode == 'rw' and c._leases == 1 and not c.in_transaction:
                    c._temporary_read_only = True
                    return sqlite3.SQLITE_OK
                if mode == 'ro' and not c.in_transaction:
                    return sqlite3.SQLITE_OK
            read_argument_pragmas = {'table_info','table_xinfo','index_info','index_xinfo',
                                    'index_list','foreign_key_list','foreign_key_check',
                                    'integrity_check','quick_check'}
            if action in ddl or (action == sqlite3.SQLITE_PRAGMA and arg2 is not None
                    and str(arg1).lower() not in read_argument_pragmas):
                self.invalidate('maintenance/configuration attempted in healthy session: '+str((action,arg1,arg2)))
                return sqlite3.SQLITE_DENY
            if mode == 'ro' and action in {sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE}:
                self.invalidate('write attempted through readonly resource')
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        return authorize

    def require_alive(self):
        if threading.get_ident() != self.thread or self._closed or self.failure:
            raise SubstrateConfigurationError('live session unavailable: '+str(self.failure or 'closed/thread'))

    def require_owned(self):
        """Cheap identity/capability check; not a mutable database observation."""
        self.require_alive()
        if (current_session() is not self or not self.pin._active
                or self.pin._thread != threading.get_ident() or self.pin.path != self.path
                or self.engine != (sqlite3.sqlite_version, sqlite3.version, sqlite3.connect)
                or self.home_lock is not None and self.home_lock.handle is None
                or set(self.connections) != set(self._connection_identities)
                or any(self.connections[k] is not c or c._session is not self
                       for k, c in self._connection_identities.items())):
            self.invalidate('retained physical connection or owner binding changed')
            raise SubstrateConfigurationError(self.failure)

    @contextmanager
    def restrict_writes(self, tables):
        """Retain STORAGE-01A's lexical SQL write surface on the host connection."""
        self.require_owned()
        if self._write_scope is not None:
            raise SubstrateConfigurationError('nested collective SQL write scope')
        self._write_scope = {(table, action) for table in tables for action in
                             (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE)}
        self._write_scope.add(('operations', sqlite3.SQLITE_INSERT))
        # Reinstall to invalidate SQLite's prepared authorization decisions.
        for mode,c in self.connections.items():
            sqlite3.Connection.set_authorizer(c,self._authorizer(mode))
        try:yield
        finally:
            self._write_scope = None
            for mode,c in self.connections.items():
                sqlite3.Connection.set_authorizer(c,self._authorizer(mode))

    def invalidate(self, reason):
        self.failure = self.failure or reason

    @contextmanager
    def operation(self):
        try:
            self.require_alive()
        except BaseException:
            self.finish_failed_operation()
            raise
        outer = self._operation_depth == 0
        if outer:self._operation_token = object()
        self._operation_depth += 1
        try:
            yield self
            if self.failure:
                raise SubstrateConfigurationError('live operation was invalidated: '+str(self.failure))
        finally:
            try:
                resource=getattr(self,'_admitted_runtime',None)
                if outer and resource is not None:resource.finish_operation(self._operation_token)
            finally:
                self._operation_depth -= 1
                if outer:self._operation_token = None
                self.finish_failed_operation()

    def finish_failed_operation(self):
        # Never tear down from SQL's authorizer/statement callback. Its bounded
        # borrower or outer runtime call owns the safe unwind point.
        if (not self.failure or self._internal or self._draining
                or self._operation_depth or threading.get_ident()!=self.thread
                or any(c._leases for c in self.connections.values())):
            return
        self._draining = True
        try:
            if self._on_failure is not None:
                self._on_failure()
            else:
                self.close()
        finally:
            self._draining = False

    def _version(self):
        # The sole writer's own commits do NOT advance its data_version.
        # External commits do, including a commit interleaved with our own save.
        c = self.connections['rw']
        return (sqlite3.Connection.execute(c,'PRAGMA main.data_version').fetchone()[0],
                sqlite3.Connection.execute(c,'PRAGMA main.schema_version').fetchone()[0])

    def namespace_boundary(self, label):
        """A fresh full observation at a named release/effect boundary."""
        self.guard()
        resource = getattr(self,'_admitted_runtime',None)
        if resource is not None:resource.authorize(label)

    def transaction_boundary(self, connection, position, command):
        resource = getattr(self, '_admitted_runtime', None)
        label = 'transaction-'+position+':'+command
        if resource is None or not resource.phase_enabled:
            return self.namespace_boundary(label)
        # All 5X full transaction guards remain, including private snapshots.
        self.guard()
        if resource._checking or resource._auditing or self._internal:
            return
        current = resource._phase
        if current is not None:
            current.require(connection)
            if current.kind == 'read':
                return  # explicit phase admission and fresh post-snapshot release
        else:
            # A retained low-level entry without a phase still needs a bounded
            # operation and full current authorization, never an ambient bypass.
            resource.require()
        if (position == 'after' and command == 'BEGIN'
                or position == 'before' and command in {'COMMIT','END','commit-method'}):
            if connection is not self.connections['rw'] or not connection.in_transaction:
                raise SubstrateConfigurationError('business authorization requires its actual writer transaction')
            resource.authorize(label)

    def guard(self, *, namespace=True):
        if self._internal:
            return
        try:
            self.require_owned()
            self.statistics['guards'] += 1
            if self.home_lock is not None and self.home_lock.handle is None:
                raise SubstrateConfigurationError('home ownership was lost')
            if namespace:
                self.pin.verify_path(self.path)
            elif (not self.pin._active or self.pin._thread != threading.get_ident()
                    or self.pin.path != self.path):
                raise SubstrateConfigurationError('live namespace pin is expired or belongs to another owner/path')
            if self.engine != (sqlite3.sqlite_version,sqlite3.version,sqlite3.connect):
                raise SubstrateConfigurationError('loaded SQLite witness changed')
            if self._version() != self.version:
                raise SubstrateConfigurationError('external database or schema change')
            for mode,c in self.connections.items():
                if sqlite3.Connection.execute(c,'PRAGMA foreign_keys').fetchone()[0] != 1:
                    raise SubstrateConfigurationError('foreign-key enforcement changed')
            if sqlite3.Connection.execute(self.connections['ro'],'PRAGMA query_only').fetchone()[0] != 1:
                raise SubstrateConfigurationError('read-only resource changed')
            writer = self.connections['rw']
            if sqlite3.Connection.execute(writer,'PRAGMA query_only').fetchone()[0] != int(writer._temporary_read_only):
                raise SubstrateConfigurationError('writer query-only policy changed')
        except BaseException as exc:
            if threading.get_ident()==self.thread and not self._closed:
                self.invalidate(str(exc))
            raise
        finally:
            self.finish_failed_operation()

    def borrow(self, path, mode):
        if Path(path).resolve(strict=True) != self.path:
            return None
        self.guard()
        c = self.connections[mode]
        if c.in_transaction:
            from .admitted_phase import read_snapshot
            if read_snapshot(c) is None:
                self.invalidate('nested resource acquisition during transaction')
                raise SubstrateConfigurationError('live borrow during an active transaction')
        c._leases += 1
        self.statistics['borrows_'+mode] += 1
        return c

    def on_clean_close(self, callback):
        """Publish host state only after terminal qualification, while resources are held."""
        self.guard()
        if self._operation_depth or any(c._leases for c in self.connections.values()) or self._clean_close_callback is not None:
            raise SubstrateConfigurationError('clean-close publication requires an idle qualified session')
        self._clean_close_callback = callback

    def close(self, *, release_lock=None):
        if threading.get_ident()!=self.thread:
            raise SubstrateConfigurationError('live cleanup belongs to its owner thread')
        release_lock = self._manage_home_lock if release_lock is None else release_lock
        if self._closed:
            if release_lock:self.release_home_lock()
            return
        if self._operation_depth or any(c._leases for c in self.connections.values()):
            self.invalidate('close attempted inside an active operation')
            raise SubstrateConfigurationError('live operation must unwind before cleanup')
        error = None
        previous_draining = self._draining
        self._draining = True
        try:
            if self.failure:
                return  # finally still releases; no claim of a healthy close
            self.guard()
            self._internal = True
            resource = getattr(self,'_admitted_runtime',None)
            audit_error = None
            if resource is not None:
                try:resource.audit()
                except BaseException as exc:audit_error=exc
            from .schema import validate_schema
            from ..diagnostic_query_timing import sqlite_connect
            # The terminal full scan gets a fresh SQLite pager; a scan through
            # an old retained pager is not a fresh view of raw file damage.
            fresh = sqlite_connect(f'{self.path.as_uri()}?mode=ro',uri=True,
                isolation_level=None,check_same_thread=True)
            try:
                fresh.execute('PRAGMA foreign_keys=ON')
                fresh.execute('PRAGMA query_only=ON')
                fresh.execute('PRAGMA busy_timeout=1000')
                if validate_schema(fresh).core_id != self.schema.core_id:
                    raise SubstrateConfigurationError('terminal core identity changed')
                self.statistics['full_qualifications'] += 1
                from .local_receipt_audit import audit_all
                from .ids import native_id_from_bytes
                audit_all(fresh,native_id_from_bytes(self.schema.core_id),
                          None if resource is None else resource.runtime)
            finally:
                fresh.close()
            if audit_error is not None:raise audit_error
            callback, self._clean_close_callback = self._clean_close_callback, None
            if callback is not None:
                callback()
        except BaseException as exc:
            error = exc
            self.invalidate('terminal qualification failed')
        finally:
            try:self._dispose(release_lock=release_lock)
            finally:self._draining = previous_draining
        if error:
            raise error

    def release_home_lock(self):
        if not self._closed:
            raise SubstrateConfigurationError('core resources are not confirmed released')
        if self.home_lock is not None:
            try:
                self.home_lock.allow_owner_release()
                self.home_lock.close()
            except BaseException as error:
                self.cleanup_errors.append(('home lock',error))
                _FAILED_CLEANUPS.add(self)
                raise LiveCleanupError([('home lock',error)],released=False,session=self) from error
        _FAILED_CLEANUPS.discard(self)

    def _rollback_connection(self,c):sqlite3.Connection.rollback(c)
    def _close_connection(self,c):sqlite3.Connection.close(c)

    def _dispose(self, *, release_lock=None):
        if threading.get_ident()!=self.thread:
            raise SubstrateConfigurationError('live cleanup belongs to its owner thread')
        release_lock = self._manage_home_lock if release_lock is None else release_lock
        if self._operation_depth or any(c._leases for c in self.connections.values()):
            raise SubstrateConfigurationError('cannot dispose an in-use live resource')
        self._internal = True
        errors = []
        for mode,c in tuple(self.connections.items()):
            for cursor in tuple(c._cursors):
                try:cursor.close()
                except BaseException as error:errors.append(('cursor',error))
            try:
                self._rollback_connection(c)
            except BaseException as error:errors.append(('rollback',error))
            try:self._close_connection(c)
            except BaseException as error:errors.append(('connection',error))
            else:del self.connections[mode]
        # Retain the namespace pin while any core handle's release is unknown.
        if not self.connections:
            try:self.pin.close()
            except BaseException as error:errors.append(('pin',error))
        self._closed = not self.connections and not self.pin._handles
        if self._closed:
            if self._token is not None:
                _current.reset(self._token);self._token = None
            if release_lock:
                try:self.release_home_lock()
                except BaseException as error:errors.append(('home lock',error))
        released = self._closed and (not release_lock or self.home_lock is None or self.home_lock.handle is None)
        if released:_FAILED_CLEANUPS.discard(self)
        else:_FAILED_CLEANUPS.add(self)
        self._internal = False
        if errors:
            self.failure = self.failure or 'resource cleanup failed'
            self.cleanup_errors.extend(errors)
            raise LiveCleanupError(errors,released=released,session=self) from errors[0][1]


def qualified_session(connection=None, *, namespace=True):
    session = current_session()
    if session is None or session._internal:
        return None
    if connection is not None and connection not in session.connections.values():
        return None
    session.guard(namespace=namespace)
    return session


def namespace_boundary(label):
    """Only the experimental live owner participates; never authorizes use."""
    session = current_session()
    if session is not None:
        session.namespace_boundary(label)


def expire_authority_on_failure(function):
    @wraps(function)
    def checked(owner, *args, **kwargs):
        session = getattr(owner, '_live_session', None)
        if session is None:
            return function(owner, *args, **kwargs)
        with session.operation():
            try:return function(owner, *args, **kwargs)
            except BaseException:
                session.invalidate('fresh authority recovery refused')
                raise
    return checked
