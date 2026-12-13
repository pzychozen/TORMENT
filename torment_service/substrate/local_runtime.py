"""Supported-entry plumbing for the bounded original-TORMENT local owner."""
from pathlib import Path
import os
import threading
from .local_policy import requested_mode

def create_local_or_standard(data_root, configuration=None):
    from .. import public_runtime as public
    from .live_session import HomeLock, LiveSession
    from .admitted_runtime import AdmittedRuntime
    from .live_cleanup import LiveCleanupError
    root = Path(data_root).expanduser().resolve()
    live = requested_mode(root) == 'fast-solo'
    from ..numerical_continuity import enabled, install
    continuation=enabled(root)
    from .live_session import current_session
    active = current_session()
    if live and not root.is_dir():
        raise public.PublicRuntimeStartupRefused('fast-solo requires an existing admitted Genesis home')
    with public._RUNTIME_LOCK:
        if root in _PARTIAL_CONSTRUCTIONS:
            raise public.PublicRuntimeStartupRefused('partial startup cleanup pending; explicitly retry close')
        existing = public._RUNTIME_CACHE.get(root)
        if not live and active is not None:
            host = vars(existing).get('_qualified_host') if existing is not None else None
            if (host is None or active.execution_policy != 'standard'
                    or vars(existing).get('_live_session') is not active
                    or host.thread != threading.get_ident() or not host.depth):
                raise public.PublicRuntimeStartupRefused('close the active owner before opening another runtime')
            active.require_owned()
        if existing is not None:
            if vars(existing).get('_closed'):
                raise public.PublicRuntimeStartupRefused('previous cleanup requires explicit close/retry')
            session = vars(existing).get('_live_session')
            host = vars(existing).get('_qualified_host')
            if bool(session) != live and not (host is not None and not live):
                raise public.PublicRuntimeStartupRefused('close the current runtime before changing local mode')
            if live and host is not None:
                raise public.PublicRuntimeStartupRefused('close the current runtime before changing local mode')
            if session is not None and (host is None or session is active):
                if vars(existing).get('_closed'):
                    raise public.PublicRuntimeStartupRefused('previous local cleanup requires explicit close/retry')
                session.guard()
            return public._create_public_runtime_standard(root, configuration)
        # Standard POSIX paths acquire no Windows resource. Windows standard
        # instances share one home lock; fast mode owns it exclusively.
        lock = HomeLock(root, exclusive=live or continuation) if os.name == 'nt' or continuation else None
        if lock is not None:
            lock.require_owner_release()
        runtime = None
        try:
            from .collective_sql import verify_archives
            from .proposal_sql import verify_archives as verify_proposal_archives
            verify_archives(root)
            verify_proposal_archives(root)
            from .echo_sql import verify_archives as verify_echo_archives
            verify_echo_archives(root)
            runtime = public._create_public_runtime_standard(root, configuration)
            runtime._live_home_lock = lock
            runtime._live_cache_root = root
            if live:
                owner = runtime.native_owner
                if not runtime.native_mode or owner is None or owner._genesis_completion is None:
                    raise public.PublicRuntimeStartupRefused('fast-solo requires an admitted Genesis home; use standard for other modes')
                agents = owner._genesis_completion.expanded_intent.initial_agents()
                private = [m for m in owner._genesis_completion.initial_memberships
                           if m.payload()['scope_key']['scope_kind'] == 'PRIVATE']
                if len(agents) != 1 or len(private) != 1:
                    raise public.PublicRuntimeStartupRefused('fast-solo requires one private character; use standard for multiple characters')
                session = LiveSession(owner.authority_facts.core_database_path,
                                      expected_core_id=owner.authority_facts.core_id,
                                      home_lock=lock, manage_home_lock=False)
                runtime._live_session = owner._live_session = session
                session._on_failure = runtime.close
                resource = AdmittedRuntime(owner, session)
                owner._admitted_runtime = session._admitted_runtime = resource
                from .local_receipt_audit import audit_all
                from .ids import native_id_from_bytes
                session._internal = True
                try:
                    audit_all(session.connections['ro'], native_id_from_bytes(session.schema.core_id), resource.runtime)
                finally:
                    session._internal = False
                session.guard()
            if continuation and not live:admit_exclusive_host(runtime, lock)
            if continuation:
                from contextlib import nullcontext
                host = vars(runtime).get("_qualified_host")
                with host.operation() if host is not None else nullcontext():
                    install(runtime)
            return runtime
        except BaseException as startup_error:
            failed_session = getattr(startup_error, 'session', None)
            if runtime is not None and failed_session is not None:
                runtime._live_session = failed_session
                runtime._live_cache_root = root
                failed_session._on_failure = runtime.close
            if runtime is not None:
                public._RUNTIME_CACHE[root] = runtime
                if live and vars(runtime).get('_live_session') is None:
                    runtime._live_startup_cleanup = (root, lock, threading.get_ident())
                runtime.close()
                if public._RUNTIME_CACHE.get(root) is runtime:
                    public._RUNTIME_CACHE.pop(root)
            elif root in _PARTIAL_CONSTRUCTIONS:
                partial = _PARTIAL_CONSTRUCTIONS[root]
                partial._live_home_lock = lock
                retry_partial_construction(root)
            elif lock is not None:
                lock.allow_owner_release()
                lock.close()
            if lock is not None and lock.handle is not None:
                lock.allow_owner_release()
                lock.close()
            if isinstance(startup_error, LiveCleanupError):
                raise LiveCleanupError([('startup cleanup', startup_error)], released=True,
                                       session=failed_session) from startup_error
            raise


