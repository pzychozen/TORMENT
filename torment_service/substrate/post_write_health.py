"""Experimental health proof for one private post-write constructor group.

This is not an authority cache.  Callers retain all logical checks, and the
context forces a new scan before releasing the constructed dependencies.
"""
from __future__ import annotations

from contextvars import ContextVar
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sqlite3
import threading

from .errors import SubstrateConfigurationError


_current = ContextVar("private_post_write_health", default=None)
_READ_ATTRIBUTES = 0x0080
_SHARE_READ_WRITE = 0x00000001 | 0x00000002
_OPEN_EXISTING = 3
_BACKUP_SEMANTICS = 0x02000000
_OPEN_REPARSE_POINT = 0x00200000
_REPARSE_POINT = 0x400
_DIRECTORY = 0x10
_INVALID_HANDLE = ctypes.c_void_p(-1).value


class _FileIdInfo(ctypes.Structure):
    _fields_ = [("volume", ctypes.c_ulonglong), ("identifier", ctypes.c_ubyte * 16)]


class _FileInfo(ctypes.Structure):
    _fields_ = [
        ("attributes", wintypes.DWORD),
        ("creation", wintypes.FILETIME),
        ("access", wintypes.FILETIME),
        ("write", wintypes.FILETIME),
        ("volume", wintypes.DWORD),
        ("size_high", wintypes.DWORD), ("size_low", wintypes.DWORD),
        ("links", wintypes.DWORD),
        ("index_high", wintypes.DWORD), ("index_low", wintypes.DWORD),
    ]


def _kernel32():
    if os.name != "nt":
        raise SubstrateConfigurationError("post-write health pin requires Windows")
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    api.CreateFileW.restype = wintypes.HANDLE
    api.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(_FileInfo)]
    api.GetFileInformationByHandle.restype = wintypes.BOOL
    api.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int,
        ctypes.c_void_p, wintypes.DWORD]
    api.GetFileInformationByHandleEx.restype = wintypes.BOOL
    api.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
        wintypes.DWORD, wintypes.DWORD]
    api.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    api.CloseHandle.restype = wintypes.BOOL
    return api


def _normal_path(path):
    text = os.path.normpath(str(path))
    if text.startswith("\\\\?\\"):
        text = text[4:]
    return os.path.normcase(text)


