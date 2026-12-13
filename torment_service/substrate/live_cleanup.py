"""Failure-only resource release for the isolated live owner."""
from contextlib import contextmanager
from functools import wraps
import ctypes
import threading
from types import FunctionType

from .errors import SubstrateConfigurationError
from .windows_core_pin import WindowsCoreFilePin, _normal_path


class LiveCleanupError(SubstrateConfigurationError):
    def __init__(self, errors, *, released, session=None):
        self.errors = tuple(errors)
        self.resources_released = released
        self.session = session
        super().__init__('live cleanup failed: ' + ', '.join(label for label, _ in errors)
                         + ('; resources released' if released else '; ownership retained'))


class LiveFilePin(WindowsCoreFilePin):
    """Same pin/verification policy; checked, retryable handle cleanup."""
    def __enter__(self):
        if self._used or threading.get_ident() != self._thread:
            raise SubstrateConfigurationError('health pin cannot be reused or cross threads')
        self._used = True
        try:
            for path in list(reversed(self.path.parents)) + [self.path]:
                directory = path != self.path
                handle = self._open(path, directory)
                # Register before any fallible inspection so startup cleanup
                # cannot lose the handle whose identity could not be read.
                self._handles.append((path, handle, None, directory))
                identity, _, final_path, actual_directory = self._info(handle)
                if final_path != _normal_path(path) or directory != actual_directory:
                    raise SubstrateConfigurationError('health pin path identity is inconsistent')
                self._handles[-1] = (path, handle, identity, directory)
            self._active = True
            return self
        except BaseException:
            # The owning LiveSession attempts all safe cleanup, including any
            # partially registered pin. Do not discard failed handle releases.
            self._active = False
            raise

    def close(self):
        if threading.get_ident() != self._thread:
            raise SubstrateConfigurationError('pin cleanup belongs to its owner thread')
        self._active = False
        failures, retained = [], []
        for row in reversed(self._handles):
            try:
                if not self._api.CloseHandle(row[1]):
                    raise ctypes.WinError(ctypes.get_last_error())
            except BaseException as error:
                failures.append(('pin handle', error)); retained.append(row)
        self._handles[:] = reversed(retained)
        if failures:
            raise LiveCleanupError(failures, released=False)


def live_owner_operations(cls):
    """Bound explicit runtime calls; nested helpers share the unwind boundary.

    This changes cleanup ownership only, never health/permission observations.
    Properties and legacy fallthrough remain governed by their existing code.
    """
    for name, function in tuple(vars(cls).items()):
        if not isinstance(function, FunctionType) or name.startswith('__') or name == 'close':
            continue
        @wraps(function)
        def operation(owner, *args, _function=function, **kwargs):
            from contextlib import nullcontext
            host = vars(owner).get('_qualified_host')
            boundary = host.operation() if host is not None else nullcontext()
            from .post_write_health import integrity_operation
            native = vars(owner).get('native_owner')
            physical = integrity_operation(native.authority_facts.data_root) if native is not None else nullcontext()
            with physical, boundary:
                return invoke(owner, _function, args, kwargs)
        def invoke(owner, _function, args, kwargs):
            if vars(owner).get('_closed'):
                raise SubstrateConfigurationError('runtime is closed or cleanup is pending')
            session = vars(owner).get('_live_session')
            if session is None:
                return _function(owner, *args, **kwargs)
            outer = session._operation_depth == 0
            with session.operation():
                if outer:
                    session.namespace_boundary('public-entry:' + _function.__name__)
                result = _function(owner, *args, **kwargs)
                if outer:
                    session.namespace_boundary('public-release:' + _function.__name__)
                return result
        setattr(cls, name, operation)
    return cls
