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
    if live and not root.is_dir():
        raise public.PublicRuntimeStartupRefused('fast-solo requires an existing admitted Genesis home')
    with public._RUNTIME_LOCK:
        if root in _PARTIAL_CONSTRUCTIONS:
            raise public.PublicRuntimeStartupRefused('partial startup cleanup pending; explicitly retry close')
        existing = public._RUNTIME_CACHE.get(root)
        if existing is not None:
            if vars(existing).get('_closed'):
                raise public.PublicRuntimeStartupRefused('previous cleanup requires explicit close/retry')
            session = vars(existing).get('_live_session')
            if bool(session) != live:
                raise public.PublicRuntimeStartupRefused('close the current runtime before changing local mode')
            if session is not None:
                if vars(existing).get('_closed'):
                    raise public.PublicRuntimeStartupRefused('previous local cleanup requires explicit close/retry')
                session.guard()
            return public._create_public_runtime_standard(root, configuration)
        # Standard POSIX paths acquire no Windows resource. Windows standard
        # instances share one home lock; fast mode owns it exclusively.
        lock = HomeLock(root, exclusive=live) if os.name == 'nt' else None
        if lock is not None:
            lock.require_owner_release()
        runtime = None
        try:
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
