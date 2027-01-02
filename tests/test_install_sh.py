"""install.sh and `gye self` against a stand-in for the release pages on this computer, each test in a home of its own."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import tests  # noqa: F401

if os.name == "nt":
    raise unittest.SkipTest("install.sh is for macOS and Linux")

import fcntl
import pty

from gungye_wiki.adapters import installation
from gungye_wiki.adapters.program import LEGACY_SHIM_MARK, SHIM_MARK

ROOT = Path(__file__).resolve().parents[1]
PREPARING = "Gungye Wiki: preparing its environment, this once. On a slow network this takes a few minutes.\n"
REAL = 'RELEASES = "https://github.com/ko-itbuddy/gungye-wiki/releases"\nPROTOCOL = "=https"'


class _Releases:
    """What a test publishes: the files of each version, and which one is the latest."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.files: dict[str, bytes] = {}
        self.latest = ""
        self.asked: list[str] = []
        self.without_length: set[str] = set()
        releases = self

        class Handler(BaseHTTPRequestHandler):
            def do_HEAD(self) -> None:
                self.do_GET()

            def do_GET(self) -> None:
                releases.asked.append(self.path)
                if self.path == "/releases/latest":
                    self.send_response(302)
                    self.send_header("Location", f"/releases/tag/v{releases.latest}" if releases.latest else "/releases")
                    self.end_headers()
                    return
                body = b"page" if self.path.startswith(("/releases/tag/", "/releases")) and "/download/" not in self.path else releases.files.get(self.path)
                self.send_response(404 if body is None else 200)
                if self.path not in releases.without_length:
                    self.send_header("Content-Length", str(len(body or b"")))
                self.end_headers()
                if self.command != "HEAD":
                    with contextlib.suppress(ConnectionResetError, BrokenPipeError):
                        self.wfile.write(body or b"")

            def log_message(self, *_: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/releases"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def script(self) -> str:
        text = (ROOT / "install.sh").read_text(encoding="utf-8")
        assert REAL in text
        return text.replace(REAL, f'RELEASES = {self.url!r}\nPROTOCOL = "=http"').replace(
            "return Path(pwd.getpwuid(os.geteuid()).pw_dir)", f"return Path({str(self.home)!r})",
        ).replace(
            "  case $account in", f"  account={str(self.home)!r}\n  case $account in",
        )

    def publish(
        self, version: str, *, calls_itself: str = "", broken: bool = False,
        extra: tarfile.TarInfo | None = None, fail_command: str = "",
    ) -> None:
        name = f"gungye-wiki-{version}"
        packed = io.BytesIO()
        with tempfile.TemporaryDirectory() as folder, tarfile.open(fileobj=packed, mode="w:gz", compresslevel=1) as archive:
            tree = Path(folder) / name
            for part in ("gungye_wiki", "scripts"):
                shutil.copytree(ROOT / part, tree / part, ignore=shutil.ignore_patterns("__pycache__"))
            for part in ("pyproject.toml", "uv.lock"):
                shutil.copy(ROOT / part, tree / part)
            (tree / "install.sh").write_text(self.script(), encoding="utf-8")
            (tree / "문서.md").write_text("a name that is not ASCII", encoding="utf-8")
            (tree / "gungye_wiki" / "__init__.py").write_text(f'__version__ = "{calls_itself or version}"\n', encoding="utf-8")
            script = tree / "scripts" / "gye.py"
            script.write_text(script.read_text(encoding="utf-8").replace(
                "return Path(pwd.getpwuid(os.geteuid()).pw_dir)", f"return Path({str(self.home)!r})",
            ), encoding="utf-8")
            if broken:
                (tree / "scripts" / "gye.py").write_text("raise SystemExit(3)\n", encoding="utf-8")
            if fail_command:
                script = tree / "scripts" / "gye.py"
                source = script.read_text(encoding="utf-8")
                entry = "raise SystemExit(_start(args))"
                assert entry in source
                script.write_text(source.replace(entry, (
                    "code = _start(args)\n"
                    f"    raise SystemExit(code or (72 if args == [{fail_command!r}] else 0))"
                )), encoding="utf-8")
            archive.add(tree, name)
            if extra:
                archive.addfile(extra)
        at = f"/releases/download/v{version}"
        self.files[f"{at}/{name}.tar.gz"] = packed.getvalue()
        self.files[f"{at}/SHA256SUMS"] = f"{hashlib.sha256(packed.getvalue()).hexdigest()}  {name}.tar.gz\n".encode()
        self.latest = version


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.top / "home"
        self.open_folder = self.top / "open"
        self.tools = self.top / "tools"
        for folder in (self.home, self.open_folder, self.tools):
            folder.mkdir()
        self.uv(works=True)
        self.releases = _Releases(self.home)
        self.addCleanup(self.releases.close)
        self.program = self.home / ".local" / "share" / "gungye-wiki" / "program"
        self.gye = self.home / ".local" / "bin" / "gye"
        self.env = {
            "HOME": str(self.home), "PATH": f"{self.gye.parent}:{self.tools}:/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "C",
            "GUNGYE_WIKI_CONFIG_DIR": str(self.top / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(self.top / "cache"),
        }

    def uv(self, works: bool, said: str = "") -> None:
        """Stands in for uv: it finds this Python and starts it, and like uv leaves a Python in the environment it was given."""
        built = f'if [ "${{UV_PROJECT_ENVIRONMENT-}}" ]; then /bin/mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"; /bin/ln -sf \'{sys.executable}\' "$UV_PROJECT_ENVIRONMENT/bin/python"; fi'
        run = f"{built}; shift 3; exec '{sys.executable}' \"$@\"" if works else f"echo '{said}' >&2; exit 1"
        file = self.tools / "uv"
        file.write_text(f"#!/bin/sh\ncase \"$1 $2\" in ('python find') echo '{sys.executable}';; ('run --project') {run};; (--version*) ;; (*) exit 1;; esac\n")
        file.chmod(0o755)

    def pipe(self, text: str | None = None, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        """As `curl ... | sh -s -- ARGS` does it."""
        return subprocess.run(
            ["/bin/sh", "-s", "--", *args], input=self.releases.script() if text is None else text, cwd=self.open_folder,
            env={**self.env, **env}, capture_output=True, text=True, encoding="utf-8",
        )

    def run_anc(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(self.gye), *args], cwd=self.open_folder, env=self.env, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)

    def files_at_home(self) -> list[str]:
        return sorted(p.relative_to(self.home).as_posix() for p in self.home.rglob("*") if p.is_file())

    def install(self, version: str = "1.0.0") -> None:
        self.releases.publish(version)
        done = self.pipe()
        self.assertEqual(done.returncode, 0, done.stderr)

    def assert_version(self, version: str) -> None:
        self.assertTrue(self.run_anc("--version").stdout.startswith(f"Gungye Wiki {version} "))


class TestInstall(_Case):
    def write_legacy(self, marker: str, prefix: str = "") -> tuple[Path, bytes]:
        self.gye.parent.mkdir(parents=True, exist_ok=True)
        legacy = self.gye.with_name("anc")
        content = f"#!/bin/sh\n{prefix}# {marker}\nexit 0\n".encode()
        legacy.write_bytes(content)
        legacy.chmod(0o755)
        return legacy, content

    def write_execute_only_command(self, path: Path) -> bytes:
        source = Path("/bin/true")
        if not source.is_file():
            source = Path("/usr/bin/true")
        original = source.read_bytes()
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, path)
        path.chmod(0o111)
        return original

    def assert_execute_only_command(self, path: Path, original: bytes) -> None:
        self.assertEqual(path.stat().st_mode & 0o7777, 0o111)
        self.assertEqual(subprocess.run([path], env=self.env, check=False).returncode, 0)
        path.chmod(0o511)
        self.assertEqual(path.read_bytes(), original)

    @unittest.skipIf(os.geteuid() == 0, "root can read execute-only files")
    def test_install_keeps_an_execute_only_foreign_anc(self) -> None:
        legacy = self.gye.with_name("anc")
        original = self.write_execute_only_command(legacy)
        self.assertFalse(self.gye.exists())

        self.install()

        version = self.run_anc("--version")
        self.assertEqual(version.returncode, 0, version.stderr)
        self.assertTrue(version.stdout.startswith("Gungye Wiki 1.0.0 "))
        self.assert_execute_only_command(legacy, original)

    @unittest.skipIf(os.geteuid() == 0, "root can read execute-only files")
    def test_setup_refuses_an_execute_only_foreign_gye(self) -> None:
        original = self.write_execute_only_command(self.gye)
        self.releases.publish("1.0.0")

        done = self.pipe()

        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("was not written by this command; left alone", done.stderr)
        self.assert_execute_only_command(self.gye, original)

    def test_failed_help_restores_read_only_managed_shims(self) -> None:
        self.assert_failed_help_restores_read_only_managed_shims("")

    def test_retry_fills_a_version_directory_left_with_a_user_note(self) -> None:
        target = self.program / "versions" / "1.0.0"
        notes = target / "notes"
        notes.mkdir(parents=True)
        note = notes / "mine.md"
        note.write_text("keep this note\n", encoding="utf-8")
        self.releases.publish("1.0.0", fail_command="--help")

        failed = self.pipe(None, "1.0.0")

        self.assertEqual(failed.returncode, 1, failed.stdout)
        self.assertIn("the command gye could not be set to 1.0.0", failed.stderr)
        self.assertEqual(note.read_text(encoding="utf-8"), "keep this note\n")
        self.assertFalse((target / "scripts" / "gye").exists())
        self.assertFalse((target / ".shipped").exists())

        self.install("1.0.0")

        self.assert_version("1.0.0")
        self.assertEqual(note.read_text(encoding="utf-8"), "keep this note\n")
        self.assertNotIn("notes/mine.md", (target / ".shipped").read_text(encoding="utf-8").splitlines())

    def test_retry_recovers_payload_around_a_launcher_with_a_changed_mode(self) -> None:
        version = "1.0.0"
        target = self.program / "versions" / version
        launcher = target / "scripts" / "gye"
        launcher.parent.mkdir(parents=True)
        original = (ROOT / "scripts" / "gye").read_bytes()
        launcher.write_bytes(original)
        launcher.chmod(0o750)

        missing = self.pipe(None, "--unpack-only", version)

        self.assertEqual(missing.returncode, 1, missing.stdout)
        self.assertIn("could not be downloaded", missing.stderr)
        self.assertFalse((target / "scripts" / "gye.py").exists())

        self.releases.publish(version)
        conflicting = original + b"\n# Local change\n"
        launcher.write_bytes(conflicting)
        conflict = self.pipe(None, "--unpack-only", version)
        self.assertEqual(conflict.returncode, 1, conflict.stdout)
        self.assertIn("existing file differs from the release and was left alone", conflict.stderr)
        self.assertEqual(launcher.read_bytes(), conflicting)
        self.assertEqual(launcher.stat().st_mode & 0o7777, 0o750)
        self.assertFalse((target / ".shipped").exists())
        launcher.write_bytes(original)

        recovered = self.pipe(None, "--unpack-only", version)

        self.assertEqual(recovered.returncode, 0, recovered.stderr)
        self.assertTrue((target / "scripts" / "gye.py").is_file())
        self.assertEqual(launcher.read_bytes(), original)
        self.assertEqual(launcher.stat().st_mode & 0o7777, 0o750)

    def test_cached_reinstall_checks_the_ownership_index_without_downloading(self) -> None:
        version = "1.0.0"
        self.install(version)
        target = self.program / "versions" / version
        original_files = self.releases.files.copy()
        self.releases.files.clear()
        self.releases.asked.clear()

        for args in (("--unpack-only", version), (version,)):
            with self.subTest(args=args):
                cached = self.pipe(None, *args, GUNGYE_WIKI_SKIP_PLUGINS="1")
                self.assertEqual(cached.returncode, 0, cached.stderr)
        self.assertEqual(self.releases.asked, [])
        self.assert_version(version)

        missing = target / "문서.md"
        missing.unlink()
        self.releases.files.update(original_files)
        repaired = self.pipe(None, version, GUNGYE_WIKI_SKIP_PLUGINS="1")

        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        self.assertIn(f"/releases/download/v{version}/gungye-wiki-{version}.tar.gz", self.releases.asked)
        self.assertTrue(missing.is_file())
        self.assert_version(version)

    def test_retry_preserves_the_legacy_ownership_index(self) -> None:
        version = "1.0.0"
        self.releases.publish(version)
        args = (None, "--unpack-only", version)
        unpacked = self.pipe(*args)
        self.assertEqual(unpacked.returncode, 0, unpacked.stderr)
        target = self.program / "versions" / version
        index = target / ".shipped"
        entries = index.read_text(encoding="utf-8").splitlines()[::-1]
        missing = target / "scripts" / "gye.py"
        payload = missing.read_bytes()
        missing.unlink()

        for extra, message in (("notes.txt", "ownership index differs"), (entries[0], "duplicate path"),
                               (".", "invalid path in ownership index")):
            with self.subTest(extra=extra):
                conflicting = ("\n".join([*entries, extra]) + "\n").encode()
                index.write_bytes(conflicting)
                refused = self.pipe(*args)
                self.assertEqual(refused.returncode, 1, refused.stderr)
                self.assertIn(message, refused.stderr)
                self.assertEqual(index.read_bytes(), conflicting)
                self.assertFalse(missing.exists())

        for newline, encoding in (("\n", "utf-8"), ("\r\n", "utf-8-sig")):
            with self.subTest(encoding=encoding):
                missing.unlink(missing_ok=True)
                legacy = (newline.join(entries) + newline).encode(encoding)
                index.chmod(0o644)
                index.write_bytes(legacy)
                index.chmod(0o444)

                repaired = self.pipe(*args)

                self.assertEqual(repaired.returncode, 0, repaired.stderr)
                self.assertEqual(missing.read_bytes(), payload)
                self.assertEqual(index.read_bytes(), legacy)
                self.assertEqual(index.stat().st_mode & 0o7777, 0o444)

    def test_failed_help_restores_shims_with_a_hangul_comment(self) -> None:
        self.assert_failed_help_restores_read_only_managed_shims("# " + "가" * 100 + "\n")

    def test_failed_help_restores_shims_with_an_astral_comment(self) -> None:
        self.assert_failed_help_restores_read_only_managed_shims("# " + "\U0001f600" * 230 + "\n")

    def assert_failed_help_restores_read_only_managed_shims(self, prefix: str) -> None:
        legacy, legacy_original = self.write_legacy(LEGACY_SHIM_MARK, prefix)
        original = f"#!/bin/sh\n{prefix}# {SHIM_MARK}\nexit 0\n".encode()
        self.gye.write_bytes(original)
        for path in (self.gye, legacy):
            path.chmod(0o555)
        self.releases.publish("1.0.0", fail_command="--help")

        done = self.pipe()

        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("removed legacy anc shim", done.stdout)
        self.assertIn("the command gye could not be set to 1.0.0", done.stderr)
        for path, content in ((self.gye, original), (legacy, legacy_original)):
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(path.stat().st_mode & 0o7777, 0o555)
        self.assertEqual(subprocess.run([legacy], env=self.env, check=False).returncode, 0)

    def test_failed_same_version_reinstall_restores_read_only_shim_mode(self) -> None:
        self.releases.publish("1.0.0", fail_command="--help")
        unpack = self.pipe(None, "--unpack-only", "1.0.0")
        self.assertEqual(unpack.returncode, 0, unpack.stderr)
        unpacked = self.program / "versions" / "1.0.0"
        setup = subprocess.run(
            ["sh", unpacked / "scripts" / "gye", "setup"],
            env=self.env, stdin=subprocess.DEVNULL, capture_output=True, check=False,
        )
        self.assertEqual(setup.returncode, 0, setup.stderr)
        legacy, _ = self.write_legacy(LEGACY_SHIM_MARK)
        legacy.chmod(0o555)
        self.gye.chmod(0o555)
        gye_original = self.gye.read_bytes()
        legacy_original = legacy.read_bytes()

        done = self.pipe(None, "1.0.0")

        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(self.gye.read_bytes(), gye_original)
        self.assertEqual(self.gye.stat().st_mode & 0o7777, 0o555)
        self.assertEqual(legacy.read_bytes(), legacy_original)
        self.assertEqual(legacy.stat().st_mode & 0o7777, 0o555)

    def test_failed_setup_keeps_foreign_gye_with_a_late_marker_in_place(self) -> None:
        self.gye.parent.mkdir(parents=True)
        original = f"#!/bin/sh\n# {'x' * 350}\n# {SHIM_MARK}\nexit 0\n".encode()
        self.gye.write_bytes(original)
        self.gye.chmod(0o555)
        before = self.gye.stat()
        self.releases.publish("1.0.0")

        done = self.pipe()

        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("was not written by this command; left alone", done.stderr)
        self.assertEqual(self.gye.read_bytes(), original)
        after = self.gye.stat()
        self.assertEqual(after.st_mode & 0o7777, 0o555)
        self.assertEqual(after.st_ino, before.st_ino)
        self.assertEqual(after.st_ctime_ns, before.st_ctime_ns)

    def test_legacy_shim_is_restored_when_setup_or_help_fails(self) -> None:
        for command in ("--help", "setup"):
            with self.subTest(command=command):
                legacy, original = self.write_legacy(LEGACY_SHIM_MARK)
                self.assertEqual(subprocess.run([legacy], env=self.env, check=False).returncode, 0)
                self.assertFalse(self.gye.exists())
                self.releases.publish("1.0.0", fail_command=command)

                done = self.pipe()
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn("removed legacy anc shim", done.stdout)
                self.assertFalse(self.gye.exists())
                self.assertTrue(legacy.is_file())
                self.assertEqual(legacy.read_bytes(), original)
                self.assertEqual(legacy.stat().st_mode & 0o7777, 0o755)
                self.assertEqual(subprocess.run([legacy], env=self.env, check=False).returncode, 0)

    def test_failed_setup_leaves_a_foreign_anc_in_place(self) -> None:
        legacy, original = self.write_legacy("foreign command")
        before = legacy.stat()
        self.releases.publish("1.0.0", fail_command="setup")
        self.assertEqual(self.pipe().returncode, 1)
        self.assertEqual(legacy.read_bytes(), original)
        self.assertEqual(legacy.stat().st_ctime_ns, before.st_ctime_ns)

    def test_install_removes_the_legacy_shim_and_keeps_a_foreign_anc(self) -> None:
        legacy, _ = self.write_legacy(LEGACY_SHIM_MARK)
        self.install()
        self.assertFalse(legacy.exists())

        legacy, original = self.write_legacy("foreign command")
        before = legacy.stat()
        self.install("1.0.1")
        self.assertEqual(legacy.read_bytes(), original)
        self.assertEqual(legacy.stat().st_ctime_ns, before.st_ctime_ns)

    def test_one_line_installs_the_latest_release_and_one_command_takes_it_out(self) -> None:
        self.releases.publish("1.0.0")
        done = self.pipe()
        self.assertEqual(done.returncode, 0, done.stderr)
        for part in ("SHA-256 is the published one", str(self.program / "versions" / "1.0.0"), str(self.gye), "gye self uninstall", "by itself: off"):
            self.assertIn(part, done.stdout)
        self.assertIn(PREPARING, done.stderr)  # the install prepares it, not the first command after it
        self.assert_version("1.0.0")
        self.assertEqual({p.split("/")[1] for p in self.files_at_home()}, {"share", "bin"})
        self.assertEqual(list(self.open_folder.iterdir()), [])
        self.assertEqual([p.name for p in self.program.iterdir()], ["versions"])  # nothing of the download is left

        done = self.run_anc("self", "uninstall")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(self.files_at_home(), [])

    def test_a_version_can_be_named(self) -> None:
        for version in ("1.0.0", "1.1.0"):
            self.releases.publish(version)
        self.assertEqual(self.pipe(None, "1.0.0").returncode, 0)
        self.assert_version("1.0.0")

    def test_a_changed_archive_is_not_installed(self) -> None:
        self.releases.publish("1.0.0")
        path = "/releases/download/v1.0.0/gungye-wiki-1.0.0.tar.gz"
        right, sums = self.releases.files[path], self.releases.files[path.rpartition("/")[0] + "/SHA256SUMS"]
        changed = bytearray(right)
        changed[len(changed) // 2] ^= 1
        cases = {
            "one bit": (bytes(changed), sums), "cut off": (right[:-10], sums), "no sum": (right, b""),
            "sum of another file": (right, sums.replace(b"gungye-wiki-", b"other-")), "two sums": (right, sums + b"0" * 64 + b"  gungye-wiki-1.0.0.tar.gz\n"),
        }
        for name, (archive, listed) in cases.items():
            with self.subTest(name):
                self.releases.files[path], self.releases.files[path.rpartition("/")[0] + "/SHA256SUMS"] = archive, listed
                done = self.pipe()
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn("Nothing was installed", done.stderr)
                self.assertEqual(self.files_at_home(), [])

    def test_an_archive_that_leads_out_of_its_folder_is_not_unpacked(self) -> None:
        link = tarfile.TarInfo("gungye-wiki-1.0.0/out")
        link.type, link.linkname = tarfile.SYMTYPE, "/"
        for extra in (tarfile.TarInfo("gungye-wiki-1.0.0/../../../out"), tarfile.TarInfo("elsewhere/out"), link):
            with self.subTest(extra.name):
                self.releases.publish("1.0.0", extra=extra)
                done = self.pipe()
                self.assertEqual((done.returncode, "Nothing was installed" in done.stderr), (1, True), done.stderr)
                self.assertEqual(self.files_at_home(), [])

    def test_a_script_that_was_cut_off_does_nothing(self) -> None:
        self.releases.publish("1.0.0")
        text = self.releases.script()
        self.assertTrue(text.endswith('{ main "$@"; exit; }\n'))
        for end in [*range(0, len(text) - 40, 211), *range(len(text) - 40, len(text) - 2)]:
            self.pipe(text[:end])
            self.assertEqual((self.releases.asked, self.files_at_home()), ([], []), text[:end][-40:])

    def test_it_stops_before_it_changes_anything(self) -> None:
        self.releases.publish("1.0.0")
        for args, env, part in (
            (("latest",), {}, "is not a version"), (("1.0.0/../x",), {}, "is not a version"), (("9.9.9",), {}, "could not be downloaded"),
            ((), {"HOME": "here"}, "HOME"), ((), {"GUNGYE_WIKI_HOME": "here"}, "full path"),
        ):
            with self.subTest(args=args, env=env):
                done = self.pipe(None, *args, **env)
                self.assertEqual((done.returncode, part in done.stderr), (1, True), done.stderr)
                self.assertEqual(self.files_at_home(), [])
        self.releases.latest = ""
        self.assertIn("no published release", self.pipe().stderr)
        (self.tools / "uv").unlink()
        self.assertIn("https://docs.astral.sh/uv/", self.pipe().stderr)
        self.assertEqual((self.files_at_home(), list(self.open_folder.iterdir())), ([], []))

    def test_sudo_is_refused(self) -> None:
        root = self.tools / "id"
        root.write_text("#!/bin/sh\necho 0\n")
        root.chmod(0o755)
        for flags in ({}, {"SUDO_USER": "someone"}):
            done = self.pipe(None, **flags)
            self.assertEqual((done.returncode, "without sudo" in done.stderr, self.releases.asked), (1, True, []))

    def test_install_paths_stay_inside_the_disposable_home(self) -> None:
        destination = self.home / "custom destination"
        self.releases.publish("1.0.0")
        done = self.pipe(None, "--unpack-only", "1.0.0", GUNGYE_WIKI_HOME=str(destination / "../custom destination"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((destination / "program/versions/1.0.0/.shipped").is_file())
        self.assertFalse(self.gye.exists())
        sentinel = self.open_folder / "keep"
        sentinel.write_text("keep")
        aliases = self.home / "aliases"
        aliases.symlink_to(self.open_folder, target_is_directory=True)
        self.gye.parent.parent.mkdir(exist_ok=True)
        self.gye.parent.symlink_to(self.open_folder, target_is_directory=True)
        for variables in ({"HOME": str(self.open_folder)}, {"GUNGYE_WIKI_HOME": str(self.open_folder)},
                          {"GUNGYE_WIKI_HOME": str(aliases)}, {}):
            done = self.pipe(None, "1.0.0", **variables)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertEqual(list(self.open_folder.iterdir()), [sentinel])
            self.assertEqual(sentinel.read_text(), "keep")

    def test_install_lock_blocks_a_second_destination_and_releases_after_success(self) -> None:
        lock = self.home / ".gungye-wiki-install.lock"
        lock.mkdir()
        self.releases.publish("1.0.0")
        destination = self.home / "another destination"
        done = self.pipe(None, "1.0.0", GUNGYE_WIKI_HOME=str(destination))
        self.assertEqual((done.returncode, self.releases.asked, destination.exists()), (1, [], False), done.stderr)
        self.assertTrue(lock.is_dir())
        lock.rmdir()
        done = self.pipe(None, "--unpack-only", "1.0.0", GUNGYE_WIKI_HOME=str(destination))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(lock.exists())

    def test_download_and_archive_limits_leave_no_installed_files(self) -> None:
        self.releases.publish("1.0.0")
        self.releases.without_length.add("/releases/download/v1.0.0/gungye-wiki-1.0.0.tar.gz")
        for limit in ("ARCHIVE_LIMIT", "SUMS_LIMIT", "TAR_LIMIT", "FILE_LIMIT", "ENTRY_LIMIT"):
            with self.subTest(limit=limit):
                text = self.releases.script()
                source = "\n".join(f"{limit} = 1" if line.startswith(f"{limit} = ") else line for line in text.splitlines()) + "\n"
                done = self.pipe(source, "1.0.0")
                self.assertEqual((done.returncode, self.files_at_home()), (1, []), done.stderr)
                self.assertFalse((self.home / ".gungye-wiki-install.lock").exists())

    def test_a_program_of_the_open_folder_is_not_started(self) -> None:
        self.releases.publish("1.0.0")
        for name in ("uv", "git", "curl", "tar"):
            (self.open_folder / name).write_text(f"#!/bin/sh\necho started >>'{self.top}/started'\n")
            (self.open_folder / name).chmod(0o755)
        self.assertEqual(self.pipe(None, PATH=f":.:{self.env['PATH']}").returncode, 0)
        self.assertFalse((self.top / "started").exists())

    def test_a_command_of_somebody_else_stays(self) -> None:
        self.releases.publish("1.0.0")
        self.gye.parent.mkdir(parents=True)
        self.gye.write_text("#!/bin/sh\necho mine\n")
        done = self.pipe()
        self.assertEqual((done.returncode, "was not written by this command" in done.stderr), (1, True))
        self.assertEqual(self.files_at_home(), [".local/bin/gye"])
        self.assertIn("echo mine", self.gye.read_text())

    def test_a_program_that_does_not_start_or_has_another_number_is_not_installed(self) -> None:
        for wrong in ({"broken": True}, {"calls_itself": "3.0.0"}):
            self.releases.publish("1.0.0", **wrong)
            self.assertEqual(self.pipe().returncode, 1)
            self.assertEqual(self.files_at_home(), [])

    def test_shellcheck_finds_nothing(self) -> None:
        if not (checker := shutil.which("shellcheck")):
            self.skipTest("shellcheck is not on this computer")
        done = subprocess.run([checker, "-s", "sh", str(ROOT / "install.sh")], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout), (0, ""))


class TestHomeBehindALink(_Case):
    def test_install_and_update_when_a_parent_of_the_home_is_a_link(self) -> None:
        (self.top / "link").symlink_to(self.top, target_is_directory=True)  # /home -> /var/home
        self.env["HOME"] = str(self.top / "link" / "home")
        self.releases.publish("1.0.0")
        done = self.pipe()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.releases.publish("1.0.1")
        done = self.run_anc("self", "update")
        self.assertEqual((done.returncode, "to 1.0.1" in done.stdout), (0, True), done.stderr)
        self.assert_version("1.0.1")

    def test_a_home_elsewhere_stays_refused(self) -> None:
        done = self.pipe(HOME=str(self.open_folder))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("outside the user home", done.stderr)


class TestUpdate(_Case):
    def due(self) -> None:
        """A day has gone by."""
        (self.program / "last-check").unlink(missing_ok=True)

    def news(self) -> str:
        """What the update that started by itself tells, as soon as it has ended."""
        while not (self.program / "news.txt").is_file():
            time.sleep(0.05)
        time.sleep(0.1)
        return self.run_anc("default").stderr

    def test_a_higher_version_is_installed_and_the_one_before_stays(self) -> None:
        self.install()
        self.assertIn("is the latest", self.run_anc("self", "update").stdout)
        for version, there in (("1.0.1", ["1.0.0", "1.0.1"]), ("2.0.0", ["1.0.1", "2.0.0"])):
            self.releases.publish(version)
            done = self.run_anc("self", "update")
            self.assertEqual((done.returncode, f"to {version}" in done.stdout), (0, True), done.stderr)
            self.assert_version(version)
            self.assertEqual(sorted(p.name for p in (self.program / "versions").iterdir()), there)
        self.releases.latest = "1.0.0"
        self.assertIn("is the latest", self.run_anc("self", "update").stdout)
        self.assert_version("2.0.0")

    def test_a_wrong_sum_or_a_program_that_does_not_start_leaves_the_old_one(self) -> None:
        self.install()
        self.releases.publish("1.0.1", broken=True)
        done = self.run_anc("self", "update")
        self.assertEqual((done.returncode, "does not start" in done.stderr), (1, True), done.stderr)
        self.releases.publish("1.0.1")
        self.releases.files["/releases/download/v1.0.1/SHA256SUMS"] = b"0" * 64 + b"  gungye-wiki-1.0.1.tar.gz\n"
        done = self.run_anc("self", "update")
        self.assertEqual((done.returncode, "SHA-256" in done.stderr), (1, True), done.stderr)
        self.assert_version("1.0.0")
        self.assertEqual([p.name for p in (self.program / "versions").iterdir()], ["1.0.0"])

    def test_the_command_goes_back_when_the_new_one_does_not_start_from_there(self) -> None:
        self.install()
        before = self.gye.read_text()
        self.releases.publish("1.0.1")
        self.uv(works=False)
        self.assertEqual(self.pipe().returncode, 1)
        self.assertEqual(self.gye.read_text(), before)
        self.uv(works=True)
        self.assert_version("1.0.0")

    def test_a_version_whose_environment_cannot_be_prepared_is_not_put_in(self) -> None:
        self.releases.publish("1.0.0")
        causes = ("error: Failed to build the project", "error: Failed to fetch a package: the network is unreachable")
        for said in causes:
            with self.subTest("a first install", said=said):
                self.uv(works=False, said=said)
                done = self.pipe()
                self.assertEqual((done.returncode, said in done.stderr), (1, True), done.stderr)
                self.assertFalse(self.gye.exists())
                self.assertFalse(self.program.exists(), "nothing that says it is installed")
        self.uv(works=True)
        self.install()
        before = self.gye.read_text()
        self.releases.publish("1.0.1")
        for said in causes:
            with self.subTest("an update", said=said):
                self.uv(works=False, said=said)
                done = self.pipe()
                self.assertEqual((done.returncode, said in done.stderr), (1, True), done.stderr)
                self.assertEqual(self.gye.read_text(), before)
                self.assertEqual([p.name for p in (self.program / "versions").iterdir()], ["1.0.0"])
        self.uv(works=True)
        self.assertEqual(self.pipe().returncode, 0)
        self.assert_version("1.0.1")

    def test_nothing_changes_while_a_command_runs(self) -> None:
        self.install()
        self.releases.publish("1.0.1")
        with (self.program / "commands.lock").open("a") as file:
            fcntl.flock(file, fcntl.LOCK_SH)
            for verb in ("update", "uninstall"):
                done = self.run_anc("self", verb)
                self.assertEqual((done.returncode, "is running" in done.stderr), (1, True), done.stderr)
            self.assert_version("1.0.0")
            self.assertEqual(self.run_anc("default").returncode, 0)  # other commands go on beside it
        self.assertEqual(self.run_anc("self", "update").returncode, 0)
        self.assert_version("1.0.1")

    def test_by_itself_only_when_it_was_turned_on(self) -> None:
        self.install()
        self.releases.publish("1.0.1")
        self.releases.asked.clear()
        self.run_anc("default")
        self.assertIn("off", self.run_anc("self").stdout)
        self.assertEqual(self.run_anc("self", "auto", "on").returncode, 1)  # no terminal, so no person
        self.assertFalse(installation.auto_is_on(self.program))
        time.sleep(0.5)
        self.assertEqual(self.releases.asked, [])

        main, side = pty.openpty()
        self.addCleanup(os.close, main)
        done = subprocess.run([str(self.gye), "self", "auto", "on"], cwd=self.open_folder, env=self.env, stdin=side, stdout=side, stderr=side)
        os.close(side)
        self.assertEqual((done.returncode, installation.auto_is_on(self.program)), (0, True))

        self.run_anc("default")
        self.assertIn("updated from 1.0.0 to 1.0.1", self.news())
        self.assert_version("1.0.1")
        self.assertEqual(self.run_anc("default").stderr, "")  # said once
        self.assertIn("updated from 1.0.0 to 1.0.1", self.run_anc("self").stdout)

        self.releases.publish("1.0.2")
        self.releases.asked.clear()
        self.run_anc("default")  # not again on the same day
        self.assertEqual(self.run_anc("self", "auto", "off").returncode, 0)
        self.due()
        self.run_anc("default")
        time.sleep(0.5)
        self.assertEqual(self.releases.asked, [])

    def test_another_first_number_is_only_told_and_a_wrong_sum_too(self) -> None:
        self.install()
        installation.set_auto(self.program, True)
        self.releases.publish("2.0.0")
        self.run_anc("default")
        self.assertIn("2.0.0 is out. It is not installed by itself", self.news())
        self.releases.publish("1.0.1")
        self.releases.files["/releases/download/v1.0.1/SHA256SUMS"] = b""
        self.due()
        self.run_anc("default")
        self.assertIn("did not update by itself", self.news())
        self.assert_version("1.0.0")

    def test_a_knowledge_base_in_the_folder_of_the_program_is_never_deleted(self) -> None:
        self.install()
        own = self.program / "versions" / "1.0.0" / "wiki" / "kb.toml"
        own.parent.mkdir()
        own.write_text("mine")
        for version in ("1.0.1", "1.0.2"):
            self.releases.publish(version)
            done = self.run_anc("self", "update")
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("wiki/kb.toml", done.stdout)
        done = self.run_anc("self", "uninstall")
        self.assertEqual((done.returncode, "wiki/kb.toml" in done.stdout), (1, True))
        self.assertEqual((own.read_text(), self.gye.exists()), ("mine", False))
        self.assertEqual([p.name for p in (self.program / "versions").iterdir()], ["1.0.0"])

    def test_a_clone_is_not_changed(self) -> None:
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "self.py"), "uninstall"], env=self.env, capture_output=True, text=True)
        self.assertEqual((done.returncode, "git pull" in done.stderr), (1, True))


if __name__ == "__main__":
    unittest.main()
