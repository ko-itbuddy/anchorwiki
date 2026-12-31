"""The key store of the system: a sign-in lies there, and never in a file of Gungye Wiki.

A value never stands in the command line of a program, where every user of the computer can read it, and what such a
program says when it fails is never passed on: it can repeat the value.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
from typing import Any

from gungye_wiki.adapters.system.kind import has_mac_keychain, has_windows_key_store
from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.domain.signs import is_number
from gungye_wiki.ports.protocols import KeyStorePort

SERVICE = "gungye-wiki"
PIECE = 2000  # characters. macOS takes a command of 4096 in all, and Windows 2560 bytes for a value
_NAME = re.compile(r"[a-z0-9.-]{1,60}")
_WAIT = 180  # seconds; the system may ask the user to unlock the store


class KeyStoreFailed(OSError):
    """The store is there and did not do it."""


class NoKeyStore(OSError):
    """This computer has none that this program can use."""


class _Pieces:
    """Keeps a text of any length in values of `PIECE` characters. What was there stays readable until all of the new text lies there.

    Whoever uses it holds a lock: a reader beside a writer could ask for a piece that has just gone.
    """

    name = ""
    tried = True  # False: no run of the tests has used this store yet

    def _put(self, name: str, value: str) -> None: ...
    def _get(self, name: str) -> str | None: ...
    def _drop(self, name: str) -> None: ...

    def read(self, account: str) -> str | None:
        head = self._head(account)
        if head is None:
            return None
        pieces = [self._get(f"{account}.{head[0]}.{i}") for i in range(head[1])]
        try:
            return base64.urlsafe_b64decode("".join(piece or "" for piece in pieces)).decode("utf-8") if all(pieces) else None
        except ValueError:
            return None

    def write(self, account: str, text: str) -> None:
        old = self._head(account)
        turn = (old[0] + 1) % 1000 if old else 0
        value = base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")
        pieces = [value[i:i + PIECE] for i in range(0, len(value), PIECE)]
        for i, piece in enumerate(pieces):
            self._put(f"{account}.{turn}.{i}", piece)
        self._put(account, f"{turn}-{len(pieces)}")
        if self.read(account) != text:
            raise self._failed("write")
        self._forget(account, old)

    def delete(self, account: str) -> None:
        head = self._head(account)
        self._drop(account)
        self._forget(account, head)

    def _head(self, account: str) -> tuple[int, int] | None:
        if not _NAME.fullmatch(account):
            raise ValueError(f"not a name for the key store: {account!r}")
        first, _, second = (self._get(account) or "").partition("-")
        return (int(first), int(second)) if is_number(first, 3) and is_number(second, 3) else None

    def _forget(self, account: str, head: tuple[int, int] | None) -> None:
        for i in range(head[1] if head else 0):
            self._drop(f"{account}.{head[0]}.{i}")  # type: ignore[index]

    def _failed(self, what: str, code: int | str = "") -> KeyStoreFailed:
        more = "" if self.tried else "; no test has run with this store yet, so please report it"
        return KeyStoreFailed(f"{self.name} did not {what} the sign-in{f' ({code})' if code != '' else ''}: is it unlocked?{more}")

    def _run(self, what: str, command: list[str], given: str | None = None) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(command, input=given, stdin=subprocess.DEVNULL if given is None else None,
                                  capture_output=True, encoding="utf-8", errors="replace", timeout=_WAIT)
        except (OSError, subprocess.SubprocessError) as exc:
            raise self._failed(what, type(exc).__name__) from None  # its text can hold what was given


class MacKeychain(_Pieces):
    name = "the macOS keychain"
    _PROGRAM = "/usr/bin/security"
    _NOT_THERE = 44

    def __init__(self, keychain: str = "") -> None:
        self._where = [keychain] if keychain else []  # default: the one of the user

    def _put(self, name: str, value: str) -> None:
        where = "".join(f' "{place}"' for place in self._where)
        done = self._run("write", [self._PROGRAM, "-i"], f"add-generic-password -U -s {SERVICE} -a {name} -w {value}{where}\n")
        if done.returncode:
            raise self._failed("write", done.returncode)

    def _get(self, name: str) -> str | None:
        done = self._run("read", [self._PROGRAM, "find-generic-password", "-s", SERVICE, "-a", name, "-w", *self._where])
        if done.returncode == self._NOT_THERE:
            return None
        if done.returncode:
            raise self._failed("read", done.returncode)
        return done.stdout.strip()

    def _drop(self, name: str) -> None:
        done = self._run("delete", [self._PROGRAM, "delete-generic-password", "-s", SERVICE, "-a", name, *self._where])
        if done.returncode not in (0, self._NOT_THERE):
            raise self._failed("delete", done.returncode)


class DesktopKeyring(_Pieces):
    """The Secret Service of a Linux desktop, through the program of libsecret."""

    name = "the key store of the desktop"
    tried = False
    PROGRAM = "secret-tool"

    def __init__(self, program: str) -> None:
        self._program = program

    def _put(self, name: str, value: str) -> None:
        done = self._run("write", [self._program, "store", "--label=Gungye Wiki", "service", SERVICE, "account", name], value)
        if done.returncode:
            raise self._failed("write", done.returncode)

    def _get(self, name: str) -> str | None:
        done = self._run("read", [self._program, "lookup", "service", SERVICE, "account", name])
        if done.returncode and done.stderr.strip():  # without a word it only found nothing
            raise self._failed("read", done.returncode)
        return done.stdout.strip() or None

    def _drop(self, name: str) -> None:
        done = self._run("delete", [self._program, "clear", "service", SERVICE, "account", name])
        if done.returncode and done.stderr.strip():
            raise self._failed("delete", done.returncode)


class WindowsCredentials(_Pieces):
    """The Credential Manager."""

    name = "the Windows Credential Manager"
    tried = False
    _GENERIC, _THIS_COMPUTER, _NOT_THERE = 1, 2, 1168

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        class Credential(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.c_void_p),
                ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
            ]

        self._ctypes: Any = ctypes
        self._credential = Credential
        self._api: Any = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]
        self._api.CredWriteW.argtypes = (ctypes.POINTER(Credential), wintypes.DWORD)
        self._api.CredReadW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(Credential)))
        self._api.CredDeleteW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD)
        self._api.CredFree.argtypes = (ctypes.c_void_p,)
        self._api.CredFree.restype = None
        for call in (self._api.CredWriteW, self._api.CredReadW, self._api.CredDeleteW):
            call.restype = wintypes.BOOL

    def _put(self, name: str, value: str) -> None:
        raw = value.encode("ascii")
        blob = self._ctypes.create_string_buffer(raw, len(raw))
        entry = self._credential(Type=self._GENERIC, TargetName=f"{SERVICE}:{name}", UserName=name, Persist=self._THIS_COMPUTER,
                                 CredentialBlobSize=len(raw), CredentialBlob=self._ctypes.addressof(blob))
        if not self._api.CredWriteW(self._ctypes.byref(entry), 0):
            raise self._failed("write", self._ctypes.get_last_error())

    def _get(self, name: str) -> str | None:
        found = self._ctypes.POINTER(self._credential)()
        if not self._api.CredReadW(f"{SERVICE}:{name}", self._GENERIC, 0, self._ctypes.byref(found)):
            if (error := self._ctypes.get_last_error()) == self._NOT_THERE:
                return None
            raise self._failed("read", error)
        try:
            return self._ctypes.string_at(found.contents.CredentialBlob, found.contents.CredentialBlobSize).decode("ascii", "replace")
        finally:
            self._api.CredFree(found)

    def _drop(self, name: str) -> None:
        if not self._api.CredDeleteW(f"{SERVICE}:{name}", self._GENERIC, 0) and (error := self._ctypes.get_last_error()) != self._NOT_THERE:
            raise self._failed("delete", error)


def key_store() -> KeyStorePort:
    """The one of this system."""
    if has_mac_keychain() and os.access(MacKeychain._PROGRAM, os.X_OK):
        return MacKeychain()
    if has_windows_key_store():
        return WindowsCredentials()
    if program := on_path(DesktopKeyring.PROGRAM):
        return DesktopKeyring(program)
    raise NoKeyStore("this computer has no key store that Gungye Wiki can use (on a Linux desktop it is the program of libsecret)")
