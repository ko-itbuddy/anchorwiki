"""Open a regular file while its directory is held by the operating system."""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

OwnerCheck = Callable[[os.stat_result], None]


def _open_posix_file(parent: int, name: str, *, append: bool) -> tuple[int, bool]:
    flags = os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
    if not append:
        return os.open(name, os.O_RDONLY | flags, dir_fd=parent), False
    flags |= os.O_WRONLY | os.O_APPEND
    try:
        return os.open(name, flags | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent), True
    except FileExistsError:
        return os.open(name, flags, dir_fd=parent), False


def _open_posix(
    anchor: Path, folders: tuple[str, ...], name: str, *, append: bool, check_owner: OwnerCheck | None,
) -> int:
    if (
        not getattr(os, "O_DIRECTORY", 0)
        or not getattr(os, "O_NOFOLLOW", 0)
        or not {os.open, os.mkdir, os.unlink} <= os.supports_dir_fd
    ):
        raise OSError("directory-bound open is required")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as directories:
        parent = os.open(anchor, flags)
        directories.callback(os.close, parent)
        for part in folders:
            try:
                child = os.open(part, flags, dir_fd=parent)
            except FileNotFoundError:
                if not append:
                    raise
                try:
                    os.mkdir(part, mode=0o700, dir_fd=parent)
                except FileExistsError:
                    pass
                child = os.open(part, flags, dir_fd=parent)
            directories.callback(os.close, child)
            parent = child
        if check_owner is not None:
            check_owner(os.fstat(parent))
        fd, created = _open_posix_file(parent, name, append=append)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise OSError("unsafe comment acceptance path")
            if check_owner is not None:
                check_owner(info)
        except BaseException:
            try:
                os.close(fd)
            finally:
                if created:
                    os.unlink(name, dir_fd=parent)
            raise
        return fd


