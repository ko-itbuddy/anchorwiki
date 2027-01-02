# Installs Gungye Wiki for the current Windows user.
#   irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
#   $env:GUNGYE_WIKI_VERSION = "X.Y.Z"; irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex

param(
    [string]$Version = $env:GUNGYE_WIKI_VERSION,
    [switch]$Latest,
    [switch]$UnpackOnly
)

if (-not $Latest -and $Version -and $Version -notmatch '\A[0-9]+\.[0-9]+\.[0-9]+\z') {
    [Console]::Error.WriteLine("Gungye Wiki: '$Version' is not a version such as 1.2.3. Nothing was changed.")
    throw 'Gungye Wiki: installer exited with code 1.'
}

function Find-InstallerPython {
    $uv = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($uv) {
        $found = & $uv.Source python find --no-project --no-config --no-python-downloads '>=3.11'
        if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $found -PathType Leaf)) { return @($found) }
    }
    foreach ($name in @('py.exe', 'python.exe')) {
        $candidate = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($candidate) {
            $prefix = if ($name -eq 'py.exe') { @('-3') }
            & $candidate.Source @prefix -I -c 'import sys; sys.exit(sys.version_info < (3, 11))'
            if ($LASTEXITCODE -eq 0) { return @($candidate.Source) + @($prefix | Where-Object { $_ }) }
        }
    }
    if ($uv) {
        & $uv.Source --no-config python install 3.13 | Out-Host
        if ($LASTEXITCODE -eq 0) {
            $found = & $uv.Source python find --no-project --no-config --no-python-downloads '>=3.11'
            if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $found -PathType Leaf)) { return @($found) }
        }
    }
    throw 'Gungye Wiki: install uv (https://docs.astral.sh/uv/) or Python 3.11+.'
}

function Invoke-GungyeInstaller {
    # The Python below is also embedded in install.sh. Keep both copies identical.
    $source = @'
import contextlib
import ctypes
import filecmp
import gzip
import hashlib
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PureWindowsPath

RELEASES = "https://github.com/ko-itbuddy/gungye-wiki/releases"
PROTOCOL = "=https"
WINDOWS = isinstance(Path(), PureWindowsPath)
CHUNK = 65536
ARCHIVE_LIMIT = 200_000_000
SUMS_LIMIT = 65_536
TAR_LIMIT = 512_000_000
FILE_LIMIT = 500_000_000
ENTRY_LIMIT = 20_000
MANIFEST_LIMIT = 16_000_000
SHIM_MARK = b"gungye-wiki shim, written by scripts/gye.py setup"
LEGACY_MARK = b"anchorwiki shim, written by scripts/anc.py setup"


def account_home():
    if WINDOWS:
        profile = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 40, None, 0, profile):
            raise ValueError("cannot find the current user's profile")
        return Path(profile.value)
    import pwd

    return Path(pwd.getpwuid(os.geteuid()).pw_dir)


def link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def inspect(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def invalid_windows_component(component):
    return (PureWindowsPath(component).is_reserved() or component.endswith((".", " "))
            or any(char in component for char in ':*?<>|"'))


def in_home(root, path):
    """The path written from root, also when root is reached by another name: through a link to it or above
    it, or in other letter case. Links below root stay as written. None when the path is not in root."""
    if path.is_relative_to(root):
        return path
    for above in (*reversed(path.parents), path):
        try:
            same = os.path.samefile(above, root)
        except OSError:
            continue
        if same:
            return root / path.relative_to(above)
    return None


def local_path(root, path, *, file=False):
    if not path.is_absolute():
        raise ValueError(f"{path} must be a full path under {root}")
    written = Path(os.path.abspath(path))
    path = in_home(root, written)
    if path is None:
        raise ValueError(f"{written} is outside the user home {root}")
    current = root
    for component in path.relative_to(root).parts:
        if WINDOWS and invalid_windows_component(component):
            raise ValueError(f"invalid Windows path: {path}")
        current /= component
        info = inspect(current)
        if info and (link(info) or not (stat.S_ISREG if file and current == path else stat.S_ISDIR)(info.st_mode)):
            raise ValueError(f"unexpected file or linked path: {current}")
    return path


def curl(*args):
    return ["curl.exe" if WINDOWS else "curl", "--disable", "-fsSL", "--proto", PROTOCOL,
            "--proto-redir", PROTOCOL, "--connect-timeout", "20", "--max-time", "600", *args]


def is_version(value):
    return re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value) is not None