class WindowsCoreFilePin:
    """Pin a resolved local file and its directory chain before SQLite opens.

    Handles deny DELETE sharing, including for the ancestors, so a successful
    path-qualified open cannot silently cross a rename/replacement.  The file
    remains shareable for ordinary SQLite reads/writes.  This is not a lock on
    file contents and does not claim continuous damage detection.
    """

    def __init__(self, path):
        self.path = Path(path).expanduser().resolve(strict=True)
        if not self.path.is_file() or self.path.suffix.lower() != ".db":
            raise SubstrateConfigurationError("health pin requires an existing core file")
        if self.path.drive.startswith("\\\\"):
            raise SubstrateConfigurationError("health pin requires a local Windows volume")
        self._api = _kernel32()
        self._thread = threading.get_ident()
        self._handles = []
        self._active = False
        self._used = False
        self._connection = None

    def _open(self, path, directory):
        flags = _OPEN_REPARSE_POINT | (_BACKUP_SEMANTICS if directory else 0)
        handle = self._api.CreateFileW(str(path), _READ_ATTRIBUTES,
            _SHARE_READ_WRITE, None, _OPEN_EXISTING, flags, None)
        if handle == _INVALID_HANDLE:
            raise ctypes.WinError(ctypes.get_last_error())
        return handle

    def _info(self, handle):
        info, identity = _FileInfo(), _FileIdInfo()
        if not self._api.GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not self._api.GetFileInformationByHandleEx(handle, 18,
                ctypes.byref(identity), ctypes.sizeof(identity)):
            raise ctypes.WinError(ctypes.get_last_error())
        buffer = ctypes.create_unicode_buffer(32768)
        size = self._api.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0)
        if not size or size >= len(buffer):
            raise ctypes.WinError(ctypes.get_last_error())
        if info.attributes & _REPARSE_POINT:
            raise SubstrateConfigurationError("health pin refuses a reparse component")
        key = (int(identity.volume), bytes(identity.identifier))
        stamp = (int(info.size_high) << 32 | int(info.size_low),
            int(info.write.dwHighDateTime) << 32 | int(info.write.dwLowDateTime))
        return key, stamp, _normal_path(buffer.value), bool(info.attributes & _DIRECTORY)

    def __enter__(self):
        if self._used or threading.get_ident() != self._thread:
            raise SubstrateConfigurationError("health pin cannot be reused or cross threads")
        self._used = True
        try:
            paths = list(reversed(self.path.parents)) + [self.path]
            for path in paths:
                directory = path != self.path
                handle = self._open(path, directory)
                try:
                    identity, _stamp, final_path, actual_directory = self._info(handle)
                    if final_path != _normal_path(path) or directory != actual_directory:
                        raise SubstrateConfigurationError("health pin path identity is inconsistent")
                except BaseException:
                    self._api.CloseHandle(handle)
                    raise
                self._handles.append((path, handle, identity, directory))
            self._active = True
            return self
        except BaseException:
            self.close()
            raise

    def verify_path(self, path):
        if not self._active or threading.get_ident() != self._thread:
            raise SubstrateConfigurationError("health file pin is expired or on another thread")
        if _normal_path(Path(path).resolve(strict=True)) != _normal_path(self.path):
            raise SubstrateConfigurationError("health file pin belongs to another path")
        stamp = None
        for expected_path, handle, expected_identity, directory in self._handles:
            identity, current_stamp, final_path, actual_directory = self._info(handle)
            if (identity != expected_identity or final_path != _normal_path(expected_path)
                    or actual_directory != directory):
                raise SubstrateConfigurationError("pinned file identity changed")
            # Reopen the name as well: a held handle alone proves only its own
            # identity, not the current directory entry.
            check = self._open(expected_path, directory)
            try:
                named_identity, _named_stamp, named_path, named_directory = self._info(check)
                if (named_identity != identity or named_path != final_path
                        or named_directory != directory):
                    raise SubstrateConfigurationError("pinned name no longer denotes the same file")
            finally:
                self._api.CloseHandle(check)
            if not directory:
                stamp = current_stamp
        return stamp

    def bind(self, connection):
        if self._connection is not None or not isinstance(connection, PostWriteHealthConnection):
            raise SubstrateConfigurationError("pin requires one new guarded SQLite connection")
        self.verify_path(self.path)
        main = [row for row in connection.execute("PRAGMA database_list") if row[1] == "main"]
        if len(main) != 1 or _normal_path(main[0][2]) != _normal_path(self.path):
            raise SubstrateConfigurationError("SQLite main database does not match the pinned file")
        self._connection = connection
        connection._post_write_pin = self
        self.verify(connection)

    def verify(self, connection):
        if connection is not self._connection:
            raise SubstrateConfigurationError("health pin belongs to another live connection")
        stamp = self.verify_path(self.path)
        main = [row for row in connection.execute("PRAGMA database_list") if row[1] == "main"]
        if len(main) != 1 or _normal_path(main[0][2]) != _normal_path(self.path):
            raise SubstrateConfigurationError("live SQLite database path changed")
        return stamp

    @property
    def file_identity(self):
        if not self._active:
            raise SubstrateConfigurationError("health pin is closed")
        volume, identifier = self._handles[-1][2]
        return {"volume_serial": volume, "file_id_hex": identifier.hex()}

    def close(self):
        if self._connection is not None:
            context = getattr(self._connection, "_post_write_health", None)
            if context is not None:
                context.invalidate("file pin closed inside group")
        self._active = False
        for _path, handle, _identity, _directory in reversed(self._handles):
            self._api.CloseHandle(handle)
        self._handles.clear()

    def __exit__(self, exc_type, exc, traceback):
        self.close()
        return False


