"""Language servers: the client, the installer, the command and the answers the map uses.

A small invented server covers the failures; tests that need a real server are skipped
where it is not installed.
"""

from __future__ import annotations

import contextlib
import ctypes
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.lsp import catalog as catalog_module  # noqa: E402
from kagkit.adapters.lsp.catalog import Pinned, Ready, find, load_catalog  # noqa: E402
from kagkit.adapters.lsp.client import LspClient  # noqa: E402
from kagkit.adapters.lsp.patience import (  # noqa: E402
    Patience, Watch, _Entry, _proc_seconds, _ps_seconds, _windows_seconds, cpu_seconds,
)
from kagkit.adapters.lsp.installer import RECEIPT, Installer  # noqa: E402
from kagkit.adapters.lsp.pool import LocalServers  # noqa: E402
from kagkit.adapters.lsp.probe import check  # noqa: E402
from kagkit.adapters.lsp.spring import CANARY, SpringServer  # noqa: E402
from kagkit.adapters.lsp.workspace import Workspace, read_jsonc  # noqa: E402
from kagkit.adapters.route_map.spring_routes import SpringRouteReader  # noqa: E402
from kagkit.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from kagkit.domain.route_map import MapConfig, show_path  # noqa: E402
from kagkit.ports.lsp import FrameworkRoute, ServerFailed, ServerUse  # noqa: E402
from scripts import anc, lsp  # noqa: E402
from tests.effort import HUNG_AFTER, must_end  # noqa: E402

HAS_PARSERS = importlib.util.find_spec("tree_sitter_java") is not None


def _ready(name: str) -> bool:
    try:
        server = load_catalog()[name]
        find(server, Installer().home(server))
        return HAS_PARSERS
    except ServerFailed:
        return False


NEEDS_TS = unittest.skipUnless(_ready("typescript"), "TypeScript language server or parsers missing")
NEEDS_SPRING = unittest.skipUnless(_ready("java") and _ready("spring"), "Spring language server or parsers missing")
NEEDS_JAVA = unittest.skipUnless(_ready("java"), "Java language server or parsers missing")

FAKE = r'''
import json, os, sys
mode = sys.argv[1]
def read():
    size = 0
    while (line := sys.stdin.buffer.readline()) not in (b"\r\n", b""):
        if line.lower().startswith(b"content-length"): size = int(line.split(b":")[1])
    if not size: sys.exit(0)
    return json.loads(sys.stdin.buffer.read(size))
def write(data):
    body = json.dumps(data, ensure_ascii=False).encode()
    sys.stdout.buffer.write(b"Content-Type: x\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
    sys.stdout.buffer.flush()
while True:
    m = read(); method = m.get("method")
    if method == "initialize":
        if mode == "refuse":
            write({"id": m["id"], "error": {"code": -32603, "message": "quoted line of code"}})
            continue
        write({"id": 99, "method": "workspace/configuration",
               "params": {"items": [{"section": "a.b"}, {"section": "none"}]}})
        asked = read()
        write({"method": "$/hello", "params": asked["result"]})
        write({"id": m["id"], "result": {"capabilities": {"definitionProvider": True}}})
        write({"method": "$/progress", "params": {"token": 1, "value": {"kind": "end"}}})
    elif method == "textDocument/definition":
        if mode == "silent": continue
        if mode == "die": sys.stderr.write("x" * 200000); sys.exit(3)
        write({"id": m["id"], "result": [] if mode == "empty" else {"text": "한글"}})
    elif method == "shutdown": write({"id": m["id"], "result": None})
    elif method == "exit": sys.exit(0)
'''


class FakeServerCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        (self.folder / "fake.py").write_text(FAKE, encoding="utf-8")

    def command(self, mode: str) -> tuple[str, ...]:
        return (sys.executable, str(self.folder / "fake.py"), mode)


