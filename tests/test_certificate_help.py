"""Behind a security device of a company a language server cannot be fetched until the company's certificate is named; the message says how."""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.lsp import installer as installer_module
from gungye_wiki.adapters.lsp.catalog import Pinned, load_catalog
from gungye_wiki.adapters.lsp.installer import Installer
from gungye_wiki.ports.lsp import ServerFailed

VARIABLES = ("SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(mock.patch.dict(os.environ))
        for name in VARIABLES:
            os.environ.pop(name, None)

    def why(self, server: Pinned) -> str:
        with self.assertRaises(ServerFailed) as failed:
            Installer(self.top / "share").install(server)
        said = str(failed.exception)
        self.assertNotIn("\n", said)
        self.assertEqual([p for p in (self.top / "share").rglob("*") if p.is_file()], [])
        return said


@unittest.skipUnless(shutil.which("openssl"), "needs openssl to make a certificate")
class DownloadTest(Case):
    def serve(self, *made: str) -> tuple[Pinned, Path]:
        """A server on this computer whose certificate nobody has signed but itself."""
        own, key = self.top / "own.crt", self.top / "own-private"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost", *made,
                        "-keyout", str(key), "-out", str(own)], check=True, capture_output=True)
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("run.py", "1")
        content = data.getvalue()

        class Answer(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *_: object) -> None:
                pass

        class Quiet(HTTPServer):
            def handle_error(self, *_: object) -> None:
                pass  # the other side breaks off, as it should

        server = Quiet(("127.0.0.1", 0), Answer)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(own, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return Pinned(name="toy", title="Toy", languages=("x",), version="1.0", license="MIT", source=f"https://localhost:{server.server_port}/toy.zip",
                      kind="zip", sha256=hashlib.sha256(content).hexdigest(), size=1, command=("python", "{home}/run.py")), own

    def test_the_certificate_of_the_company_is_asked_for_and_then_works(self) -> None:
        server, own = self.serve("-addext", "subjectAltName=DNS:localhost")
        self.assertIn("set SSL_CERT_FILE to the path", self.why(server))
        os.environ["SSL_CERT_FILE"] = str(self.top / "not-there.crt")
        self.assertIn("although SSL_CERT_FILE is set: check that its path", self.why(server))
        os.environ["SSL_CERT_FILE"] = str(own)
        self.assertEqual(Installer(self.top / "share").install(server).name, "toy")

    def test_a_certificate_for_another_name_is_no_matter_of_a_file(self) -> None:
        server, own = self.serve("-addext", "subjectAltName=DNS:example.org")
        os.environ["SSL_CERT_FILE"] = str(own)
        said = self.why(server)
        self.assertIn("install failed: URLError", said)
        self.assertNotIn("SSL_CERT_FILE", said)


class OtherWaysTest(Case):
    def test_a_server_that_does_not_answer_is_no_matter_of_certificates(self) -> None:
        said = self.why(Pinned(name="toy", title="Toy", languages=("x",), version="1.0", license="MIT", source="https://localhost:1/toy.zip",
                               kind="zip", sha256="0" * 64, size=1, command=("python", "{home}/run.py")))
        self.assertIn("install failed: URLError", said)
        self.assertNotIn("certificate", said)

    def test_npm(self) -> None:
        server = next(one for one in load_catalog().values() if one.kind == "npm")

        def ended(text: str) -> str:
            done = subprocess.CompletedProcess([], 1, stdout="", stderr=text)
            with (mock.patch.object(installer_module, "on_path", return_value="npm"), mock.patch.object(installer_module, "unmet", return_value=""),
                  mock.patch.object(installer_module.subprocess, "run", return_value=done)):
                return self.why(server)

        for code in ("SELF_SIGNED_CERT_IN_CHAIN", "UNABLE_TO_GET_ISSUER_CERT_LOCALLY"):
            with self.subTest(code):
                os.environ.pop("NODE_EXTRA_CA_CERTS", None)
                said = ended(f"npm error a\nnpm error b\nnpm error c\nnpm error code {code}\n")
                self.assertIn("set NODE_EXTRA_CA_CERTS to the path", said)
                self.assertNotIn("SSL_CERT_FILE", said)
                os.environ["NODE_EXTRA_CA_CERTS"] = str(self.top / "company.crt")
                self.assertIn("although NODE_EXTRA_CA_CERTS is set", ended(f"npm error code {code}\n"))
        said = ended("npm error code ENOTFOUND\nnpm error network\n")
        self.assertIn("npm ci ended with 1: npm error code ENOTFOUND | npm error network", said)
        self.assertNotIn("certificate", said)


if __name__ == "__main__":
    unittest.main()
