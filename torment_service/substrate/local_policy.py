"""Explicit local entry, cross-installation participation and maintenance scope.

No environment switch changes the execution policy of REST/MCP/default callers.
The fast policy is selected by an owning local context on its own thread.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
import os
import threading
from .errors import SubstrateConfigurationError

_request = ContextVar('torment_local_runtime_request', default=None)
_administration = ContextVar('torment_local_administration', default=None)

def enabled():
    request = _request.get()
    if request is not None and request[1] == 'fast-solo' and request[2] == threading.get_ident():
        return True
    from .live_session import current_session
    return current_session() is not None


def requested_mode(root):
    request = _request.get()
    if request is None:
        return 'standard'
    if request[0] != Path(root).resolve() or request[2] != threading.get_ident():
        raise SubstrateConfigurationError('local runtime request belongs to another home/thread')
    return request[1]

@contextmanager
def local_request(root, mode):
    if mode not in {'standard', 'fast-solo'}:
        raise SubstrateConfigurationError('local mode must be standard or fast-solo')
    if _request.get() is not None:
        raise SubstrateConfigurationError('local runtime requests cannot nest')
    if mode == 'fast-solo' and os.name != 'nt':
        raise SubstrateConfigurationError('fast-solo currently requires qualified Windows ownership; use standard')
    token = _request.set((Path(root).resolve(), mode, threading.get_ident()))
    try:
        yield
    finally:
        _request.reset(token)

@contextmanager
def administrative_access(root):
    """Preserve standard concurrency; exclude the exclusive fast owner."""
    if os.name != 'nt':
        yield
        return
    root = Path(root).resolve()
    from .live_session import HomeLock, current_session
    live = current_session()
    if live is not None:
        raise SubstrateConfigurationError('close the fast local owner before administrative changes')
    from .admitted_runtime import _maintenance_owner
    held = _maintenance_owner.get()
    if held is not None:
        if held != (root, threading.get_ident()):
            raise SubstrateConfigurationError('maintenance belongs to another home/thread')
        yield
        return
    held = _administration.get()
    if held is not None:
        if held != (root, threading.get_ident()):
            raise SubstrateConfigurationError('administration belongs to another home/thread')
        yield
        return
    lock = HomeLock(root, exclusive=False)
    token = _administration.set((root, threading.get_ident()))
    try:
        yield
    finally:
        _administration.reset(token)
        lock.close()

def _connection_root(connection):
    rows = connection.execute('PRAGMA database_list').fetchall()
    main = [Path(row[2]).resolve() for row in rows if row[1] == 'main' and row[2]]
    if len(main) != 1:
        return None  # Standalone/in-memory substrate fixtures have no home owner.
    path = main[0]
    if path.parent.name == 'cores' and path.parent.parent.name == 'substrate':
        return path.parent.parent.parent
    return None

def connection_maintenance(function):
    @wraps(function)
    def call(connection, *args, **kwargs):
        from .live_session import current_session
        if current_session() is not None:
            raise SubstrateConfigurationError('close the fast local owner before maintenance')
        root = _connection_root(connection)
        if root is None:
            return function(connection, *args, **kwargs)
        with administrative_access(root):
            return function(connection, *args, **kwargs)
    return call

def connection_method_maintenance(function):
    @wraps(function)
    def call(owner, *args, **kwargs):
        def invoke(connection):
            return function(owner, *args, **kwargs)
        return connection_maintenance(invoke)(owner._connection)
    return call