class TestClient(FakeServerCase):
    def client(self, mode: str, **more) -> LspClient:
        client = LspClient(self.command(mode), str(self.folder), patience=Patience(10, 30), **more)
        self.addCleanup(client.close)
        return client

    def test_answers_and_server_questions(self) -> None:
        client = self.client("good", settings={"a": {"b": 7}})
        self.assertTrue(client.request("initialize", {})["capabilities"]["definitionProvider"])
        self.assertEqual(client.request("textDocument/definition", {}), {"text": "한글"})
        self.assertIn(("$/hello", [7, None]), client.notes)

    def test_silence_death_and_refusal_are_failures_not_empty_answers(self) -> None:
        for mode, expected in (("silent", "no answer"), ("die", "stopped")):
            with self.subTest(mode):
                client = self.client(mode)
                client.request("initialize", {})
                with self.assertRaisesRegex(ServerFailed, expected):
                    client.request("textDocument/definition", {}, timeout=0.5 if mode == "silent" else HUNG_AFTER)
        with self.assertRaises(ServerFailed) as caught:
            self.client("refuse").request("initialize", {})
        self.assertNotIn("quoted", str(caught.exception))

    def test_a_program_that_is_not_there(self) -> None:
        with self.assertRaisesRegex(ServerFailed, "cannot start"):
            LspClient([str(self.folder / "nothing")], str(self.folder))

    @unittest.skipIf(os.name == "nt", "process groups")
    def test_children_of_the_server_are_stopped(self) -> None:
        marker = self.folder / "pid"
        script = (
            "import subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            f"open({str(marker)!r}, 'w').write(str(p.pid))\ntime.sleep(60)\n")
        client = LspClient([sys.executable, "-c", script], str(self.folder))
        end = time.monotonic() + HUNG_AFTER
        while not (marker.exists() and marker.read_text()) and time.monotonic() < end:
            time.sleep(0.02)
        with mock.patch.object(client, "request", side_effect=ServerFailed("x")):
            client.close()
        with must_end("the child of the server still runs"):
            while True:
                try:
                    os.kill(int(marker.read_text()), 0)
                except ProcessLookupError:
                    return
                time.sleep(0.02)


# Slow in four ways, each longer than the patience of these tests; then it lists what it knows.
SLOW = r'''
import json, sys, time
mode, wait, begun = sys.argv[1], float(sys.argv[2]), time.monotonic()
def read():
    size = 0
    while (line := sys.stdin.buffer.readline()) not in (b"\r\n", b""):
        if line.lower().startswith(b"content-length"): size = int(line.split(b":")[1])
    if not size: sys.exit(0)
    return json.loads(sys.stdin.buffer.read(size))
def write(data):
    body = json.dumps(data).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    sys.stdout.buffer.flush()
def work():
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if mode == "notes": write({"method": "$/progress", "params": {"token": 1, "value": {"kind": "report"}}}); time.sleep(0.2)
        elif mode == "logs": write({"method": "window/logMessage", "params": {"message": "x"}}); time.sleep(0.2)
        elif mode == "silent": time.sleep(0.2)
while True:
    m = read(); method = m.get("method")
    if method == "initialize": write({"id": m["id"], "result": {"capabilities": {}}})
    elif method == "initialized":
        begun = time.monotonic()
        if mode in ("work", "notes", "logs", "silent"): work()
        write({"method": "$/progress", "params": {"token": 1, "value": {"kind": "end"}}})
    elif method == "textDocument/definition": write({"id": m["id"], "result": [{"uri": "file:///A.php"}]})
    elif method == "workspace/symbol":
        if mode == "die": sys.exit(3)
        done = time.monotonic() - begun > wait and mode == "grow"
        names = ["/r%d" % i for i in range(1 + int((min(time.monotonic() - begun, wait) if mode == "grow" else 0) / 0.5))]
        spot = {"uri": sys.argv[3], "range": {"start": {"line": 0}, "end": {"line": 0}}}
        write({"id": m["id"], "result": [
            {"name": "@" + n + " -- GET", "location": spot} for n in names + ["/anchorwiki-canary"] * done]})
    elif method == "shutdown": write({"id": m["id"], "result": None})
    elif method == "exit": sys.exit(0)
'''


class TestPatience(unittest.TestCase):
    PATIENCE = Patience(2.0, 60.0)

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        (self.folder / "slow.py").write_text(SLOW, encoding="utf-8")

    def ready(self, mode: str, wait: float, name: str = "php") -> Ready:
        file = (self.folder / "A.java").as_uri()
        return Ready(pinned(name=name), (sys.executable, str(self.folder / "slow.py"), mode, str(wait), file), "1.0", "")

    def spring(self, mode: str, wait: float, patience: Patience) -> SpringServer:
        java = LspClient(self.ready("quick", 0).command, str(self.folder))
        self.addCleanup(java.close)
        space = mock.Mock(root=self.folder, name_of=lambda uri: "A.java")
        server = SpringServer(self.ready(mode, wait, "spring"), java, space, self.folder, patience)
        self.addCleanup(server.client.close)
        self.java = java
        return server

    def test_a_slow_server_that_works_is_waited_for(self) -> None:
        for mode in ("work", "notes"):
            with self.subTest(mode):
                self.assertTrue(check(self.ready(mode, 5.0), self.folder / mode, self.PATIENCE)[0])  # it answers after 5 s, past the quiet time

    def test_a_silent_one_is_given_up_and_its_log_is_no_progress(self) -> None:
        for mode in ("silent", "logs"):
            with self.subTest(mode), self.assertRaisesRegex(
                    ServerFailed, "did not say that it is ready: nothing moved for 2 s; .*anc doctor"):
                check(self.ready(mode, 40.0), self.folder / mode, self.PATIENCE)

    def test_the_upper_limit_ends_the_wait_for_a_busy_one(self) -> None:
        with self.assertRaisesRegex(ServerFailed, "still working after 4 s, the upper limit; .*less busy"):
            check(self.ready("work", 40.0), self.folder / "most", Patience(3.0, 4.0))

    def test_routes_are_taken_only_with_the_known_one(self) -> None:
        found = self.spring("grow", 5.0, self.PATIENCE).routes()  # it grows for longer than the patience
        self.assertEqual({r.path for r in found}, {f"/r{i}" for i in range(11)})
        self.assertNotIn(CANARY, {r.path for r in found})
        with self.assertRaisesRegex(ServerFailed, "known to be there: nothing moved for 2 s"):
            self.spring("stuck", 0.0, self.PATIENCE).routes()  # a list that stays the same, without it

    def test_a_dead_server_or_a_dead_partner_is_noticed_at_once(self) -> None:
        patient = Patience(10 * HUNG_AFTER, 20 * HUNG_AFTER)  # waiting it out is a hang
        with must_end("a dead server is waited for"):
            with self.assertRaisesRegex(ServerFailed, "stopped by itself"):
                self.spring("die", 0.0, patient).routes()
            server = self.spring("stuck", 0.0, patient)
            self.java.close()
            with self.assertRaisesRegex(ServerFailed, "stopped by itself"):
                server.routes()

    def test_what_a_partner_does_counts(self) -> None:
        class Server:
            dead, heard, used = "", 0, 0.0

            def cpu_seconds(self) -> float:
                return self.used

        own, partner, now = Server(), Server(), [0.0]
        with mock.patch("kagkit.adapters.lsp.patience.time.monotonic", lambda: now[0]):
            watch = Watch([own, partner], Patience(60, 900), "x")
            for _ in range(5):  # 10 % of a processor
                now[0] += 50
                partner.used += 5
                watch.look()
            now[0] += 50
            partner.used += 0.5  # 1 %: it only waits
            watch.look()
            now[0] += 11
            with self.assertRaisesRegex(ServerFailed, "nothing moved for 60 s"):
                watch.look()

    def test_processor_time_is_read(self) -> None:
        code = "import time\nend = time.process_time() + 0.6\nwhile time.process_time() < end: pass\nprint(1, flush=True)\ninput()"
        more = {} if os.name == "nt" else {"start_new_session": True}
        with subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, **more) as process:
            process.stdout.readline()
            self.assertGreaterEqual(cpu_seconds(process) or 0, 0.5)
            process.communicate(b"\n")
        self.assertAlmostEqual(_ps_seconds("  7 0:01.50\n 7 1-01:00:02\n 8 9:00.00\n", 7), 90003.5)
        self.assertIsNone(_ps_seconds("", 7))
        for pid, group in ((1, 7), (2, 7), (3, 8)):
            (self.folder / str(pid)).mkdir()
            (self.folder / str(pid) / "stat").write_text(f"{pid} (a) b) S 1 {group} " + "0 " * 8 + "150 50 0\n")
        self.assertEqual(_proc_seconds(self.folder, 7, 100), 4.0)

    def test_on_windows_the_work_of_the_whole_tree_counts(self) -> None:
        self.assertEqual(ctypes.sizeof(_Entry), 568 if ctypes.sizeof(ctypes.c_void_p) == 8 else 556)
        big = 0x7FF0_0000_0000  # handles that do not fit into 32 bits
        # id -> (parent, created, seconds): a launcher, its worker, the worker's helper, one older
        # process whose parent's id was given to the launcher, one that may not be asked, a stranger
        table = {10: (1, 100, 0.0), 11: (10, 101, 2.0), 12: (11, 102, 0.5), 13: (10, 50, 40.0), 14: (13, 60, 80.0),
                 15: (10, 103, None), 1: (0, 1, 160.0), 0: (0, 0, None)}
        opened: list[int] = []

        class Kernel:
            def CreateToolhelp32Snapshot(self, what: int, pid: int) -> int:
                self.left = list(table)
                opened.append(big)
                return big

            def Process32NextW(self, handle: int, entry: Any) -> int:
                if not self.left:
                    return 0
                entry._obj.pid = self.left.pop(0)
                entry._obj.parent = table[entry._obj.pid][0]
                return 1

            Process32FirstW = Process32NextW

            def OpenProcess(self, right: int, inherit: int, pid: int) -> int | None:
                if table[pid][2] is None:
                    return None
                opened.append(big + pid)
                return big + pid

            def GetProcessTimes(self, handle: int, *times: Any) -> int:
                _, created, seconds = table[handle - big]
                times[0]._obj.value = created
                times[2]._obj.value = times[3]._obj.value = int(seconds * 5_000_000)
                return 1

            def CloseHandle(self, handle: int) -> int:
                opened.remove(handle)
                return 1

        self.assertEqual(_windows_seconds(Kernel(), 10), 2.5)
        self.assertEqual(opened, [])
        self.assertIsNone(_windows_seconds(Kernel(), 15))
        with mock.patch.object(Kernel, "CreateToolhelp32Snapshot", return_value=ctypes.c_void_p(-1).value):
            self.assertIsNone(_windows_seconds(Kernel(), 10))

    def test_the_work_of_a_started_process_counts(self) -> None:
        work = "import time\nend = time.process_time() + 0.6\nwhile time.process_time() < end: pass\nprint(1, flush=True)\ninput()"
        code = f"import subprocess, sys\nsubprocess.run([sys.executable, '-c', {work!r}])"
        more = {} if os.name == "nt" else {"start_new_session": True}
        with subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, **more) as process:
            process.stdout.readline()
            # Less than the 0.6 s of work: Linux counts user and system time apart, each cut off to whole
            # ticks of 1/100 s. The launcher with an idle worker used 0.06 s.
            self.assertGreaterEqual(cpu_seconds(process) or 0, 0.5)
            process.communicate(b"\n")