class PostWriteHealthCursor(sqlite3.Cursor):
    def _invoke(self, method, *args, **kwargs):
        context = getattr(self.connection, "_post_write_health", None)
        if context is not None:
            context._require_connection(self.connection)
        try:
            return method(*args, **kwargs)
        except StopIteration:
            raise
        except BaseException as error:
            if context is not None:
                context.invalidate(error)
            raise

    def execute(self, *args, **kwargs):
        return self._invoke(super().execute, *args, **kwargs)

    def executemany(self, *args, **kwargs):
        return self._invoke(super().executemany, *args, **kwargs)

    def executescript(self, *args, **kwargs):
        self.connection._forbid_group_change("executescript")
        return self._invoke(super().executescript, *args, **kwargs)

    def fetchone(self):
        return self._invoke(super().fetchone)

    def fetchmany(self, *args, **kwargs):
        return self._invoke(super().fetchmany, *args, **kwargs)

    def fetchall(self):
        return self._invoke(super().fetchall)

    def __next__(self):
        return self._invoke(super().__next__)


class PostWriteHealthConnection(sqlite3.Connection):
    """Connection hooks are dormant outside the single constructor group."""
    _post_write_health = None
    _post_write_pin = None
    _external_authorizer = None

    def __setattr__(self, name, value):
        if name in {"isolation_level", "row_factory", "text_factory"}:
            self._forbid_group_change("connection configuration " + name)
        return super().__setattr__(name, value)

    def __enter__(self):
        self._forbid_group_change("connection transaction context")
        return super().__enter__()

    def __exit__(self, *args):
        self._forbid_group_change("connection transaction context exit")
        return super().__exit__(*args)

    def cursor(self, factory=PostWriteHealthCursor):
        if self._post_write_health is not None and factory is not PostWriteHealthCursor:
            self._forbid_group_change("untracked cursor factory")
        return super().cursor(factory)

    def execute(self, *args, **kwargs):
        return self.cursor().execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        return self.cursor().executemany(*args, **kwargs)

    def executescript(self, *args, **kwargs):
        return self.cursor().executescript(*args, **kwargs)

    def _forbid_group_change(self, name):
        if self._post_write_health is not None:
            self._post_write_health.invalidate("read-only group attempted " + name)
            raise SubstrateConfigurationError("post-write health group is read-only: " + name)

    def commit(self):
        self._forbid_group_change("commit")
        return super().commit()

    def rollback(self):
        self._forbid_group_change("rollback")
        return super().rollback()

    def close(self):
        if self._post_write_health is not None:
            self._post_write_health.invalidate("connection closed inside group")
        return super().close()

    def set_authorizer(self, callback):
        self._forbid_group_change("authorizer replacement")
        result = super().set_authorizer(callback)
        self._external_authorizer = callback
        return result

    def set_trace_callback(self, callback):
        self._forbid_group_change("trace callback replacement")
        return super().set_trace_callback(callback)

    def deserialize(self, *args, **kwargs):
        self._forbid_group_change("deserialize")
        return super().deserialize(*args, **kwargs)

    def backup(self, *args, **kwargs):
        self._forbid_group_change("backup callback/effect")
        return super().backup(*args, **kwargs)

    def blobopen(self, *args, **kwargs):
        if not kwargs.get("readonly", False):
            self._forbid_group_change("writable blob")
        return super().blobopen(*args, **kwargs)


