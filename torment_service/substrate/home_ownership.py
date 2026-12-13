"""Same-account Windows lifetime rendezvous; never authority or durable state.

One versioned LocalAppData namespace, located by Windows (not an environment
variable), covers installation copies and logon sessions of this account.
It leaves absent, closed-inventory and legacy homes entirely untouched.
Other accounts, old binaries and arbitrary writers do not participate.
"""
import ctypes
from ctypes import wintypes
import hashlib
import os
import threading
from pathlib import Path
from uuid import UUID
from .errors import SubstrateConfigurationError
from .live_cleanup import LiveCleanupError
from .windows_core_pin import WindowsCoreFilePin, _kernel32, _normal_path, _FileInfo

_FAILED_LOCKS = {}
_FAILED_LOCKS_LOCK = threading.RLock()

class HomeOwnershipError(SubstrateConfigurationError):
    pass

class HomeOwnershipBusy(HomeOwnershipError):
    pass

class _Overlap(ctypes.Structure):
    _fields_ = [('Internal', ctypes.c_size_t), ('InternalHigh', ctypes.c_size_t),
                ('Offset', wintypes.DWORD), ('OffsetHigh', wintypes.DWORD),
                ('hEvent', wintypes.HANDLE)]

def _local_appdata():
    shell = ctypes.WinDLL('shell32', use_last_error=True)
    shell.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, wintypes.DWORD,
                                         wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    shell.SHGetKnownFolderPath.restype = ctypes.c_long
    ole = ctypes.WinDLL('ole32')
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    guid = (ctypes.c_byte * 16).from_buffer_copy(UUID('f1b32785-6fba-4fcf-9d55-7b8e7f157091').bytes_le)
    pointer = ctypes.c_void_p()
    hr = shell.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(pointer))
    if hr:
        raise HomeOwnershipError(f'home coordination location unavailable (HRESULT {hr})')
    try:
        return Path(ctypes.wstring_at(pointer)).resolve(strict=True)
    finally:
        ole.CoTaskMemFree(pointer)

class HomeLock:
    def __init__(self, root, *, exclusive):
        if os.name != 'nt':
            raise HomeOwnershipError('home coordination requires Windows')
        self.root = Path(root).expanduser().resolve()
        self.exclusive = bool(exclusive)
        with _FAILED_LOCKS_LOCK:
            if self.root in _FAILED_LOCKS:
                raise HomeOwnershipError('home coordination cleanup pending; explicitly retry close')
        self._close_lock = threading.RLock()
        self._owner_resources_released = True
        self._handles = []
        self._lock_handle = None
        self.api = _kernel32()
        self.api.LockFileEx.argtypes = [wintypes.HANDLE,wintypes.DWORD,wintypes.DWORD,
            wintypes.DWORD,wintypes.DWORD,ctypes.POINTER(_Overlap)]
        self.api.LockFileEx.restype = wintypes.BOOL
        self._pin = object.__new__(WindowsCoreFilePin)
        self._pin._api = self.api
        try:
            base = _local_appdata()
            if base.drive.startswith('\\\\'):
                raise HomeOwnershipError('home coordination requires local Windows app data')
            # Pin the complete namespace, then create/pin each owned directory.
            # No DELETE sharing; no redirectable fallback or ephemeral PID file.
            for directory in [*reversed(base.parents), base]:
                self._directory(directory)
            for name in ('TORMENT', 'home-ownership-v1'):
                base = base / name
                base.mkdir(exist_ok=True)
                self._directory(base)
            key = hashlib.sha256(_normal_path(self.root).encode('utf-8')).hexdigest()
            self.path = base / (key + '.lock')
            handle = self.api.CreateFileW(str(self.path),0x80000000|0x40000000,3,
                None,4,0x00200000|0x80,None)
            if handle == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            self._lock_handle = handle
            identity, _, final_path, directory = self._pin._info(handle)
            info = _FileInfo()
            if not self.api.GetFileInformationByHandle(handle,ctypes.byref(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            if directory or final_path != _normal_path(self.path) or info.links != 1:
                raise HomeOwnershipError('home coordination file identity unsupported')
            self.identity = identity
            self.overlap = _Overlap()
            if not self.api.LockFileEx(handle,1|(2 if exclusive else 0),0,1,0,ctypes.byref(self.overlap)):
                error = ctypes.get_last_error()
                if error == 33:
                    raise HomeOwnershipBusy('home is owned by an incompatible live runtime')
                raise ctypes.WinError(error)
        except BaseException as error:
            self.close()
            if isinstance(error, OSError):
                raise HomeOwnershipError(f'home coordination access failed (Win32 {error.winerror})') from error
            raise

    def _directory(self, path):
        handle = self._pin._open(path, True)
        self._handles.append(handle)
        _, _, final_path, directory = self._pin._info(handle)
        if not directory or final_path != _normal_path(path):
            raise HomeOwnershipError('home coordination directory identity unsupported')

    @property
    def handle(self):
        return self._lock_handle if self._lock_handle is not None else (self._handles[-1] if self._handles else None)

    def require_owner_release(self):
        """A public owner must finish its resources before this lease can retry."""
        with self._close_lock:
            self._owner_resources_released = False

    def allow_owner_release(self):
        with self._close_lock:
            self._owner_resources_released = True

    def close(self):
        # Registry iteration never holds the registry mutex while acquiring this
        # mutex. Neither mutex calls into public runtime code or its cache lock.
        with self._close_lock:
            if not self._owner_resources_released:
                raise LiveCleanupError([('owner resources', RuntimeError('release not confirmed'))], released=False)
            self._close_handles()

    def _close_handles(self):
        errors = []
        retained = []
        for handle in reversed(self._handles):
            try:
                if not self.api.CloseHandle(handle):
                    raise ctypes.WinError(ctypes.get_last_error())
            except BaseException as error:
                retained.append(handle);errors.append(('coordination directory',error))
        self._handles[:] = reversed(retained)
        if not errors and self._lock_handle is not None:
            try:
                if not self.api.CloseHandle(self._lock_handle):
                    raise ctypes.WinError(ctypes.get_last_error())
            except BaseException as error:
                errors.append(('coordination file',error))
            else:
                self._lock_handle = None
        if errors:
            with _FAILED_LOCKS_LOCK:
                _FAILED_LOCKS.setdefault(self.root, {})[id(self)] = self
            raise LiveCleanupError(errors,released=False)
        with _FAILED_LOCKS_LOCK:
            siblings = _FAILED_LOCKS.get(self.root)
            if siblings is not None:
                siblings.pop(id(self), None)
                if not siblings:
                    del _FAILED_LOCKS[self.root]

def retry_home_lock_cleanup(root):
    root = Path(root).expanduser().resolve()
    with _FAILED_LOCKS_LOCK:
        locks = tuple(_FAILED_LOCKS.get(root, {}).values())
    errors = []
    for lock in locks:
        try:
            lock.close()
        except BaseException as error:
            errors.append(('home lock', error))
    with _FAILED_LOCKS_LOCK:
        pending = bool(_FAILED_LOCKS.get(root))
    if pending and not errors:
        errors.append(('home lock', RuntimeError('another release remains pending')))
    if errors:
        raise LiveCleanupError(errors, released=not pending) from errors[0][1]