class TestWorkspace(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "copy"

    def test_columns_are_bytes_here_and_utf16_there(self) -> None:
        space = Workspace(self.root, "typescript", {"a.ts": "const 이름 = '😀'; go();\n"})
        column = len("const 이름 = '😀'; ".encode())
        there = space.to_server("a.ts", 0, column)
        self.assertEqual(there, {"line": 0, "character": 17})
        self.assertEqual(space.from_server("a.ts", there), (0, column))
        self.assertEqual(space.name_of(space.uri("a b/x.ts")), "a b/x.ts")
        as_servers_write_it = re.sub(r"(?<=///)([A-Za-z]):", lambda drive: f"{drive[1].lower()}%3A", space.uri("a b/x.ts"))
        self.assertEqual(space.name_of(as_servers_write_it), "a b/x.ts")
        self.assertIsNone(space.name_of((self.root.parent / "elsewhere" / "a.ts").as_uri()))
        self.assertIsNone(space.name_of("jdt://contents/x"))

    def test_config_keeps_only_aliases(self) -> None:
        Workspace(self.root, "typescript", {
            "web/src/a.ts": "",
            "web/tsconfig.json": '{ // a comment\n "extends": "./base.json", "compilerOptions": '
                                 '{"plugins": [{"name": "evil"}], "paths": {"~/*": ["src/*"], "o/*": ["../../out/*"]},},}',
            "web/base.json": '{"compilerOptions": {"baseUrl": "."}}',
        })
        written = json.loads((self.root / "web" / "tsconfig.json").read_text(encoding="utf-8"))
        self.assertNotIn("plugins", written["compilerOptions"])
        self.assertEqual(written["compilerOptions"]["paths"], {"~/*": ["./src/*"], "o/*": []})
        self.assertFalse((self.root / "web" / "base.json").exists())
        self.assertEqual(read_jsonc('{"u": "http://x//y", /* c */ "l": [1, 2,],}'), {"u": "http://x//y", "l": [1, 2]})

    def test_java_source_folders_come_from_the_packages(self) -> None:
        Workspace(self.root, "java", {
            "core/src/main/java/p/q/A.java": "package p.q;\nclass A {}\n", "B.java": "class B {}\n",
            "../out/C.java": "class C {}\n"})
        written = (self.root / ".classpath").read_text(encoding="utf-8")
        self.assertIn('path="core/src/main/java"', written)
        self.assertIn('path="" excluding="anchorwiki-stubs/|core/src/main/java/|', written)
        self.assertFalse((self.root.parent / "out").exists())


def pinned(**more) -> Pinned:
    values = {
        "name": "toy", "title": "Toy", "languages": ("x",), "version": "1.0", "license": "MIT",
        "source": "https://example.invalid/toy.zip", "kind": "zip", "sha256": "0" * 64, "size": 1,
        "command": (sys.executable, "{home}/run.py"), **more}
    return Pinned(**values)


def zipped(members: dict[str, str]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return data.getvalue()


class TestInstaller(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.share = Path(folder.name).resolve()

    def installer(self, content: bytes) -> tuple[Installer, Pinned]:
        def download(url, out) -> None:
            out.write(content)

        return Installer(self.share, download), pinned(sha256=hashlib.sha256(content).hexdigest())

    def test_install_and_uninstall_touch_only_what_was_installed(self) -> None:
        installer, toy = self.installer(zipped({"run.py": "1", "lib/x.txt": "22"}))
        done = installer.install(toy)
        self.assertEqual((installer.home(toy), done.size), (done.path, 3))
        self.assertEqual([i.name for i in installer.installed()], ["toy"])
        with self.assertRaisesRegex(ServerFailed, "already there"):
            installer.install(toy)
        (done.path / "lib" / "mine.txt").write_text("keep")
        gone, kept = installer.uninstall("toy")
        self.assertEqual([i.version for i in gone], ["1.0"])
        self.assertEqual([p.name for p in kept], ["mine.txt"])
        self.assertFalse((done.path / "run.py").exists())
        self.assertEqual(installer.uninstall("toy"), ([], []))

    def test_wrong_checksum_and_unsafe_archives_leave_nothing(self) -> None:
        installer, toy = self.installer(zipped({"run.py": "1"}))
        bad, evil = self.installer(zipped({"../../out.txt": "x"}))
        for case, server, expected in (
            (installer, pinned(), "checksum mismatch"),
            (bad, evil, "unsafe path"),
            (installer, pinned(sha256=toy.sha256, needs=("no-such-program-anywhere",)), "needs no-such-program"),
        ):
            with self.subTest(expected), self.assertRaisesRegex(ServerFailed, expected):
                case.install(server)
        self.assertEqual([p for p in self.share.rglob("*") if p.is_file()], [])

    def test_a_folder_without_our_receipt_is_never_removed(self) -> None:
        installer, _ = self.installer(b"")
        other = self.share / "servers" / "toy" / "1.0"
        other.mkdir(parents=True)
        (other / RECEIPT).write_text('{"name": "someone", "version": "1.0"}')
        self.assertEqual(installer.uninstall("toy"), ([], []))
        self.assertTrue((other / RECEIPT).exists())

    def test_a_receipt_cannot_point_outside(self) -> None:
        installer, toy = self.installer(zipped({"run.py": "1"}))
        path = installer.install(toy).path / RECEIPT
        data = json.loads(path.read_text(encoding="utf-8"))
        victim = self.share / "victim.txt"
        victim.write_text("keep")
        path.write_text(json.dumps({**data, "files": ["../../../victim.txt"]}))
        with self.assertRaises(ServerFailed):
            installer.uninstall("toy")
        self.assertTrue(victim.exists())


class TestCatalog(unittest.TestCase):
    def test_every_server_is_pinned_with_checksums(self) -> None:
        for name, server in load_catalog().items():
            with self.subTest(name):
                self.assertTrue(server.command)
                if server.kind != "npm":
                    continue
                raw = server.lock_file.read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), server.sha256)
                packages = json.loads(raw)["packages"]
                for package, version in (p.rsplit("@", 1) for p in server.packages):
                    self.assertEqual(packages[f"node_modules/{package}"]["version"], version)
                    self.assertEqual(packages[""]["dependencies"][package], version)
                for path, entry in packages.items():
                    if path:
                        self.assertTrue(entry["integrity"].startswith("sha512-"), path)
                        self.assertTrue(entry["resolved"].startswith("https://registry.npmjs.org/"), path)

    def test_loose_versions_and_plain_http_are_refused(self) -> None:
        good = (ROOT / "lsp-servers.toml").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "servers.toml"
            for old, new in (('"1.61.0"', '"^1.61.0"'), ("https://open-vsx", "http://open-vsx"), ("size =", "sizes =")):
                self.assertIn(old, good)
                path.write_text(good.replace(old, new), encoding="utf-8")
                with self.subTest(new), self.assertRaises((ValueError, TypeError)):
                    load_catalog(path)


class TestCommands(unittest.TestCase):
    def run_main(self, main, *args: str, home: str) -> tuple[int, str]:
        out = io.StringIO()
        env = {"ANCHORWIKI_HOME": home, "HOME": home, "USERPROFILE": home}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = main(list(args))
            except SystemExit as error:
                code = int(error.code or 0)
        return code, out.getvalue()

    def test_install_needs_yes_and_list_shows_what_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as home, mock.patch.object(catalog_module, "on_path", return_value=None):
            code, shown = self.run_main(anc.main, "install", "phpactor", home=home)
            self.assertEqual(code, 3)
            for part in ("4.8 MB", "MIT", "https://github.com/phpactor", "sha256 1ae84e18", "--yes"):
                self.assertIn(part, shown)
            self.assertEqual(list(Path(home).iterdir()), [])
            code, shown = self.run_main(anc.main, "list", home=home)
            self.assertEqual(code, 0)
            self.assertIn("run `anc install java --yes`", shown)
            self.assertIn("tree-sitter-java", shown)
            code, shown = self.run_main(anc.main, "doctor", "java", home=home)
            self.assertEqual((code, "FAIL java" in shown), (1, True))
            self.assertEqual(self.run_main(lsp.main, "install", "nothing", home=home)[0], 2)

    def test_setup_writes_removes_and_never_overwrites_a_strangers_file(self) -> None:
        with tempfile.TemporaryDirectory() as home, mock.patch.object(anc, "on_path", return_value=None):
            shim = Path(home) / ".local" / "bin" / ("anc.cmd" if os.name == "nt" else "anc")
            self.assertEqual(self.run_main(anc.main, "setup", home=home)[0], 0)
            self.assertIn("anc.py", shim.read_text(encoding="utf-8"))
            self.assertEqual(self.run_main(anc.main, "setup", home=home)[0], 0)
            self.assertEqual(self.run_main(anc.main, "setup", "--remove", home=home)[0], 0)
            self.assertFalse(shim.exists())
            shim.write_text("someone else's")
            for extra in ((), ("--remove",)):
                self.assertEqual(self.run_main(anc.main, "setup", *extra, home=home)[0], 1)
            self.assertEqual(shim.read_text(), "someone else's")

    def test_other_words_run_the_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(self.run_main(anc.main, "no-such-script", home=home)[0], 2)
        done = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "anc.py"), "pack", "lint", str(ROOT / "packs" / "code-repo")],
            capture_output=True, check=False)
        self.assertEqual(done.returncode, 0)