class PostWriteHealthContext:
    """Exact live connection, lexical proof, forced successful final scan."""
    def __init__(self, connection, pin, scan_callable):
        if not isinstance(connection, PostWriteHealthConnection) or type(pin) is not WindowsCoreFilePin:
            raise SubstrateConfigurationError("post-write health requires its verified connection and pin")
        if not callable(scan_callable):
            raise TypeError("health scan callback is required")
        self._connection, self._pin, self._scan_callable = connection, pin, scan_callable
        self._thread = threading.get_ident()
        self._active = self._used = False
        self._failed = None
        self._validated_version = None
        self._scan_seen = False
        self.scans = self.reuses = self.invalidations = 0

    def invalidate(self, reason):
        self._validated_version = None
        if self._failed is None:
            self._failed = str(reason)
        self.invalidations += 1

    def _require_connection(self, connection):
        if (not self._active or connection is not self._connection
                or threading.get_ident() != self._thread or self._failed is not None):
            if self._active and self._failed is None:
                self.invalidate("foreign connection or thread attempted health reuse")
            raise SubstrateConfigurationError("post-write health context is failed, expired or foreign")

    def __enter__(self):
        if self._used or _current.get() is not None or self._connection._post_write_health is not None:
            raise SubstrateConfigurationError("post-write health context cannot be nested or reused")
        if threading.get_ident() != self._thread or self._connection.in_transaction:
            raise SubstrateConfigurationError("post-write health group requires its idle owning thread")
        self._pin.verify(self._connection)
        self._used = self._active = True
        self._connection._post_write_health = self
        self._token = _current.set(self)
        try:
            sqlite3.Connection.set_authorizer(self._connection, self._authorize)
        except BaseException:
            self._active = False
            self._connection._post_write_health = None
            _current.reset(self._token)
            raise
        return self

    def _authorize(self, action, arg1, arg2, database, source):
        reads = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
            getattr(sqlite3, "SQLITE_RECURSIVE", -1)}
        allowed = action in reads
        if action == sqlite3.SQLITE_PRAGMA:
            name = str(arg1 or "").lower()
            no_argument = {"foreign_keys", "data_version", "schema_version", "database_list",
                "journal_mode", "synchronous", "busy_timeout", "compile_options", "user_version"}
            table_argument = {"table_info", "table_xinfo", "table_list", "index_info",
                "index_xinfo", "index_list", "foreign_key_list", "foreign_key_check", "integrity_check"}
            allowed = name in table_argument or (name in no_argument and arg2 is None)
        if not allowed or self._failed is not None:
            self.invalidate("SQL mutation/transaction/unsupported action inside read-only health group")
            return sqlite3.SQLITE_DENY
        callback = self._connection._external_authorizer
        return sqlite3.SQLITE_OK if callback is None else callback(action, arg1, arg2, database, source)

    def _version(self):
        self._require_connection(self._connection)
        if self._connection.in_transaction:
            self.invalidate("transaction appeared inside read-only health group")
            raise SubstrateConfigurationError("post-write health group entered a transaction")
        stamp = self._pin.verify(self._connection)
        return (int(self._connection.execute("PRAGMA main.data_version").fetchone()[0]),
            int(self._connection.execute("PRAGMA main.schema_version").fetchone()[0]),
            self._connection.total_changes, stamp)

    def require_integrity(self, connection, scan_callable=None, *, force=False):
        self._require_connection(connection)
        callback = self._scan_callable if scan_callable is None else scan_callable
        try:
            before = self._version()
            if not force and self._validated_version == before:
                self.reuses += 1
                return
            self._validated_version = None
            callback(connection)
            self.scans += 1
            self._scan_seen = True
            after = self._version()
            if before == after:
                self._validated_version = after
            elif force:
                raise SubstrateConfigurationError("database changed during final post-write health scan")
        except BaseException as error:
            self.invalidate(error)
            raise

    def __exit__(self, exc_type, exc, traceback):
        try:
            if exc_type is not None:
                self.invalidate(exc)
            else:
                if not self._scan_seen:
                    raise SubstrateConfigurationError("post-write group did not establish an entry scan")
                self.require_integrity(self._connection, force=True)
        finally:
            self._active = False
            self._validated_version = None
            self._connection._post_write_health = None
            _current.reset(self._token)
            try:
                sqlite3.Connection.set_authorizer(self._connection, self._connection._external_authorizer)
            except sqlite3.Error:
                if exc_type is None and self._failed is None:
                    raise
        return False


def current_post_write_health(connection):
    context = _current.get()
    if context is not None:
        context._require_connection(connection)
    return context


# STORAGE-03 extends the existing lexical health proof to the independent
# connections used by one native application operation. Only the existing full
# SQLite/FK integrity pair is shared. Catalogue, connection and current authority
# checks retain their owners. An idle reader observes committed database changes.
_physical_current = ContextVar('native_physical_integrity_lifetime', default=None)


