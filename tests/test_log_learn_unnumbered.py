"""Automatic log indexing leaves external unnumbered lines untouched."""

import tests  # noqa: F401
from tests.test_log_write import LogThere


class UnnumberedLog(LogThere):
    def test_external_line_survives_automatic_indexing(self) -> None:
        external = "\ufeff## 한 일\r\n- [shop] 외부에서 쓴 줄  \r\n".encode()
        day = self.day.parent / "2020-01-02.md"
        day.write_bytes(external)
        for args in (("learn", "기한이 짧았다", "휴일을 포함한다", "--project", "shop", "--when", "계산할 때"),
                     ("add", "done", "[shop] 환불 완료 ^a1", "--day", "2020-01-03")):
            out = self.run_as(0, *args)
            self.assertIn("1 unnumbered line(s) left untouched", out)
            self.assertIn("--write-ids", out)
            self.assertEqual(day.read_bytes(), external)
        self.assertEqual(len(self.grades()), 2)
        self.assertIn("--write-ids", self.run_as(4, "index"))
        self.assertEqual(day.read_bytes(), external)
        self.run_as(0, "index", "--write-ids")
        self.assertIn(b"^", day.read_bytes())