@unittest.skipUnless(HAS_PARSERS, "parsers missing")
class TestMissingServerIsShown(unittest.TestCase):
    def test_parsing_answers_and_the_use_says_so(self) -> None:
        with tempfile.TemporaryDirectory() as home, mock.patch.object(catalog_module, "on_path", return_value=None):
            servers = LocalServers(installer=Installer(Path(home)))
            read = TsCallReader(servers).read("web", {"a.ts": "fetch('/api/x');\n"}, MapConfig())
            servers.close()
        self.assertEqual([show_path(c.path) for c in read.calls], ["/api/x"])
        (use,) = servers.uses()
        self.assertEqual((use.source, use.language, use.state), ("web", "typescript", "missing"))
        self.assertIn("anc install typescript", use.reason)

    def test_a_server_that_did_not_start_is_not_started_again(self) -> None:
        with tempfile.TemporaryDirectory() as home, mock.patch.object(
                catalog_module, "on_path", return_value=None) as looked:
            servers = LocalServers(installer=Installer(Path(home)))
            TsCallReader(servers).read("web", {"a.ts": "f();\n"}, MapConfig())
            before = looked.call_count
            TsCallReader(servers).read("web", {"a.ts": "f();\n", "b.ts": "g();\n"}, MapConfig())
            self.assertEqual((len(servers.uses()), looked.call_count), (1, before))
            TsCallReader(servers).read("another", {"a.ts": "f();\n"}, MapConfig())
            servers.close()
        self.assertEqual([u.source for u in servers.uses()], ["web", "another"])


