"""Install pinned language servers into Gungye Wiki's own folder, and take them out again.

A server is built in a side folder and moved into place only when its checksum matched.
The receipt lists every file, so that uninstalling removes those files and nothing else.
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import shutil
import ssl
import stat
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any

from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.lsp.catalog import Pinned, share_dir
from gungye_wiki.adapters.lsp.runtimes import unmet
from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.ports.lsp import ServerFailed

RECEIPT = "gungye-wiki-receipt.json"
_REGISTRY = "https://registry.npmjs.org/"
# Nobody that this computer trusts has signed the certificate: OpenSSL's numbers, and what npm calls the same. An expired
# certificate or one for another name is not among them, because a further certificate file does not help there.
_UNKNOWN_SIGNER = {2, 18, 19, 20, 21}
_UNKNOWN_SIGNER_NPM = ("SELF_SIGNED_CERT_IN_CHAIN", "DEPTH_ZERO_SELF_SIGNED_CERT", "UNABLE_TO_GET_ISSUER_CERT", "UNABLE_TO_VERIFY_LEAF_SIGNATURE")
Download = Callable[[str, IO[bytes]], None]


@dataclass(frozen=True)
class Installed:
    name: str
    version: str
    path: Path
    size: int
    license: str


def _download(url: str, target: IO[bytes]) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "gungye-wiki"})
    with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310 - https only, see catalog
        if not answer.geturl().startswith("https://"):
            raise ServerFailed("the download left https")
        shutil.copyfileobj(answer, target)


def _certificate_help(variable: str) -> str:
    """One line for a network whose security device signs the connections with a certificate of the company."""
    if os.environ.get(variable):
        return f"this computer does not trust the certificate of the connection, although {variable} is set: check that its path is right and that the file holds your company's certificate (PEM)"
    return f"this computer does not trust the certificate of the connection; on a company network, set {variable} to the path of your company's certificate file (PEM) and try again"


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _inside(name: str) -> str:
    """The member's relative path, refusing one that would leave the folder."""
    clean = posixpath.normpath(name.replace("\\", "/"))
    if clean.startswith(("/", "../")) or clean == ".." or ":" in clean.split("/")[0]:
        raise ServerFailed(f"the archive has an unsafe path: {name!r}")
    return clean


def _unzip(archive: Path, home: Path) -> None:
    with zipfile.ZipFile(archive) as opened:
        for member in opened.infolist():
            target = home / _inside(member.filename)
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with opened.open(member) as source, target.open("xb") as out:
                shutil.copyfileobj(source, out)
            if member.create_system == 3 and (member.external_attr >> 16) & stat.S_IXUSR:
                target.chmod(0o755)