class IntegrityCursor(PostWriteHealthCursor):
    _pending_rows = False

    def execute(self, *args, **kwargs):
        result = super().execute(*args, **kwargs)
        self._pending_rows = self.description is not None
        return result

    def executemany(self, *args, **kwargs):
        result = super().executemany(*args, **kwargs)
        self._pending_rows = self.description is not None
        return result

    def fetchone(self):
        row = super().fetchone()
        if row is None:self._pending_rows = False
        return row

    def fetchmany(self, *args):
        rows = super().fetchmany(*args)
        if not rows:self._pending_rows = False
        return rows

    def fetchall(self):
        rows = super().fetchall();self._pending_rows = False
        return rows

    def __next__(self):
        try:return super().__next__()
        except StopIteration:
            self._pending_rows = False
            raise

    def close(self):
        self._pending_rows = False
        return super().close()


class IntegrityConnection(PostWriteHealthConnection):
    """Track unfinished readers; never reuse a committed proof for a snapshot."""
    _integrity_lifetime = None
    _integrity_closed = False

    def cursor(self, factory=IntegrityCursor):
        if factory is not IntegrityCursor:
            # This connection cannot prove an untracked cursor's snapshot.
            self._integrity_untracked = True
        result = super().cursor(factory)
        if not hasattr(self, '_integrity_cursors'):
            import weakref
            self._integrity_cursors = weakref.WeakSet()
        self._integrity_cursors.add(result)
        return result

    def close(self):
        result = super().close();self._integrity_closed = True
        return result