class RealServerCase(unittest.TestCase):
    def read(self, reader, files: dict[str, str]) -> tuple[set[str], list[str], ServerUse]:
        servers = LocalServers()
        servers._framework = lambda source, files: None  # Spring's own server has its test below
        self.addCleanup(servers.close)
        read = reader(servers).read("src", files, MapConfig())
        (use,) = servers.uses()
        self.assertEqual(use.state, "used")
        self.assertIn(use.reason, ("", servers._vue_plugin()[1]))  # without the Vue plugin templates are read by the parser, and said so
        self.assertGreater(use.answered, 0)
        found = {f"{r.verb} {show_path(r.path)} {r.handler}" for r in read.routes}
        found |= {f"{c.verb} {c.base} {show_path(c.path)}" for c in read.calls}
        return found, sorted(g.reason for g in read.gaps), use


@NEEDS_TS
class TestTypeScriptServer(RealServerCase):
    def test_aliases_inheritance_and_look_alikes(self) -> None:
        files = {
            "tsconfig.json": '{"compilerOptions": {"baseUrl": "source", "paths": {"#net/*": ["net/*"]}}}',
            "source/net/base.ts": "import { HttpClient as Net } from '@angular/common/http';\n"
                                  "export abstract class Base {\n  root = '/api/things';\n"
                                  "  constructor(protected net: Net) {}\n}\n",
            "source/net/index.ts": "export * from './base';\nexport * from './paths';\n",
            "source/net/paths.ts": "export const Paths = { one: '/api/one' };\n",
            "source/net/cache.ts": "export class Cache { get(key: string) { return key; } }\n",
            "source/app.ts": "import { Base, Paths } from '#net/index';\nimport { Cache } from 'net/cache';\n"
                             "class App extends Base {\n  load() { return this.net.get(this.root); }\n"
                             "  one() { return this.net.post(Paths.one, {}); }\n"
                             "  not(http: Cache) { return http.get('/not/a/request'); }\n}\n",
        }
        found, gaps, _ = self.read(TsCallReader, files)
        self.assertEqual(found, {"GET / /api/things", "POST / /api/one"})
        self.assertEqual(gaps, [])
        without = TsCallReader().read("src", files, MapConfig())
        self.assertEqual(without.calls, [])  # what only the server can follow

    def test_vue_components_and_a_broken_import(self) -> None:
        found, gaps, _ = self.read(TsCallReader, {
            "src/api.js": "import axios from 'axios';\nexport const api = axios.create({ baseURL: '/api' });\n",
            "src/A.vue": "<template><p/></template>\n<script>\nimport { api } from './api';\nimport './gone';\n"
                         "export default { methods: { go() { return api.get('/items'); } } };\n</script>\n"})
        self.assertEqual(found, {"GET /api /items"})
        self.assertEqual(gaps, ["unresolved_import"])