def latest_version():
    result = subprocess.run(curl("-I", "-o", os.devnull, "-w", "%{url_effective}", RELEASES + "/latest"),
                            capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError("the latest release could not be looked up. Nothing was changed.")
    version = result.stdout.rpartition("/tag/v")[2]
    if not is_version(version):
        raise ValueError(f"no published release was found at {RELEASES}. Nothing was changed.")
    return version


def copy_bounded(source, destination, limit):
    while data := source.read(min(CHUNK, limit + 1)):
        limit -= len(data)
        if limit < 0:
            raise ValueError("size limit exceeded")
        destination.write(data)


def download(url, path, limit):
    try:
        with path.open("xb") as destination, subprocess.Popen(
            curl("--max-filesize", str(limit), url), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        ) as process:
            try:
                copy_bounded(process.stdout, destination, limit)
                if process.wait():
                    raise ValueError("curl failed")
            finally:
                if process.poll() is None:
                    process.kill()
    except (OSError, ValueError) as error:
        raise ValueError(f"{path.name} could not be downloaded: {error}. Nothing was installed.") from error


class ArchiveReader:
    # tarfile reads extended headers in one call. Bound each such allocation too.
    def __init__(self, stream):
        self.stream = stream

    def read(self, size):
        if size > 1_048_576:
            raise ValueError("archive header size limit exceeded")
        return self.stream.read(size)

    def seek(self, offset, whence=0):
        return self.stream.seek(offset, whence)

    def tell(self):
        return self.stream.tell()


def unpack(archive, work, name):
    expanded = work / "archive.tar"
    with gzip.open(archive) as source, expanded.open("xb") as destination:
        copy_bounded(source, destination, TAR_LIMIT)
    shipped = []
    seen = set()
    total = 0
    with expanded.open("rb") as stream, tarfile.open(fileobj=ArchiveReader(stream), mode="r:") as listing:
        for number, member in enumerate(listing, 1):
            if number > ENTRY_LIMIT:
                raise ValueError("archive entry count limit exceeded")
            total += member.size
            if member.size < 0 or total > FILE_LIMIT:
                raise ValueError("archive file size limit exceeded")
            parts = member.name.split("/")
            if (parts[0] != name or len(parts) > 64 or any(
                part in ("", ".", "..") or any(ord(char) < 32 or ord(char) == 127 for char in part) or "\\" in part
                for part in parts
            ) or (not member.isdir() and (not member.isfile() or member.issparse() or len(parts) < 2))
                  or (member.isdir() and member.size != 0) or parts[1:] == [".shipped"]):
                raise ValueError(f"the archive holds an unsafe entry: {member.name!r}. Nothing was installed.")
            path = local_path(work, work.joinpath(*parts), file=not member.isdir())
            if path in seen:
                raise ValueError(f"duplicate archive entry: {member.name!r}")
            seen.add(path)
            if member.isdir():
                path.mkdir(parents=True, exist_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with listing.extractfile(member) as source, path.open("xb") as destination:
                shutil.copyfileobj(source, destination, CHUNK)
            path.chmod(0o644 | (member.mode & 0o111))
            shipped.append("/".join(parts[1:]))
        # tarfile can treat an invalid header after a valid entry as EOF. Require the tar end blocks.
        stream.seek(listing.offset)
        if stream.read(1024) != bytes(1024) or any(block.strip(b"\0") for block in iter(lambda: stream.read(CHUNK), b"")):
            raise ValueError("the archive listing did not end cleanly")
    root = work / name
    manifest = ("\n".join(sorted(shipped)) + "\n").encode("utf-8")
    if len(manifest) > MANIFEST_LIMIT:
        raise ValueError("ownership index size limit exceeded")
    (root / ".shipped").write_bytes(manifest)
    return root


def launcher(path, *args, capture=False):
    if WINDOWS:
        argv = [str(path), *args]
    elif path.name == "gye" and path.parent.name == "scripts":
        argv = ["/bin/sh", str(path), *args]
    else:
        argv = [str(path), *args]
    return subprocess.run(argv, stdin=subprocess.DEVNULL, check=True, encoding="utf-8", errors="replace",
                          stdout=subprocess.PIPE if capture else subprocess.DEVNULL if args == ("--help",) else None)


def check_version(path, version):
    try:
        says = launcher(path, "--version", capture=True).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(f"version {version} does not start here") from error
    if not says.startswith(f"Gungye Wiki {version} "):
        raise ValueError(f"the archive of {version} calls itself: {says.strip()}")


def expand(work, version, command_name):
    name = f"gungye-wiki-{version}"
    archive = work / (name + ".tar.gz")
    sums = work / "SHA256SUMS"
    for path, limit in ((archive, ARCHIVE_LIMIT), (sums, SUMS_LIMIT)):
        download(f"{RELEASES}/download/v{version}/{path.name}", path, limit)
    expected = [row[0].lower() for line in sums.read_bytes().splitlines()
                if len(row := line.split(maxsplit=1)) == 2 and row[1] in (archive.name.encode(), b"*" + archive.name.encode())]
    with archive.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest().encode()
    if expected != [actual]:
        raise ValueError(f"the SHA-256 of {archive.name} does not match SHA256SUMS. Nothing was installed.")
    root = unpack(archive, work, name)
    if not (root / "scripts" / "self.py").is_file():
        raise ValueError(f"version {version} cannot be installed this way")
    check_version(root / "scripts" / command_name, version)
    return root


def stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns,
            getattr(info, "st_file_attributes", 0))


def marked(path, marker):
    info = inspect(path)
    if not info or link(info) or not stat.S_ISREG(info.st_mode):
        return False
    try:
        with path.open("rb") as stream:
            return marker in stream.read(4096)
    except OSError:
        return False


def backup_shim(path, marker, backup):
    info = inspect(path)
    if info and marked(path, marker):
        shutil.copy2(path, backup)
    return stamp(info) if info else None


def restore_shim(home, path, marker, backup, before, target):
    local_path(home, path, file=True)
    current = inspect(path)
    if current and stamp(current) == before:
        return
    if current:
        # Only replace a command written for this installation. Preserve unrelated files.
        if not marked(path, marker):
            return
        with path.open("rb") as stream:
            command = stream.read(8192)
        canonical = str(target.resolve(strict=True))
        spelling = canonical.replace("'", "'\\''") if not WINDOWS else canonical
        encoded = spelling.encode("utf-8")
        if WINDOWS:
            starts_target = b'--project "' + encoded + b'"' in command
        else:
            starts_target = b"'" + encoded + b"/scripts/gye'" in command
        if not starts_target:
            return
    if backup.exists():
        with tempfile.TemporaryDirectory(prefix=".gye-restore.", dir=path.parent) as staging:
            replacement = Path(staging) / path.name
            shutil.copy2(backup, replacement)
            if WINDOWS and current and current.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                path.chmod(stat.S_IWRITE)
            try:
                replacement.replace(path)
            except OSError:
                if WINDOWS and current:
                    ctypes.windll.kernel32.SetFileAttributesW(str(path), current.st_file_attributes)
                raise
        if WINDOWS:
            attributes = before[-1] & 0x27  # readonly, hidden, system, archive
            if not ctypes.windll.kernel32.SetFileAttributesW(str(path), attributes or 0x80):
                raise OSError(f"cannot restore attributes for {path}")
    elif current and before is None:
        path.unlink()


def remove_placed(home, target, placed):
    # Only unlink files whose recorded identity and metadata still match this run's snapshot.
    for relative, prior in reversed(placed):
        path = target / relative
        directory = stat.S_ISDIR(prior[2])
        try:
            local_path(home, path, file=not directory)
        except ValueError:
            continue
        current = inspect(path)
        if current and (stamp(current)[:3] == prior[:3] if directory else stamp(current) == prior):
            if directory:
                with contextlib.suppress(OSError):
                    path.rmdir()
            else:
                path.unlink()


def read_manifest(target):
    manifest = local_path(target, target / ".shipped", file=True)
    try:
        with manifest.open("rb") as stream:
            data = stream.read(MANIFEST_LIMIT + 1)
    except FileNotFoundError:
        return None
    if len(data) > MANIFEST_LIMIT:
        raise ValueError(f"ownership index size limit exceeded: {manifest}")
    entries = data.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n")
    if entries.count("\n") >= ENTRY_LIMIT:
        raise ValueError(f"ownership index entry count limit exceeded: {manifest}")
    indexed = set()
    for entry in entries.split("\n"):
        parts = entry.split("/")
        if any(
            part in ("", ".", "..") or "\\" in part or any(ord(char) < 32 or ord(char) == 127 for char in part)
            or (WINDOWS and invalid_windows_component(part))
            for part in parts
        ):
            raise ValueError(f"invalid path in ownership index {manifest}: {entry!r}")
        path = Path(*parts)
        if path == Path(".shipped") or path in indexed:
            raise ValueError(f"unexpected or duplicate path in ownership index {manifest}: {entry!r}")
        indexed.add(path)
    return indexed


def payload_is_present(target, command_name):
    indexed = read_manifest(target)
    required = (f"scripts/{command_name}", "scripts/gye.py", "scripts/self.py", "gungye_wiki/__init__.py",
                "pyproject.toml", "uv.lock")
    return (indexed is not None and all(Path(entry) in indexed for entry in required)
            and all(local_path(target, target / member, file=True).is_file() for member in indexed))


def fill_existing(home, target, root, placed):
    # A rollback can leave user files in this version. Add release files without replacing any of them.
    # Publish the ownership index after its files so a retry can recognize a complete payload.
    for source in sorted(root.rglob("*"), key=lambda path: (path == root / ".shipped", path)):
        relative = source.relative_to(root)
        prior = stamp(source.lstat())
        directory = stat.S_ISDIR(prior[2])
        path = local_path(home, target / relative, file=not directory)
        if directory:
            try:
                path.mkdir()
            except FileExistsError:
                local_path(home, path)
            else:
                placed.append((relative, stamp(path.lstat())))
        else:
            placed.append((relative, prior))
            try:
                os.link(source, path)  # Never replace an existing file.
            except FileExistsError:
                placed.pop()
                local_path(home, path, file=True)
                if source == root / ".shipped":
                    if read_manifest(target) != read_manifest(root):
                        raise ValueError(f"existing ownership index differs from the release and was left alone: {path}") from None
                elif not filecmp.cmp(source, path, shallow=False):
                    raise ValueError(f"existing file differs from the release and was left alone: {path}") from None


@contextlib.contextmanager
def install_lock(account):
    path = account / ".gungye-wiki-install.lock"
    try:
        path.mkdir(mode=0o700)
    except FileExistsError as error:
        raise ValueError(f"another installation is running or left a lock at {path}") from error
    try:
        yield
    finally:
        path.rmdir()


@contextlib.contextmanager
def create_directories(home, destination):
    created = []
    path = home
    try:
        for part in destination.relative_to(home).parts:
            path /= part
            try:
                path.mkdir()
            except FileExistsError:
                local_path(home, path)
            else:
                created.append((path, stamp(path.lstat())[:3]))
        yield
    finally:
        for path, identity in reversed(created):
            with contextlib.suppress(OSError, ValueError):
                local_path(home, path)
                if stamp(path.lstat())[:3] == identity:
                    path.rmdir()


def install(home, program, version, unpack_only):
    command_name = "gye.cmd" if WINDOWS else "gye"
    shim_dir = home / ".local" / "bin"
    command = shim_dir / command_name
    legacy = shim_dir / ("anc.cmd" if WINDOWS else "anc")
    versions = program / "versions"
    target = local_path(home, versions / version)
    target_cmd = local_path(home, target / "scripts" / command_name, file=True)
    if not unpack_only:
        local_path(home, command, file=True)
        # Existing foreign legacy commands are allowed, but setup must not traverse a linked parent.
        local_path(home, legacy.parent)
    with create_directories(home, versions), tempfile.TemporaryDirectory(prefix="new.", dir=program) as staging:
        work = Path(staging)
        placed = []
        backups = []
        try:
            if not payload_is_present(target, command_name):
                root = expand(work, version, command_name)
                if target.exists():
                    local_path(home, target)
                    fill_existing(home, target, root, placed)
                else:
                    paths = [root, *sorted(root.rglob("*"))]
                    placed = [(path.relative_to(root), stamp(path.lstat())) for path in paths]
                    if inspect(target):
                        raise ValueError(f"the destination appeared while installing: {target}")
                    root.rename(target)
                print(f"Gungye Wiki {version}: the SHA-256 is the published one. Unpacked to {target}", flush=True)
            if unpack_only:
                return
            for path, marker in ((command, SHIM_MARK), (legacy, LEGACY_MARK)):
                backup = work / (path.name + ".before")
                before = backup_shim(path, marker, backup)
                backups.append((path, marker, backup, before))
            try:
                launcher(target_cmd, "setup")
                local_path(home, command, file=True)
                check_version(command, version)
                launcher(command, "--help")
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                raise ValueError(f"the command gye could not be set to {version}: {error}") from error
        except BaseException:
            for path, marker, backup, before in backups:
                if path == legacy and (not backup.exists() or inspect(legacy)):
                    continue
                try:
                    restore_shim(home, path, marker, backup, before, target)
                except (OSError, ValueError) as error:
                    print(f"Gungye Wiki: could not restore {path}: {error}", file=sys.stderr)
            remove_placed(home, target, placed)
            raise
    if not os.environ.get("GUNGYE_WIKI_SKIP_PLUGINS"):
        with contextlib.suppress(OSError, subprocess.CalledProcessError):
            launcher(command, "self", "plugins", "--yes")
    print(f"Gungye Wiki {version} is installed.\n  the program: {target}\n  the command: {command}\n"
          "  updates: gye self update (by itself: off, gye self auto on)\n"
          "  plugins: gye self plugins\n  uninstall: gye self uninstall")


def main(args):
    if args == ["--latest"]:
        print(latest_version())
        return
    unpack_only = args[:1] == ["--unpack-only"]
    args = args[1:] if unpack_only else args
    if len(args) > 1 or (args and not is_version(args[0])):
        raise ValueError(f"{args[0]!r} is not a version such as 1.2.3. Nothing was changed.")
    account = account_home().resolve(strict=True)
    key = "USERPROFILE" if WINDOWS else "HOME"
    try:
        home = local_path(account, Path(os.environ.get(key) or account))
    except ValueError as error:
        raise ValueError(f"{key}: {error}") from error
    os.environ[key] = str(home)
    program = local_path(home, Path(os.environ.get("GUNGYE_WIKI_HOME") or home / ".local/share/gungye-wiki") / "program")
    for tool, url in (("git", "https://git-scm.com/downloads"), ("uv", "https://docs.astral.sh/uv/getting-started/installation/")):
        if not shutil.which(tool):
            raise ValueError(f"it needs {tool}. Install it, then run again: {url}")
    version = args[0] if args else latest_version()
    with install_lock(account):
        local_path(home, program)
        install(home, program, version, unpack_only)


def interrupted(signum, frame):
    raise KeyboardInterrupt


for name in ("SIGHUP", "SIGTERM"):
    if hasattr(signal, name):
        signal.signal(getattr(signal, name), interrupted)
try:
    main(sys.argv[1:])
except KeyboardInterrupt:
    print("Gungye Wiki: installation interrupted", file=sys.stderr)
    raise SystemExit(130)
except (OSError, ValueError, RuntimeError, tarfile.TarError, EOFError, subprocess.SubprocessError, KeyError) as error:
    print(f"Gungye Wiki: {error}", file=sys.stderr)
    raise SystemExit(1)
'@
    $installerArgs = @()
    if ($Latest) { $installerArgs += '--latest' }
    else {
        if ($UnpackOnly) { $installerArgs += '--unpack-only' }
        if ($Version) { $installerArgs += $Version }
    }
    $command = @(Find-InstallerPython)
    $python = $command[0]
    $prefix = @($command | Select-Object -Skip 1)
    $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $source | & $python @prefix -I -X utf8 - @installerArgs
    if ($LASTEXITCODE -ne 0) { throw "Gungye Wiki: installer exited with code $LASTEXITCODE." }
}

$previousPath = $env:Path
$previousEncoding = [Console]::OutputEncoding
$previousErrorPreference = $ErrorActionPreference
$previousCurrentDirectoryLookup = $env:NoDefaultCurrentDirectoryInExePath
$ErrorActionPreference = 'Stop'
try {
    # Only absolute entries are eligible to supply the bootstrap executables.
    $env:Path = (($previousPath -split ';') | ForEach-Object { $_.Trim('"') } |
        Where-Object { $_ -match '^(?:[a-zA-Z]:[/\\]|\\\\[^\\])' }) -join ';'
    $env:NoDefaultCurrentDirectoryInExePath = '1'
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    Invoke-GungyeInstaller
} finally {
    $env:Path = $previousPath
    $env:NoDefaultCurrentDirectoryInExePath = $previousCurrentDirectoryLookup
    $ErrorActionPreference = $previousErrorPreference
    [Console]::OutputEncoding = $previousEncoding
}