_PARTIAL_CONSTRUCTIONS = {}

def retain_partial_construction(root, owner, fabric):
    from ..public_runtime import PublicTormentRuntime, PublicRuntimeMode
    if owner is None and fabric is None:
        return
    # Bypass failed facade initialization; this object is never returned or used.
    holder = object.__new__(PublicTormentRuntime)
    holder.mode = PublicRuntimeMode.LEGACY
    holder.native_owner, holder.cognition_fabric = owner, fabric
    holder._closed = True
    _PARTIAL_CONSTRUCTIONS[root] = holder

def retry_partial_construction(root):
    from ..public_runtime import _RUNTIME_LOCK, _close_standard_owner
    with _RUNTIME_LOCK:
        holder = _PARTIAL_CONSTRUCTIONS.get(root)
        if holder is not None:
            _close_standard_owner(holder)
            if holder._standard_close_complete:
                _PARTIAL_CONSTRUCTIONS.pop(root)


def admit_exclusive_host(runtime, lock):
    """Reuse the existing admitted resource for an already exclusive native host.

    Does not select fast receipt format, alter chronology or acquire new locks.
    Shared standard owners keep their existing independent-connection contract.
    """
    owner = runtime.native_owner
    if not runtime.native_mode or owner is None or owner._genesis_completion is None:
        return  # Historical non-Genesis routes keep their existing qualification.
    from .home_ownership import HomeLock
    if (not isinstance(lock, HomeLock) or lock._lock_handle is None
            or not lock.exclusive or lock.root != owner.authority_facts.data_root):
        raise ValueError('admitted host requires its existing exclusive ownership')
    runtime._qualified_host = QualifiedHost(runtime, lock)


class QualifiedHost:
    """Existing exclusive host, bounded thread-owned admitted operations.

    A standard host can receive workers on different threads. Its connections
    never cross those threads and its standard receipt format does not change.
    Nested calls share one admitted resource; the next top-level operation gets
    a fresh qualification epoch. No authority or numerical state is cached here.
    """
    def __init__(self, runtime, lock):
        self.runtime, self.lock = runtime, lock
        self.gate = threading.RLock()
        self.depth = 0
        self.thread = None

    def operation(self):
        from contextlib import contextmanager
        @contextmanager
        def enter():
            from .live_session import LiveSession
            from .admitted_runtime import AdmittedRuntime
            with self.gate:
                if self.depth:
                    if self.thread != threading.get_ident():
                        raise RuntimeError('host operation belongs to another thread')
                    yield
                    return
                runtime = self.runtime
                owner = runtime.native_owner
                owner._require_open()
                if vars(runtime).get('_live_session') is not None:
                    raise RuntimeError('previous host operation cleanup is pending; explicitly retry close')
                if self.lock._lock_handle is None or not self.lock.exclusive:
                    raise RuntimeError('exclusive host ownership was lost')
                self.depth, self.thread = 1, threading.get_ident()
                session = None
                try:
                    try:
                        session = LiveSession(owner.authority_facts.core_database_path,
                            expected_core_id=owner.authority_facts.core_id, home_lock=self.lock,
                            manage_home_lock=False, execution_policy='standard')
                    except BaseException as error:
                        session = getattr(error, 'session', None)
                        if session is not None:
                            runtime._live_session = owner._live_session = session
                        raise
                    runtime._live_session = owner._live_session = session
                    try:
                        resource = AdmittedRuntime(owner, session, allow_roster=True)
                    except BaseException:
                        session.invalidate('host admission failed')
                        raise
                    owner._admitted_runtime = session._admitted_runtime = resource
                    yield
                finally:
                    try:
                        if session is not None:session.close(release_lock=False)
                    finally:
                        # Never discard a handle whose physical release failed.
                        if session is None or session._closed:
                            vars(runtime).pop('_live_session',None)
                            vars(owner).pop('_live_session',None)
                            vars(owner).pop('_admitted_runtime',None)
                        self.depth, self.thread = 0, None
        return enter()

