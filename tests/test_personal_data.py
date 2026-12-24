"""A document with personal data is told of before it is stored, and no value is ever said again."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.domain.personal_data import find_personal, values_of  # noqa: E402

# Invented values. No top-level domain `zz` exists, and no number with 0000 in its middle is given out.
MAIL = "reader@site.zz"
MOBILE = "010-0000-1234"
OTHER_MOBILE = "010-0000-5678"
RESIDENT = "990101-1000000"
MEMBER = "M-00001234"
def kinds(text: str, own: tuple[tuple[str, str], ...] = ()) -> list[str]:
    return [found.kind for found in find_personal(text, own)]


class FindPersonalTest(unittest.TestCase):
    def test_an_email_address_is_found(self) -> None:
        for text in (MAIL, f"write to {MAIL}.", f"<{MAIL}>", "first.last+tag@mail.site.zz", f"{MAIL}으로 보내 주세요",
                     "git@site.zz", "git@site.zz: the address of a person"):
            self.assertEqual(kinds(text), ["email"], text)

    def test_addresses_for_examples_of_repositories_and_of_pictures_are_not_personal(self) -> None:
        for text in ("a@example.com", "a@example.org", "a@example.net", "a@mail.example.com", "a@host.test", "a@host.invalid",
                     "a@host.example", "a@host.localhost", "git@github.zz:team/repo.git", "ssh://git@host.zz/team/repo",
                     "![logo](logo@2x.png)", "ui-src/screen@v2-0123456789ab.webp", "react@18.2.0", "name@localhost", "@decorator.setter"):
            self.assertEqual(kinds(text), [], text)

    def test_a_mobile_number_is_found(self) -> None:
        for text in (MOBILE, "010.0000.1234", "010 0000 1234", "01000001234", "+82 10-0000-1234", "+82-10-0000-1234",
                     "+821000001234", "011-000-1234", "0160001234", "019-0000-1234", f"번호는 {MOBILE}입니다", f"Tel:{MOBILE}.",
                     f"({MOBILE})"):
            self.assertEqual(kinds(text), ["kr_mobile"], text)

    def test_a_number_that_is_part_of_something_longer_is_not_a_mobile_number(self) -> None:
        for text in ("0100001234", "010000012345", "a01000001234", "01000001234b", f"1-{MOBILE}", f"1.{MOBILE}", f"{MOBILE}-9",
                     f"{MOBILE}.9", "012-0000-1234", "02-0000-1234"):
            self.assertEqual(kinds(text), [], text)

    def test_a_resident_number_is_found(self) -> None:
        for text in (RESIDENT, "9901011000000", "000229-3000000", "050505-8000000", f"{RESIDENT}이다"):
            self.assertEqual(kinds(text), ["kr_resident_number"], text)

    def test_a_number_without_a_real_date_is_not_a_resident_number(self) -> None:
        for text in ("991332-1000000", "990230-1000000", "010229-3000000", "990101-9000000", "990101-0000000",
                     "1990101-1000000", "990101-10000001", "990101-1000000-1"):
            self.assertEqual(kinds(text), [], text)

    def test_versions_orders_times_and_long_numbers_are_not_found(self) -> None:
        for text in ("version 1.10.1234.5678", "order 2024-0101-12345678", "2024-12-24 10:18:22.101234567",
                     "20241224101822", "id 123456789012345678901234", "2024-01-01 01:00:00 +0900"):
            self.assertEqual(kinds(text), [], text)

    def test_a_find_says_its_kind_and_line_and_holds_no_value(self) -> None:
        found = find_personal(f"# Contacts\r\n\r\n{MOBILE}\r\nand {MAIL}\r\n")
        self.assertEqual([(f.kind, f.line) for f in found], [("kr_mobile", 3), ("email", 4)])
        for value in (MOBILE, MAIL):
            self.assertNotIn(value, repr(found))

    def test_own_patterns(self) -> None:
        own = (("member_no", "M-[0-9]{8}"),)
        self.assertEqual(kinds(f"member {MEMBER}", own), ["member_no"])
        self.assertEqual(kinds(f"member {MEMBER}"), [])

    def test_one_value_has_one_hash_however_it_is_written(self) -> None:
        self.assertEqual(values_of(MOBILE), values_of("010.0000.1234"))
        self.assertEqual(values_of(MOBILE), values_of("+82 10 0000 1234"))
        self.assertEqual(values_of(MAIL), values_of("Reader@Site.ZZ"))
        self.assertEqual(values_of(RESIDENT), values_of("9901011000000"))
        self.assertNotEqual(values_of(MOBILE), values_of(OTHER_MOBILE))
        self.assertRegex(next(iter(values_of(MOBILE))), "^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