if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _FILE_LIST_DIRECTORY = 0x0001
    _FILE_APPEND_DATA = 0x0004
    _FILE_READ_ATTRIBUTES = 0x0080
    _DELETE = 0x00010000
    _GENERIC_READ = 0x80000000
    _FILE_SHARE_READ = 0x0001
    _FILE_SHARE_WRITE = 0x0002
    _CREATE_NEW = 1
    _OPEN_EXISTING = 3
    _FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    _FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    _FILE_TYPE_DISK = 1
    _FILE_BASIC_INFO = 0
    _FILE_DISPOSITION_INFO = 4
    _ERROR_FILE_NOT_FOUND = 2
    _ERROR_FILE_EXISTS = 80
    _ERROR_ALREADY_EXISTS = 183
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class _FileBasicInfo(ctypes.Structure):
        _fields_ = [
            ("creation_time", ctypes.c_int64),
            ("last_access_time", ctypes.c_int64),
            ("last_write_time", ctypes.c_int64),
            ("change_time", ctypes.c_int64),
            ("attributes", wintypes.DWORD),
        ]

    class _FileDispositionInfo(ctypes.Structure):
        _fields_ = [("delete_file", ctypes.c_ubyte)]

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _create_file = _kernel.CreateFileW
    _create_file.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    _create_file.restype = wintypes.HANDLE
    _create_directory = _kernel.CreateDirectoryW
    _create_directory.argtypes = (wintypes.LPCWSTR, wintypes.LPVOID)
    _create_directory.restype = wintypes.BOOL
    _close_handle = _kernel.CloseHandle
    _close_handle.argtypes = (wintypes.HANDLE,)
    _close_handle.restype = wintypes.BOOL
    _get_file_type = _kernel.GetFileType
    _get_file_type.argtypes = (wintypes.HANDLE,)
    _get_file_type.restype = wintypes.DWORD
    _get_file_info = _kernel.GetFileInformationByHandleEx
    _get_file_info.argtypes = (
        wintypes.HANDLE, ctypes.c_int, ctypes.POINTER(_FileBasicInfo), wintypes.DWORD,
    )
    _get_file_info.restype = wintypes.BOOL
    _get_final_path = _kernel.GetFinalPathNameByHandleW
    _get_final_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    _get_final_path.restype = wintypes.DWORD
    _set_file_info = _kernel.SetFileInformationByHandle
    _set_file_info.argtypes = (
        wintypes.HANDLE, ctypes.c_int, ctypes.POINTER(_FileDispositionInfo), wintypes.DWORD,
    )
    _set_file_info.restype = wintypes.BOOL

    def _windows_handle(path: Path, access: int, disposition: int, *, directory: bool = False) -> int:
        flags = _FILE_FLAG_OPEN_REPARSE_POINT
        if directory:
            flags |= _FILE_FLAG_BACKUP_SEMANTICS
        # Omitting delete sharing keeps each opened component in place.
        handle = _create_file(str(path), access, _FILE_SHARE_READ | _FILE_SHARE_WRITE, None, disposition, flags, None)
        if handle == _INVALID_HANDLE_VALUE:
            raise ctypes.WinError(ctypes.get_last_error())
        return int(handle)

    def _windows_directory(path: Path, *, create: bool) -> int:
        access = _FILE_LIST_DIRECTORY | _FILE_READ_ATTRIBUTES
        try:
            return _windows_handle(path, access, _OPEN_EXISTING, directory=True)
        except OSError as exc:
            if not create or exc.winerror != _ERROR_FILE_NOT_FOUND:
                raise
        if not _create_directory(str(path), None):
            error = ctypes.get_last_error()
            if error != _ERROR_ALREADY_EXISTS:
                raise ctypes.WinError(error)
        return _windows_handle(path, access, _OPEN_EXISTING, directory=True)

    def _windows_path(handle: int, *, directory: bool) -> str:
        info = _FileBasicInfo()
        if not _get_file_info(handle, _FILE_BASIC_INFO, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if (
            info.attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or bool(info.attributes & stat.FILE_ATTRIBUTE_DIRECTORY) != directory
            or not directory and _get_file_type(handle) != _FILE_TYPE_DISK
        ):
            raise OSError("unsafe comment acceptance path")
        size = _get_final_path(handle, None, 0, 0)
        if not size:
            raise ctypes.WinError(ctypes.get_last_error())
        path = ctypes.create_unicode_buffer(size)
        length = _get_final_path(handle, path, size, 0)
        if not length:
            raise ctypes.WinError(ctypes.get_last_error())
        if length >= size:
            raise OSError("comment acceptance path changed while opening it")
        return os.path.normcase(path.value)

    def _check_windows_child(parent: str, path: str, name: str) -> None:
        actual_parent, actual_name = os.path.split(path)
        if actual_parent != parent or actual_name != os.path.normcase(name):
            raise OSError("unsafe comment acceptance path")

    def _open_windows_file(path: Path, *, append: bool) -> tuple[int, bool]:
        if not append:
            return _windows_handle(path, _GENERIC_READ, _OPEN_EXISTING), False
        access = _FILE_APPEND_DATA | _FILE_READ_ATTRIBUTES
        try:
            return _windows_handle(path, access | _DELETE, _CREATE_NEW), True
        except OSError as exc:
            if exc.winerror != _ERROR_FILE_EXISTS:
                raise
            return _windows_handle(path, access, _OPEN_EXISTING), False

    def _windows_fd(path: Path, parent: str, *, append: bool) -> int:
        handle, created = _open_windows_file(path, append=append)
        try:
            _check_windows_child(parent, _windows_path(handle, directory=False), path.name)
            flags = (os.O_WRONLY | os.O_APPEND) if append else os.O_RDONLY
            return msvcrt.open_osfhandle(handle, flags | os.O_BINARY)
        except BaseException:
            try:
                if created:
                    disposition = _FileDispositionInfo(True)
                    if not _set_file_info(handle, _FILE_DISPOSITION_INFO, ctypes.byref(disposition),
                                          ctypes.sizeof(disposition)):
                        raise ctypes.WinError(ctypes.get_last_error())
            finally:
                _close_handle(handle)
            raise

    def _open_windows(anchor: Path, folders: tuple[str, ...], name: str, *, append: bool) -> int:
        with ExitStack() as directories:
            handle = _windows_directory(anchor, create=False)
            directories.callback(_close_handle, handle)
            parent = _windows_path(handle, directory=True)
            path = anchor
            for part in folders:
                path /= part
                handle = _windows_directory(path, create=append)
                directories.callback(_close_handle, handle)
                child = _windows_path(handle, directory=True)
                _check_windows_child(parent, child, part)
                parent = child
            return _windows_fd(path / name, parent, append=append)


def open_pinned_file(
    anchor: Path, folders: tuple[str, ...], name: str, *, append: bool, check_owner: OwnerCheck | None = None,
) -> int:
    """Return a verified file descriptor, with an optional POSIX ownership check."""
    if not anchor.is_absolute() or anchor != Path(anchor.anchor):
        raise OSError("unsafe comment acceptance path")
    if any(part in {"", ".", ".."} or Path(part).parts != (part,) for part in (*folders, name)):
        raise OSError("unsafe comment acceptance path")
    if sys.platform == "win32":
        if any(":" in part for part in (*folders, name)):
            raise OSError("unsafe comment acceptance path")
        return _open_windows(anchor, folders, name, append=append)
    return _open_posix(anchor, folders, name, append=append, check_owner=check_owner)
