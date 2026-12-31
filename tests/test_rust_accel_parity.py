"""Parity between the optional Rust accelerators and their Python fallbacks."""

from __future__ import annotations

import random
import re
import unittest
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.codec import sqldump6_accel as codec_accel
from gungye_wiki.adapters.codec.sqldump6 import parse_values
from gungye_wiki.domain import _rust_accel as accel
from gungye_wiki.domain.derived import split_identifier, tokenize_text
from gungye_wiki.domain.personal_data import (
    EMAIL, KR_MOBILE, KR_RESIDENT, MAX_PATTERNS, Found, find_personal, mask_personal, read_settings, values_by_kind,
)
from gungye_wiki.domain.redaction import find_values, mask_values
from gungye_wiki.domain.text_hash import sha256_text


def _outcome(sql: str) -> tuple[object, ...]:
    try:
        return tuple(parse_values(sql))
    except ValueError as exc:
        return (type(exc), str(exc))


def _snapshot(text: str, sql: str) -> tuple[object, ...]:
    return (
        find_values(text, code=True), mask_values(text, words=True),
        find_personal(text), mask_personal(text), values_by_kind(text),
        split_identifier(text), tokenize_text(text), accel.normalize_nfc(text),
        codec_accel.dump_lines(text), sha256_text(text), _outcome(sql),
    )


class RustParityTest(unittest.TestCase):
    def test_personal_data_settings_limit_custom_patterns(self) -> None:
        self.assertEqual(MAX_PATTERNS, 32)
        patterns = {f"ref_{i}": f"REF-{i}" for i in range(MAX_PATTERNS)}
        self.assertEqual(read_settings({"patterns": patterns}).patterns, tuple(patterns.items()))
        patterns["extra"] = "EXTRA"
        with self.assertRaises(ValueError) as caught:
            read_settings({"patterns": patterns})
        self.assertEqual(str(caught.exception), f"[personal_data] patterns has more than {MAX_PATTERNS} entries")

    def test_personal_matches_keep_line_numbers_across_thousands_of_lines(self) -> None:
        row = "REF-42 ABC fake.account@alpha.edu 010-2345-6789 830105-2345678"
        text = f"\n{row}\r\n" * 2_000
        patterns = (("z_ref", r"REF-[0-9]+"), ("short_ref", r"REF"), ("a_ref", r"REF-[0-9]+"), ("abc", r"ABC"))
        expected = [
            Found(kind, line)
            for line in range(2, 4_001, 2)
            for kind in ("short_ref", "a_ref", "z_ref", "abc", EMAIL, KR_MOBILE, KR_RESIDENT)
        ]
        self.assertEqual(find_personal(text, patterns), expected)

    def test_attached_token_boundaries_keep_the_original_rules(self) -> None:
        prefix = "s" + "k-"
        plain = prefix + "a" * 200
        mixed = prefix + "a1B2" * 6
        self.assertFalse(find_values("caller_" + plain))
        self.assertTrue(find_values("caller_" + plain + "a"))
        self.assertTrue(find_values("caller_" + plain + "\u0667"))
        self.assertTrue(find_values(r"\n" + mixed))
        self.assertFalse(find_values("x" + mixed))

    def test_generated_corpus(self) -> None:
        rng = random.Random(143)
        identifiers = ("HTTPClient", "docs/example.py", "snake_case", "load2File", "가나다", "A\u030a", "한글", "a\vB", "Z\x1fQ")
        candidates = (
            "# password: value" + "736AZ", "https://user:" + "qz5pm8" + "@host.test/",
            "user@illustration.invalid", "fake.account@alpha.edu", "010-2345-6789",
            "not-a-date 901332-1234567", "830105-2345678",
            "gh" + "p_" + "rT47x9" * 5, "prefix_sk-" + "A2bV_" * 5,
            "-----BEGIN " + "PRIVATE KEY-----\n" + "aB49" * 20 + "\n-----END " + "PRIVATE KEY-----",
        )
        atoms = ("''", "'a''b'", "'a\\b'", "TRUE", "FALSE", "NULL", "-12", "123", "00",
                 "12.4", "4e-7", "'한글'", "char(10)", "'a'||char(13)||'b'", "123oops", "12\r", "1 2", "1,")
        for case in range(600):
            text = rng.choice(("\n", "\r\n", " ", "\t", "·")).join(
                [rng.choice(identifiers) for _ in range(case % 5)] + rng.sample(candidates, case % 4)
            )
            sql = rng.choice((",", ", ", ",\t")).join(rng.choices(atoms, k=case % 6))
            if case == 0:
                sql = "0" * 5_000
            observed = _snapshot(text, sql)
            with (
                self.subTest(case=case),
                mock.patch.object(accel, "gungye_wiki_rs", None),
                mock.patch.object(codec_accel, "gungye_wiki_rs", None),
            ):
                self.assertEqual(observed, _snapshot(text, sql))

    def test_runtime_unicode_normalization(self) -> None:
        import unicodedata

        text = "A\u030a\u0897\u0300\u0327"
        expected = unicodedata.normalize("NFC", text)
        self.assertEqual(accel.normalize_nfc(text), expected)
        with mock.patch.object(accel, "gungye_wiki_rs", None), mock.patch.object(codec_accel, "gungye_wiki_rs", None):
            self.assertEqual(accel.normalize_nfc(text), expected)

    def test_lone_surrogates_preserve_values_and_encoding_errors(self) -> None:
        text = "first\n\ud800\n"

        def snapshot() -> tuple[object, ...]:
            with self.assertRaises(UnicodeEncodeError) as caught:
                sha256_text(text)
            return (caught.exception.args, codec_accel.dump_lines(text), accel.normalize_nfc(text),
                    tokenize_text(text), split_identifier(text), codec_accel.plain_values(text),
                    accel.bash_commands(text), list(accel.Scanner(re.compile("\ud800")).spans(text)))

        observed = snapshot()
        self.assertEqual(observed[:3], (("utf-8", text, 6, 7, "surrogates not allowed"), ["first", "\ud800"], text))
        with mock.patch.object(accel, "gungye_wiki_rs", None), mock.patch.object(codec_accel, "gungye_wiki_rs", None):
            self.assertEqual(snapshot(), observed)

    @unittest.skipIf(accel.gungye_wiki_rs is None or codec_accel.gungye_wiki_rs is None, "native extension is optional")
    def test_extension_entry_points(self) -> None:
        self.assertEqual(codec_accel.plain_values("1, 'a''b', FALSE"), [1, "a'b", False])
        self.assertEqual(accel.identifier_parts("HTTPClient"), ["HTTP", "Client"])
        self.assertEqual(accel.bash_commands("printf '%s' 'echo x > y' > out"),
                         (["printf '%s' 'echo x > y'"], ["> out"]))
        with self.assertRaisesRegex(ValueError, "invalid shell syntax"):
            accel.bash_commands("echo '")