@NEEDS_JAVA
class TestJavaServer(RealServerCase):
    def test_constants_composed_annotations_and_interfaces(self) -> None:
        web = "import org.springframework.web.bind.annotation.*;\n"
        found, gaps, _ = self.read(SpringRouteReader, {
            "src/main/java/p/Paths.java":
                "package p;\npublic final class Paths {\n  public static final String ROOT = \"/root\";\n"
                "  public static final String ONE = ROOT + \"/one\";\n}\n",
            "src/main/java/p/Api.java":
                "package p;\n" + web + "import org.springframework.stereotype.Controller;\n"
                "import org.springframework.core.annotation.AliasFor;\n@Controller\n@RequestMapping\n"
                "public @interface Api {\n  @AliasFor(annotation = RequestMapping.class, attribute = \"path\")\n"
                "  String[] at() default {};\n}\n",
            "src/main/java/p/Contract.java":
                "package p;\n" + web + "public interface Contract {\n  @GetMapping(\"/list\") String list();\n"
                "  @GetMapping(\"/own\") String own();\n}\n",
            "src/main/java/p/A.java":
                "package p;\n" + web + "@RestController\npublic class A {\n"
                "  @GetMapping(Paths.ONE) String one() { return null; }\n"
                "  @GetMapping(ext.Gone.X) String gone() { return null; }\n}\n",
            "src/main/java/p/B.java":
                "package p;\n" + web + "@Api(at = \"/b\")\npublic class B implements Contract {\n"
                "  public String list() { return null; }\n"
                "  @PostMapping(\"/mine\") public String own() { return null; }\n}\n",
            "src/main/java/q/GetMapping.java": "package q;\npublic @interface GetMapping { String value(); }\n",
            "src/main/java/q/C.java":
                "package q;\nimport org.springframework.web.bind.annotation.RestController;\n"
                "@RestController\npublic class C { @GetMapping(\"/not-spring\") String no() { return null; } }\n",
        })
        self.assertEqual(found, {"GET /root/one A.one", "GET /b/list B.list", "POST /b/mine B.own"})
        self.assertEqual(gaps, ["constant_reference"])