def _untar(archive: Path, home: Path) -> None:
    with tarfile.open(archive) as opened:
        for member in opened:
            target = home / _inside(member.name)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            source = opened.extractfile(member) if member.isfile() else None
            if source is None:
                raise ServerFailed(f"the archive has a link or device: {member.name!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with source, target.open("xb") as out:
                shutil.copyfileobj(source, out)
            if member.mode & stat.S_IXUSR:
                target.chmod(0o755)


def _entries(home: Path) -> Iterator[Path]:
    """Every file and link below `home`; links are not followed."""
    for folder, directories, names in os.walk(home):
        links = [d for d in directories if is_link(Path(folder) / d)]
        directories[:] = [d for d in directories if d not in links]
        for name in [*names, *links]:
            yield Path(folder) / name


class Installer:
    def __init__(self, share: Path | None = None, download: Download = _download) -> None:
        self.root = (share or share_dir()) / "servers"
        self._download = download

    # ---- what is there -----------------------------------------------------

    def _receipt(self, folder: Path) -> dict[str, Any] | None:
        try:
            data = json.loads((folder / RECEIPT).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if data.get("name") == folder.parent.name and data.get("version") == folder.name else None

    def installed(self) -> list[Installed]:
        found = []
        for file in sorted(self.root.glob(f"*/*/{RECEIPT}")):
            if (data := self._receipt(file.parent)) is not None:
                found.append(Installed(data["name"], data["version"], file.parent, data["size"], data["license"]))
        return found

    def home(self, server: Pinned) -> Path | None:
        """The folder of the pinned version when it is completely installed."""
        folder = self.root / server.name / server.version
        data = self._receipt(folder)
        return folder if data is not None and data.get("sha256") == server.sha256 else None

    # ---- install -----------------------------------------------------------

    def install(self, server: Pinned) -> Installed:
        if server.target and not server.source:
            raise ServerFailed(f"no pinned {server.name} archive for {server.target}")
        final = self.root / server.name / server.version
        if final.exists() or is_link(final):
            raise ServerFailed(f"{final} is already there; run `gye uninstall {server.name}` first")
        if wrong := unmet(server):
            raise ServerFailed(wrong)
        self.root.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".new-", dir=self.root))
        try:
            home = stage / "home"
            home.mkdir()
            if server.kind == "npm":
                self._npm(server, home)
            else:
                self._fetch(server, stage, home)
            files = sorted(p.relative_to(home).as_posix() for p in _entries(home))
            size = sum((home / name).lstat().st_size for name in files)
            receipt = {
                "name": server.name, "version": server.version, "source": server.source,
                "sha256": server.sha256, "license": server.license, "size": size,
                "installed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "files": files,
            }
            (home / RECEIPT).write_text(json.dumps(receipt, indent=1), encoding="utf-8")
            final.parent.mkdir(parents=True, exist_ok=True)
            home.rename(final)
        except urllib.error.URLError as error:
            if isinstance(error.reason, ssl.SSLCertVerificationError) and error.reason.verify_code in _UNKNOWN_SIGNER:
                raise ServerFailed(f"install failed: {_certificate_help('SSL_CERT_FILE')}") from error
            raise ServerFailed(f"install failed: {type(error).__name__}: {error}") from error
        except (OSError, zipfile.BadZipFile, tarfile.TarError) as error:
            raise ServerFailed(f"install failed: {type(error).__name__}: {error}") from error
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        return Installed(server.name, server.version, final, size, server.license)

    def _fetch(self, server: Pinned, stage: Path, home: Path) -> None:
        archive = stage / "download"
        with archive.open("wb") as out:
            self._download(server.source, out)
        if (real := _sha256(archive)) != server.sha256:
            raise ServerFailed(f"checksum mismatch: expected {server.sha256}, got {real}; nothing was installed")
        if server.target and (size := archive.stat().st_size) != server.size:
            raise ServerFailed(f"size mismatch: expected {server.size}, got {size}; nothing was installed")
        if server.kind == "file":
            archive.rename(home / _inside(server.source.rsplit("/", 1)[-1]))
        elif server.kind == "zip":
            _unzip(archive, home)
        else:
            _untar(archive, home)

    def _npm(self, server: Pinned, home: Path) -> None:
        lock = server.lock_file
        if (real := _sha256(lock)) != server.sha256:
            raise ServerFailed(f"checksum mismatch of {lock.name}: expected {server.sha256}, got {real}")
        npm = on_path("npm")
        if npm is None:
            raise ServerFailed("needs npm on PATH")
        data = json.loads(lock.read_text(encoding="utf-8"))
        top = data["packages"][""]
        (home / "package.json").write_text(
            json.dumps({"name": top["name"], "version": top["version"], "private": True,
                        "dependencies": top["dependencies"]}), encoding="utf-8")
        shutil.copyfile(lock, home / "package-lock.json")
        done = subprocess.run(
            [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--no-update-notifier",
             "--global=false", f"--registry={_REGISTRY}"],
            cwd=home, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        )
        if done.returncode and any(code in done.stderr for code in _UNKNOWN_SIGNER_NPM):
            raise ServerFailed(f"npm ci ended with {done.returncode}: {_certificate_help('NODE_EXTRA_CA_CERTS')}")
        if done.returncode:
            last = [line for line in done.stderr.splitlines() if line.strip()][:3]
            raise ServerFailed(f"npm ci ended with {done.returncode}: {' | '.join(last)}")

    # ---- uninstall ---------------------------------------------------------

    def uninstall(self, name: str) -> tuple[list[Installed], list[Path]]:
        """Remove every installed version of `name`: (what went, files that are not ours and stay)."""
        gone, kept = [], []
        for item in self.installed():
            if item.name != name:
                continue
            if is_link(item.path) or self.root.resolve() not in item.path.resolve().parents:
                raise ServerFailed(f"{item.path} is not inside {self.root}; nothing was removed")
            data = self._receipt(item.path) or {}
            folders: set[Path] = set()
            for relative in [*data.get("files", []), RECEIPT]:
                path = item.path / _inside(relative)
                if item.path.resolve() not in (path.parent.resolve() / path.name).parents:
                    raise ServerFailed(f"{path} leads out of the install folder; stopped")
                path.unlink(missing_ok=True)
                folders.update(p for p in path.parents if item.path in p.parents or p == item.path)
            for folder in sorted(folders, key=lambda p: len(p.parts), reverse=True):
                try:
                    folder.rmdir()
                except OSError:
                    pass  # not empty: something in it is not ours
            if item.path.exists():
                kept += list(_entries(item.path))
            gone.append(item)
        try:
            (self.root / name).rmdir()
        except OSError:
            pass
        return gone, kept
