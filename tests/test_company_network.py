"""Behind a security program that reads HTTPS, uv cannot fetch the packages: the first command says what helps."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters import parser_packages
from gungye_wiki.adapters.program import kind_of
from scripts import gye

ROOT = Path(__file__).resolve().parents[1]
ADVICE = "install parsers --yes --system-certificates"


@unittest.skipUnless(shutil.which("uv") and shutil.which("openssl"), "uv or openssl is not here")
class CompanyNetworkTest(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        subprocess.run([
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "own.txt", "-out", "shown.txt", "-days", "1",
            "-subj", "/CN=pypi.org", "-addext", "subjectAltName=DNS:pypi.org,DNS:files.pythonhosted.org",
        ], cwd=self.folder, check=True, capture_output=True, env={**os.environ, "MSYS_NO_PATHCONV": "1"})
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(self.folder / "shown.txt", self.folder / "own.txt")
        self.server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.server.close)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        while True:
            try:
                threading.Thread(target=self.answer, args=(self.server.accept()[0],), daemon=True).start()
            except OSError:  # closed
                return

    def answer(self, asked: socket.socket) -> None:
        with asked:
            try:
                while b"\r\n\r\n" not in (said := asked.recv(4096)) and said:
                    pass
                asked.sendall(b"HTTP/1.1 200 ok\r\n\r\n")
                self.tls.wrap_socket(asked, server_side=True).recv(100)
            except OSError:  # uv hangs up, as it does not know this certificate
                pass

    def gye(self, *args: str) -> subprocess.CompletedProcess[str]:
        """By a Python without packages, on a computer that never fetched any."""
        network = f"http://127.0.0.1:{self.server.getsockname()[1]}"
        clean = {name: value for name, value in os.environ.items() if not name.upper().endswith("_PROXY") and not name.startswith("UV_")}
        return subprocess.run(
            [sys.executable, "-I", "-S", str(ROOT / "scripts" / "gye.py"), *args], cwd=self.folder, capture_output=True, encoding="utf-8",
            env={**clean, "HTTPS_PROXY": network, "ALL_PROXY": network, "UV_CACHE_DIR": str(self.folder / "uv"), "GUNGYE_WIKI_CACHE_DIR": str(self.folder / "cache"),
                 "UV_PROJECT_ENVIRONMENT": str(self.folder / "packages")})

    def test_the_first_command_says_what_helps(self) -> None:
        if parser_packages.environment(ROOT) is not None:
            self.skipTest(f"no clone but a {kind_of(ROOT)}: it asks for the packages before anything is fetched")
        for command in (("check", "--kb", str(ROOT / "examples" / "shop" / "kb")), ("doctor",)):
            with self.subTest(command=command[0]):
                done = self.gye(*command)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(ADVICE, done.stderr)

    def test_fetching_them_says_what_helps(self) -> None:
        done = self.gye("install", "parsers", "--yes")
        self.assertEqual(done.returncode, 1)
        self.assertIn(ADVICE, done.stderr)


class TrustTest(unittest.TestCase):
    def test_failed_install_mentions_system_certificates_without_another_probe(self) -> None:
        for system in (False, True):
            with (
                self.subTest(system=system),
                mock.patch.object(gye, "on_path", return_value="uv"),
                mock.patch.object(parser_packages, "fetch", return_value=(["uv"], {})),
                mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=2)) as ran,
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()) as error,
            ):
                self.assertEqual(gye._install_parsers(True, system), 1)
                self.assertIn("uv ended with 2", error.getvalue())
                self.assertEqual(ADVICE in error.getvalue(), not system)
                ran.assert_called_once()

    def test_uv_is_asked_what_it_calls_the_certificates_of_the_system(self) -> None:
        for known, words in (("--native-tls and --system-certs", ["--system-certs"]), ("--native-tls", ["--native-tls"]),
                             ("--tls-ca-store <STORES> --system-certs", ["--tls-ca-store", "system"])):
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(stdout=known)):
                command, _ = parser_packages.fetch(ROOT, "uv", system_certificates=True)
            self.assertEqual(command[-len(words):], words)
        self.assertNotIn("--system-certs", parser_packages.fetch(ROOT, "uv")[0])

    def test_what_is_fetched_is_what_the_lock_names(self) -> None:
        for system in (False, True):
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(stdout="--native-tls")):
                self.assertEqual(parser_packages.fetch(ROOT, "uv", system)[0].count("--frozen"), 1)

    def test_a_network_that_does_not_answer_is_not_waited_for(self) -> None:
        with mock.patch.object(parser_packages, "_are_there", return_value=False), \
                mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("uv", 10)) as asked:
            self.assertEqual(parser_packages.certificate_advice(ROOT, "uv"), "")
        self.assertIsNotNone(asked.call_args.kwargs["timeout"])

    def test_nothing_is_asked_when_the_packages_are_there(self) -> None:
        with mock.patch.object(parser_packages, "_are_there", return_value=True), mock.patch.object(subprocess, "run") as asked:
            self.assertEqual(parser_packages.certificate_advice(ROOT, "uv"), "")
        asked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