@NEEDS_SPRING
class TestSpringServer(unittest.TestCase):
    def test_it_finds_what_was_missed_but_its_paths_are_not_taken(self) -> None:
        web = "import org.springframework.web.bind.annotation.*;\n"
        servers = LocalServers()
        self.addCleanup(servers.close)
        read = SpringRouteReader(servers).read("src", {
            "src/main/java/p/A.java":
                "package p;\n" + web + "@RestController\npublic class A {\n"
                "  @GetMapping(\"/here\") String here() { return null; }\n"
                "  @GetMapping(ext.Gone.X) String gone() { return null; }\n"
                "  class Inner {\n    @GetMapping(\"/inner\") String inner() { return null; }\n  }\n}\n",
            }, MapConfig())
        states = {u.language: (u.state, u.reason) for u in servers.uses()}
        self.assertEqual(states, {"java": ("used", ""), "spring": ("used", "")})
        self.assertEqual([show_path(r.path) for r in read.routes], ["/here"])  # not "/X", its guess
        self.assertIn("constant_reference", [g.reason for g in read.gaps])


class TestSpringComparison(unittest.TestCase):
    @unittest.skipUnless(HAS_PARSERS, "parsers missing")
    def test_a_route_only_the_framework_lists_is_a_gap_without_a_path(self) -> None:
        class Server:
            def definition(self, file, row, column):
                return []

            implementations = definition

            def framework_routes(self):
                return [FrameworkRoute("GET", "/here", "A.java", 3, 3), FrameworkRoute("PUT", "/x", "A.java", 4, 4)]

        read = SpringRouteReader()._read("src", {
            "A.java": "@RestController\nclass A {\n\n  @GetMapping(\"/here\") String here() { return null; }\n"
                      "  @Custom String other() { return null; }\n}\n"}, MapConfig(), Server())
        self.assertEqual([show_path(r.path) for r in read.routes], ["/here"])
        self.assertEqual([(g.reason, g.line, g.verb, g.path, g.detail) for g in read.gaps],
                         [("framework_route_not_read", 5, "PUT", "", "other")])


