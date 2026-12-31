"""Jev TLS certificate diagnostics, user ca_file loading, and non-zero exits."""

import io
import os
import ssl
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import URLError

import tests  # noqa: F401
from gungye_wiki.adapters.chooser import jev
from scripts import doctor, words


class JevTLS(unittest.TestCase):
    def test_certificate_hint_direct_and_wrapped(self) -> None:
        failure = ssl.SSLCertVerificationError()
        for exc in (failure, URLError(failure)):
            self.assertIn("ca_file in keyword-chooser.toml or SSL_CERT_FILE", jev._kind(exc))

    def test_only_user_settings_supply_ca(self) -> None:
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        kb = home / "kb"
        kb.mkdir()
        (kb / jev.SETTING).write_text('use = "jev"\nca_file = "other.crt"', encoding="utf-8")
        self.enterContext(patch.object(jev, "settings_dir", return_value=home))
        self.enterContext(patch.object(jev, "only_mine", return_value=True))
        self.enterContext(patch.dict(os.environ, {jev.KEY_NAME: "test"}))
        self.assertIsNone(jev.jev_tls_settings())
        ca = home / "company.crt"
        ca.touch()
        settings = home / jev.SETTING
        settings.write_text('use = "jev"\nca_file = "company.crt"', encoding="utf-8")
        chooser, why = jev.jev_of_this_user(lambda: "public", places=[str(kb)])
        assert chooser is not None, why
        self.assertEqual(chooser._ca_file, str(ca))
        for value in ("false", '"missing.crt"'):
            settings.write_text(f'use = "jev"\nca_file = {value}', encoding="utf-8")
            self.assertIsNone(jev.jev_of_this_user(lambda: "public")[0])

    def test_handshake_never_sends_http(self) -> None:
        with patch.object(jev.ssl, "create_default_context") as create, patch.object(jev.socket, "create_connection") as connect:
            self.assertEqual(jev.check_jev_tls("ca.crt"), "")
            connect.assert_called_once_with(("api.typesafe.ai", 443), timeout=5)
            create.assert_called_once_with(cafile="ca.crt")
            wrap = create.return_value.wrap_socket
            wrap.assert_called_once_with(connect.return_value.__enter__.return_value, server_hostname="api.typesafe.ai")
            self.assertFalse(wrap.return_value.__enter__.return_value.method_calls)
            wrap.side_effect = ssl.SSLCertVerificationError()
            self.assertIn("TLS inspection", jev.check_jev_tls())

    def test_doctor_checks_enabled_jev(self) -> None:
        with patch.object(doctor, "jev_tls_settings", return_value=("company.crt", "")), \
                patch.object(doctor, "check_jev_tls", return_value="use SSL_CERT_FILE") as check:
            self.assertIn("SSL_CERT_FILE", str(list(doctor._jev())))
            check.assert_called_once_with("company.crt")

    def test_failed_choice_exits_one_and_prints_problem(self) -> None:
        chooser = MagicMock(problem="certificate verify failed")
        self.enterContext(patch.object(words, "load_kb_context", return_value=MagicMock(named=".")))
        self.enterContext(patch.object(words, "join_sure", return_value=MagicMock(error="", joined=0)))
        self.enterContext(patch.object(words, "jev_enabled", return_value=True))
        self.enterContext(patch.object(words, "_jev_scope", return_value=((), (), "")))
        self.enterContext(patch.object(words, "jev_of_this_user", return_value=(chooser, "")))
        self.enterContext(patch.object(words, "ask_outside", return_value=MagicMock(error=chooser.problem, joined=0, asked=1)))
        self.enterContext(patch.object(words, "_state", return_value=({}, [], ["coupon"], "")))
        err = self.enterContext(patch("sys.stderr", new=io.StringIO()))
        with patch("sys.stdout", new=io.StringIO()):
            self.assertEqual(words.main(["--jev", "--kb", "."]), 1)
        self.assertIn(chooser.problem, err.getvalue())