class PhysicalIntegrityLifetime:
    """Pinned physical evidence for one operation, not an authority capability.

    Reuse requires the same file, an idle tracked consumer and an unchanged
    observer data/schema version plus main/WAL file stamps. An owned or foreign
    commit invalidates equally. The original SQLite/FK pair is one health fact;
    no receipt, owner, source permission or retrieved row is cached.
    Successful exit always scans a newly opened pager before releasing the pin.
    """
    def __init__(self, root, path):
        self.root,self.path = Path(root).resolve(),Path(path).resolve(strict=True)
        self.thread = threading.get_ident()
        self.active = self.scanning = False
        self.failed = None
        self.stamp = None
        self.connections = []
        self.statistics = dict(scans=0,reuses=0,invalidations=0,terminal_scans=0,snapshot_fallbacks=0)

    def require_active(self):
        if not self.active or self.thread != threading.get_ident() or self.failed:
            raise SubstrateConfigurationError('physical integrity lifetime is expired, foreign or failed')

    def invalidate(self, reason):
        self.failed = self.failed or str(reason)
        if hasattr(self,'proof'):self.proof._validated_version = None

    def _stamp(self):
        stamp = self.pin.verify_path(self.path)
        wal = Path(str(self.path)+'-wal')
        if wal.is_symlink():raise SubstrateConfigurationError('core WAL is a symlink')
        try:
            s = wal.stat();wal_stamp = (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)
        except FileNotFoundError:wal_stamp = None
        return stamp,wal_stamp

    def __enter__(self):
        from .live_cleanup import LiveFilePin
        from ..diagnostic_query_timing import sqlite_connect
        from .schema import RootRecoveryIntegrityContext
        self.pin = LiveFilePin(self.path)
        self.observer = None
        try:
            self.pin.__enter__()
            self.observer = sqlite_connect(self.path.as_uri()+'?mode=ro',uri=True,isolation_level=None,check_same_thread=True)
            self.observer.execute('PRAGMA foreign_keys=ON')
            self.observer.execute('PRAGMA query_only=ON')
            self.observer.execute('PRAGMA busy_timeout=1000')
            self.proof = RootRecoveryIntegrityContext(self.observer)
            self.proof.__enter__()
            self.active = True
            self.token = _physical_current.set(self)
            return self
        except BaseException:
            if self.observer is not None:self.observer.close()
            self.pin.close()
            raise

    def bind(self, connection):
        self.require_active()
        if type(connection) is not IntegrityConnection:
            raise SubstrateConfigurationError('physical proof requires its tracked connection')
        self._stamp()
        main = [r for r in connection.execute('PRAGMA database_list') if r[1]=='main']
        if len(main)!=1 or _normal_path(main[0][2])!=_normal_path(self.path):
            raise SubstrateConfigurationError('physical proof connection belongs to another file')
        connection._integrity_lifetime = self
        self.connections.append(connection)

    def require_integrity(self, connection):
        if self.scanning or getattr(connection,'_integrity_lifetime',None) is not self:
            return False
        self.require_active()
        if (connection.in_transaction or getattr(connection,'_integrity_untracked',False)
                or any(getattr(c,'_pending_rows',True) for c in getattr(connection,'_integrity_cursors',()))):
            self.statistics['snapshot_fallbacks'] += 1
            return False
        before = self._stamp()
        if before != self.stamp:
            self.proof._validated_version = None
        version = self.proof._version()
        reuse = self.proof._validated_version == version
        self.scanning = True
        try:
            self.proof._require_integrity(self.observer)
            after = self._stamp()
            if after != before:
                self.proof._validated_version = None
                self.statistics['invalidations'] += 1
            self.stamp = after
            self.statistics['reuses' if reuse else 'scans'] += 1
            return True
        except BaseException as error:
            self.invalidate(error);raise
        finally:self.scanning = False

    def __exit__(self, kind, error, traceback):
        from .schema import _require_qualified_connection, _scan_integrity_pair
        from ..diagnostic_query_timing import sqlite_connect
        try:
            if kind is None:
                self.require_active()
                if any(not c._integrity_closed and c.in_transaction for c in self.connections):
                    raise SubstrateConfigurationError('physical lifetime released with an unfinished transaction')
                self._stamp()
                # A raw file edit may be hidden by an old pager. The terminal
                # observation deliberately never borrows or reuses that pager.
                fresh = sqlite_connect(self.path.as_uri()+'?mode=ro',uri=True,isolation_level=None,check_same_thread=True)
                self.scanning = True
                try:
                    fresh.execute('PRAGMA foreign_keys=ON');fresh.execute('PRAGMA query_only=ON')
                    _require_qualified_connection(fresh)
                    # Shared owners may legitimately commit concurrently. Use
                    # one fresh read snapshot, not a new global quiescence rule.
                    # The FK and physical scans see the same state
                    # after this operation's own completed writes. This proof
                    # is never carried into a subsequent operation.
                    fresh.execute('BEGIN')
                    _scan_integrity_pair(fresh)
                    fresh.execute('ROLLBACK')
                    self.statistics['terminal_scans'] += 1
                finally:
                    if fresh.in_transaction:fresh.execute('ROLLBACK')
                    self.scanning = False;fresh.close()
                self._stamp()
        finally:
            self.active = False
            _physical_current.reset(self.token)
            self.proof.__exit__(kind,error,traceback)
            try:self.observer.close()
            finally:self.pin.close()
        return False


def physical_lifetime(connection=None):
    scope = _physical_current.get()
    if scope is None or scope.scanning:return None
    if connection is not None and getattr(connection,'_integrity_lifetime',None) is not scope:return None
    scope.require_active()
    return scope


def physical_connection_scope(path):
    scope = physical_lifetime()
    return scope if scope is not None and Path(path).resolve(strict=True)==scope.path else None


from contextlib import contextmanager
@contextmanager
def integrity_operation(data_root):
    """Explicit native application boundary; no cross-operation validity."""
    from .deployment_selector import selector_paths,read_selector_state
    from .deployment_core_maintenance import contained_core_path
    root=Path(data_root).resolve()
    active=physical_lifetime()
    if active is not None and active.root==root:
        yield active;return
    if os.name!='nt' or not selector_paths(root).marker_path.exists():
        yield None;return
    state=read_selector_state(data_root=root)
    if state is None or state.core_relative_path is None:
        yield None;return
    path=contained_core_path(data_root=root,core_relative_path=state.core_relative_path,require_exists=True)
    with PhysicalIntegrityLifetime(root,path) as scope:yield scope


def integrity_entry(function):
    from functools import wraps
    @wraps(function)
    def wrapped(data_root,*args,**kwargs):
        with integrity_operation(data_root):return function(data_root,*args,**kwargs)
    return wrapped