@NEEDS_JAVA
class TestJavaServerNeverGuesses(unittest.TestCase):
    def test_an_unknown_type_has_no_definition(self) -> None:
        use = ("package p;\nclass Use {\n  ext.Repo repo;\n  void a() { repo.find(\"x\"); }\n"
               "  void b(Mine m) { m.find(\"x\"); }\n}\n")
        servers = LocalServers()
        self.addCleanup(servers.close)
        server = servers.open("src", "java", {
            "src/p/Mine.java": "package p;\nclass Mine { Mine find(String id) { return this; } }\n",
            "src/p/Use.java": use})
        self.assertIsNotNone(server, servers.uses())
        rows = use.splitlines()
        self.assertEqual(server.definition("src/p/Use.java", 3, rows[3].index("find")), [])
        (place,) = server.definition("src/p/Use.java", 4, rows[4].index("find"))
        self.assertEqual((place.file, place.row), ("src/p/Mine.java", 1))


class TestProbe(FakeServerCase):
    def test_a_server_without_the_known_answer_has_failed(self) -> None:
        for mode, expected in (("empty", "no answer"), ("silent", "no answer"), ("die", "stopped")):
            ready = Ready(pinned(name="php"), self.command(mode), "1.0", "")
            with self.subTest(mode), self.assertRaisesRegex(ServerFailed, expected):
                check(ready, self.folder / mode, Patience(1.0, 20))


if __name__ == "__main__":
    unittest.main()
