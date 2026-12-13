"""Windows file identity pin used by the explicit local owner.

This is not an authority cache.  Callers retain all logical checks, and the
context forces a new scan before releasing the constructed dependencies.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sqlite3
import threading

from .errors import SubstrateConfigurationError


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


