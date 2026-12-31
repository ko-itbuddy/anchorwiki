"""The relations of a thing that the question calls by its exact name are a set: all of them are listed, however many."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401

from tests.living_codec import WikiCodec
from gungye_wiki.application import answer_uc
from gungye_wiki.domain.relation_catalogue import read_catalogue
from gungye_wiki.domain.table_access import MARKS, RESTORES, UNKNOWN_VALUE
from gungye_wiki.domain.answer_schema import grade_badge
from gungye_wiki.domain.relations import RESTORE_WORDS, asked_for, beside_its_type, grouped, lines_of_relations, without_the_wider
from scripts import add_source, answer, build, delete, extract, fetch, ingest, init, query, review
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
WRITERS = {"order_daily_info": 30, "month_total_sum": 300, "tax_rate_day": 6}
LATE = "late/late.py::late_"


def commit(folder: Path, *start: tuple[str, ...]) -> None:
    for step in (*start, ("add", "-A"), ("commit", "-qm", "x")):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *step], cwd=folder, check=True)


def functions(names: list[str]) -> str:
    return "\n".join(f"def {name}(rows):\n    return rows\n" for name in names)


def words(known: tuple[str, ...]) -> dict:
    meant = read_catalogue(tomllib.loads((Path(__file__).resolve().parents[1] / "packs" / "relations.toml").read_text(encoding="utf-8"))).relations
    return {rel: RESTORE_WORDS if rel == RESTORES else meant[rel].asked for rel in known}


class AskedForTest(unittest.TestCase):
    KNOWN = ("writes", "reads", "calls", "contains")

    def test_the_kind_and_the_direction_come_from_the_question(self) -> None:
        for question, right in (
            ("a_b 에 누가 써?", {"writes": "in"}), ("a_b 를 읽는 함수", {"reads": "in"}), ("a_b 는 어디서 불려?", {"calls": "in"}), ("a_b 가 부르는 함수", {"calls": "out"}),
            ("a_b 는 뭘 불러?", {"calls": "out"}), ("a_b 함수를 부르는 곳", {"calls": "in"}), ("뭐가 a_b 를 호출해?", {"calls": "in"}), ("a_b 에서 쓰는 것", {"writes": ""}),
            ("what calls a_b?", {"calls": "in"}), ("what does a_b call?", {"calls": "out"}), ("is a_b called anywhere?", {"calls": "in"}), ("functions a_b calls", {"calls": "out"}),
            ("a_b 를 누가 읽고 써?", {"reads": "in", "writes": "in"}), ("a_b", {}), ("a_b 는 어디에 쓰여?", {}), ("a_b 를 불러오는 화면", {}), ("a_b 스레드", {}), ("a_b 쓰레드", {}),
        ):
            with self.subTest(question):
                self.assertEqual(asked_for(question, "a_b", ["a_b"], words(self.KNOWN), ["function", "함수"]), right)

    @staticmethod
    def entry(rel: str, name: str, under: str = "", grade: str = "tool-checked", **more: str) -> dict:
        return {"rel": rel, "direction": "in", "under": under, "why": "",
                "item": {"id": name, "type": "function", "label": name, "place": "", "confidence": grade, **more}}

    def test_who_writes_asks_for_every_kind_of_change(self) -> None:
        names = {"creates": "", "deletes": "", "reads": "", "writes": ""}
        close = [self.entry("creates", "f.a", "writes"), self.entry("deletes", "f.b", "writes"), self.entry("reads", "f.c")]
        groups = grouped(close, {"writes": "in"}, names)
        self.assertEqual([(g["rel"], g["asked"], g["total"]) for g in groups], [("creates", True, 1), ("deletes", True, 1), ("reads", False, 1)])
        self.assertEqual([(g["rel"], g["asked"]) for g in grouped(close, {"writes": "out"}, names)][0], ("writes", True))  # none: said with 0
        only_read = grouped(close[2:], {"writes": "in"}, names)
        self.assertEqual([(g["rel"], g["asked"], g["total"]) for g in only_read], [("writes", True, 0), ("reads", False, 1)])
        self.assertEqual([g["rel"] for g in grouped(close, {"deletes": "in"}, names) if g["asked"]], ["deletes"])

    def test_what_is_done_to_a_table_is_a_kind_of_its_own(self) -> None:
        known = (*self.KNOWN, "creates", "updates", "deletes", "restores")
        for question, right in (
            ("a_b 테이블을 누가 지워?", {"deletes": "in"}), ("a_b 에서 행을 삭제하는 곳", {"deletes": ""}), ("a_b 는 어디서 삭제돼?", {"deletes": "in"}),
            ("who deletes from a_b?", {"deletes": "in"}), ("where is a_b deleted?", {"deletes": "in"}), ("what removes a_b?", {"deletes": "in"}),
            ("a_b 에 누가 넣어?", {"creates": "in"}), ("a_b 에 행을 추가하는 함수", {"creates": "in"}), ("who creates a_b?", {"creates": "in"}), ("who inserts into a_b?", {"creates": "in"}),
            ("a_b 를 누가 고쳐?", {"updates": "in"}), ("a_b 를 바꾸는 곳", {"updates": "in"}), ("who changes a_b?", {"updates": "in"}), ("who updates a_b?", {"updates": "in"}),
            ("a_b 를 누가 되살려?", {"restores": "in"}), ("who restores a_b?", {"restores": "in"}),
            ("a_b 가 뭘 지워?", {"deletes": "out"}), ("a_b 가 고치는 테이블", {"updates": "out"}), ("what does a_b delete?", {"deletes": "out"}), ("what does a_b insert?", {"creates": "out"}),
            ("a_b 를 누가 넣고 지워?", {"creates": "in", "deletes": "in"}),
            ("삭제된 a_b 를 누가 읽어?", {"reads": "in"}), ("who reads deleted a_b?", {"reads": "in"}), ("who calls the changed a_b?", {"calls": "in"}),
        ):
            with self.subTest(question):
                self.assertEqual(asked_for(question, "a_b", ["a_b"], words(known), ["table", "테이블"]), right)

    def test_who_deletes_keeps_marks_and_unknown_kinds_in_lists_of_their_own(self) -> None:
        close = [self.entry("deletes", "f.a", "writes"), self.entry("updates", "f.b", "writes"), {**self.entry("updates", "f.c", "writes"), "apart": MARKS},
                 {**self.entry("updates", "f.b", "writes"), "apart": MARKS}, {**self.entry("updates", "f.d", "writes"), "apart": RESTORES},
                 {**self.entry("updates", "f.e", "writes"), "apart": UNKNOWN_VALUE}, self.entry("writes", "f.g"), self.entry("creates", "f.h", "writes")]
        names = dict.fromkeys(("creates", "reads", "updates", "deletes", "writes"), "")

        def lists(asked: str) -> list[tuple[str, str, list[str]]]:
            return [(g["rel"], g.get("apart", ""), [i["id"] for i in g["items"]]) for g in grouped(close, {asked: "in"}, names) if g["asked"]]

        marks, back, value, unknown = ("updates", MARKS, ["f.c", "f.b"]), ("updates", RESTORES, ["f.d"]), ("updates", UNKNOWN_VALUE, ["f.e"]), ("writes", "", ["f.g"])
        self.assertEqual(lists("deletes"), [("deletes", "", ["f.a"]), marks, unknown, value])
        self.assertEqual(lists("creates"), [("creates", "", ["f.h"]), unknown])
        self.assertEqual(lists("updates"), [("updates", "", ["f.b"]), marks, back, unknown, value])
        self.assertEqual(lists("restores"), [back, unknown, value])
        self.assertCountEqual(lists("writes"), [("creates", "", ["f.h"]), ("updates", "", ["f.b"]), marks, back, value, ("deletes", "", ["f.a"]), unknown])
        close = close[1:2]
        self.assertEqual(lists("deletes"), [("deletes", "", [])])  # none, said with 0; that something changes rows is no answer

    def test_one_place_is_listed_once_and_keeps_what_a_person_confirmed(self) -> None:
        entries = [self.entry("writes", "f.a", grade="confirmed", confirmed_by="person"), self.entry("deletes", "f.a", "writes"),
                   self.entry("writes", "f.b")]
        left = without_the_wider(entries)
        self.assertEqual([(e["rel"], e["item"]["id"]) for e in left], [("deletes", "f.a"), ("writes", "f.b")])
        one = {"id": "t", "type": "table", "label": "t", "place": "", "confidence": "heuristic", "groups": grouped(left, {"writes": "in"}, {})}
        for korean, said in ((True, "관계로는 사람이 확인함"), (False, "by a person")):
            text = "\n".join(lines_of_relations([one], grade_badge, korean=korean))
            self.assertEqual((text.count("f.a"), text.count(said)), (1, 1), text)

    def test_the_date_of_recording_is_said_once_when_it_is_the_same_for_all(self) -> None:
        def lines(*days: str) -> list[str]:
            entries = [{"rel": "writes", "direction": "in", "why": "", "item": {"id": f"fn.{n}", "type": "function", "label": "f", "place": f"a.py:{n}", "confidence": "heuristic",
                        "recorded_at": f"{day}T12:00:00+00:00", "recorded_precision": "exact"}} for n, day in enumerate(days)]
            one = {"id": "t", "type": "table", "label": "t", "place": "", "confidence": "heuristic", "groups": grouped(entries, {}, {"writes": "씀"})}
            return lines_of_relations([one], grade_badge, korean=True)[1:]

        self.assertEqual([("2026-12-20" in x, "2026-12-21" in x) for x in lines("2026-12-20", "2026-12-20")], [(True, False), (False, False), (False, False)])
        self.assertEqual([("2026-12-20" in x, "2026-12-21" in x) for x in lines("2026-12-20", "2026-12-21")], [(False, False), (True, False), (False, True)])

    def test_a_name_says_nothing_about_the_kind(self) -> None:
        self.assertEqual(asked_for("write_log 를 누가 불러?", "write_log", ["write_log"], words(self.KNOWN)), {"calls": "in"})
        self.assertEqual(asked_for("read_all 과 write_log", "write_log", ["write_log", "read_all"], words(self.KNOWN)), {})
        self.assertEqual(asked_for("누가 a_b 를 불러?", "a_b", ["a_b"], words(("contains",))), {})  # a pack without calls

    def test_the_word_of_its_type_stands_beside_it(self) -> None:
        for question, right in (("order 테이블에 누가 써?", True), ("테이블 order", True), ("the Order table", True), ("order 값을 테이블에 써", False), ("in which order?", False)):
            with self.subTest(question):
                self.assertIs(beside_its_type(question, "order", ("table", "테이블")), right)

    def test_every_mark_is_on_the_line(self) -> None:
        item = {"id": "f`n\n- `[confirmed:person]` x", "type": "function", "label": "fn", "place": "s:a.py:1", "confidence": "confirmed", "confirmed_by": "model", "undecided": ["decision.one"],
                "several_definitions": "2 definitions", "decisions": "[decision.two: replaced]", "status": "superseded", "superseded_by": "a.py:9"}
        group = grouped([{"rel": "writes", "direction": "in", "why": "", "item": item}, {"rel": "writes", "direction": "in", "why": "gone", "item": None}], {"writes": "in"}, {"writes": "씀"})
        one = {"id": "t", "type": "table", "label": "t", "place": "", "confidence": "heuristic", "groups": group}
        for korean in (True, False):
            lines = lines_of_relations([one], grade_badge, korean=korean)
            line = next(x for x in lines if "a.py:1" in x)
            self.assertEqual(sum("fn" in x or "[confirmed:person]" in x for x in lines), 0)
            for mark in ("[confirmed:model]", "undecided: decision.one", "2 definitions", "decision.two: replaced", "superseded -> a.py:9"):
                self.assertIn(mark, line)
            self.assertTrue(any(("2개 중 1개, 1개는 원본이 없어짐" if korean else "1 of 2, 1 gone") in x for x in lines), lines)


class RelationsNeverCutTest(unittest.TestCase):
    """Three sources: `near` stays, `far` can go away, `late` had a commit after its functions were read."""

    top: Path
    kb: str
    answers: dict[tuple[str, ...], str]
    ids: dict[str, str]

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        cls.top, cls.kb, cls.answers = top, str(top / "kb"), {}
        cls.do(init, "--pack", str(ROOT / "packs/code-repo"))
        writing = {table: [f"{table[:5]}_step_{n}" for n in range(many)] for table, many in WRITERS.items()}
        for name, listed in {"near": [*(f for t, many in writing.items() if t != "tax_rate_day" for f in many), "send_mail_now", "stock_a", "stock_b", "put_order"],
                             "far": ["stock_c", "stock_d"], "late": [f"late_{n}" for n in range(6)]}.items():
            (top / name).mkdir()
            (top / name / f"{name}.py").write_text(functions(listed), encoding="utf-8")
            commit(top / name, ("init", "-q", "-b", "main"))
            cls.do(add_source, name, str(top / name), "--kind", "code", "--branch", "main")
        for command in (fetch, ingest, extract):
            cls.do(command)
        codec, dumps = WikiCodec(), str(top / "kb" / "dumps")
        rows = codec.read(dumps)
        cls.ids = {str(n["label"]): str(n["id"]) for n in rows.table("node") if n["type"] == "function"}
        proof = {str(e["row_key"]): e for e in rows.table("evidence")}

        def node(key: str, kind: str, label: str, summary: str = "", **attrs: str) -> str:
            rows.upsert("node", dict(id=key, type=kind, label=label, summary=summary, attrs_json=json.dumps(attrs), origin="extract", confidence="heuristic"))
            return key

        def table(name: str, writers: list[str], schema: str = "shop", summary: str = "") -> None:
            key = node(f"tbl.db/{schema}.{name}", "table", name, summary, database="db", schema=schema)
            for one in writers:
                relation(cls.ids[one], "writes", key)

        def relation(src: str, rel: str, dst: str, evidence: bool = True) -> None:
            rows.upsert("edge", dict(src=src, rel=rel, dst=dst, origin="extract", confidence="heuristic"))
            if evidence:
                rows.upsert("evidence", dict(proof[f"node:{src}"], row_key=f"edge:{src}|{rel}|{dst}"))

        for name in ("order_daily_info", "month_total_sum"):
            table(name, writing[name])
        relation(cls.ids["month_step_7"], "reads", "tbl.db/shop.order_daily_info")
        relation(cls.ids["month_step_8"], "writes", "tbl.db/shop.order_daily_info", evidence=False)
        relation(cls.ids["send_mail_now"], "calls", cls.ids["stock_a"])
        for one in writing["order_daily_info"]:
            relation(cls.ids[one], "calls", cls.ids["send_mail_now"])
        table("stock_level_now", ["stock_a", "stock_b", "stock_c", "stock_d"])
        table("tax_rate_day", [f"late_{n}" for n in range(6)])
        table("order", ["put_order"])
        for n in range(13):
            table("same_name_log", [f"month_step_{k}" for k in range(n + 1)], schema=f"s{n:02}")
        # Everyday words nearly everywhere, and short rows, which a search of words prefers.
        for n in range(201):  # more than one answer takes
            node(f"fn.x/{n}.py::order_save_{n}", "function", f"order_save_{n}",
                 ["테이블에 써 넣는 order 값", "누가 테이블에 쓰는지", "daily info 를 불러 쓰는 함수"][n % 3], path=f"{n}.py", symbol=f"order_save_{n}")
        codec.write(dumps, rows)
        cls.do(build)
        tax = "tbl.db/shop.tax_rate_day"
        cls.do(review, "add", "--row-key", f"edge:{cls.ids['late_4']}|writes|{tax}", "--verdict", "refuted", "--reason", "it only reads")
        cls.do(delete, f"edge:{cls.ids['late_5']}|writes|{tax}", "--reason", "entered twice", "--apply")
        changed = functions([f"late_{n}" for n in range(6)]).replace("def late_3(rows):\n    return rows", "def late_3(rows):\n    return rows[1:]")
        (top / "late" / "late.py").write_text(changed, encoding="utf-8")
        commit(top / "late")
        cls.do(fetch)

    @classmethod
    def do(cls, command, *args: str) -> str:
        code, out = run(command, *args, "--kb", cls.kb)[:2]
        if code:
            raise AssertionError((command.__name__, args, code, out))
        return out

    @classmethod
    def said(cls, command, *args: str) -> str:
        """The answer of the KB as it was built; the same question is asked once."""
        key = (command.__name__, *args)
        if key not in cls.answers:
            cls.answers[key] = cls.do(command, *args)
        return cls.answers[key]

    def packet(self, *args: str) -> dict:
        out = self.said(answer, *args, "--json")
        return json.loads(out[out.index("{"):])

    def listed(self, text: str) -> list[str]:
        """The names on the short lines of the relations, in the order of the text."""
        part = text.split("## 1a.")[1].split("\n## ")[0] if "## 1a." in text else text.split("\n[relations] ")[1].split("\n[s1]")[0]
        return re.findall(r"^ {4}(?:- `?\[[^\]]*\]`? |\| (?:`\[[^\]]*\]` )?)`?\S*?::(\w+)", part, re.M)

    def group(self, question: str, rel: str, direction: str, at: int = 0) -> dict:
        found = self.packet(question)["relations"][at]
        return next(g for g in found["groups"] if (g["rel"], g["direction"]) == (rel, direction))

    def test_every_writer_is_on_a_line_of_its_own_with_name_and_place(self) -> None:
        for name, extra in (("order_daily_info", 1), ("month_total_sum", 0)):
            many = WRITERS[name] + extra
            wanted = sorted([f"{name[:5]}_step_{n}" for n in range(WRITERS[name])] + ["month_step_8"] * extra)
            for question in (f"{name} 테이블에 누가 써?", *((f"누가 {name} 에 써?", f"who writes {name}?", f"{name}을 쓰는 함수") if extra else ())):
                with self.subTest(question):
                    said, asked = self.said(answer, question), self.said(query, question)
                    self.assertIn(f"이 테이블의 내용을 바꾸는 코드 (`writes`): {many}개 중 {many}개", said)
                    self.assertIn(f"written by (writes): {many} of {many}", asked)
                    self.assertEqual(sorted(self.listed(asked)), wanted)
                    self.assertEqual(sorted(self.listed(said)), sorted(wanted + (["month_step_7"] if extra else [])))
                    self.assertRegex(said, rf"\n *- `\[heuristic:미확인\]` `{re.escape(self.ids[wanted[0]])}` near:near\.py:\d")
                    group = self.group(question, "writes", "in")
                    self.assertEqual((group["total"], group["shown"], group["asked"], len(group["items"])), (many, many, True, many))

    def test_the_name_alone_has_all_its_relations_by_kind(self) -> None:
        said = self.said(answer, "order_daily_info")
        self.assertIn("`order_daily_info ← *` CRUD", said)
        self.assertIn("코드 32곳, 관계 32개 중 32개", said)
        self.assertEqual(len(self.listed(said)), 32)
        self.assertEqual(len(self.listed(self.said(query, "order_daily_info"))), 32)

    def test_the_kind_asked_for_is_first_and_other_direct_relations_are_listed(self) -> None:
        said = self.said(answer, "order_daily_info 를 누가 읽어?")
        self.assertEqual(self.listed(said)[0], "month_step_7")
        self.assertEqual(len(self.listed(said)), 32)
        self.assertIn("이 테이블의 내용을 바꾸는 코드 (`writes`): 31개 중 31개", said)

    def test_callers_and_what_it_calls_itself(self) -> None:
        self.assertEqual(len(self.listed(self.said(answer, "누가 send_mail_now 를 불러?"))), 31)
        self.assertEqual(len(self.listed(self.said(query, "who calls send_mail_now?"))), 30)
        for question in ("send_mail_now 는 뭘 불러?", "what does send_mail_now call?"):
            with self.subTest(question):
                self.assertEqual(self.listed(self.said(answer, question)), ["stock_a"])

    def test_a_kind_that_it_does_not_have_is_zero_and_the_others_are_shown(self) -> None:
        said = self.said(answer, "send_mail_now 는 누가 써?")
        self.assertIn("`send_mail_now ← *` 씀 (이 항목으로) (`writes`): 0개", said)
        self.assertIn("이것을 부르는 곳 (`calls`): 30개 중 30개", said)
        said = self.said(answer, "누가 order_daily_info 를 불러?")
        self.assertIn("`order_daily_info ← *` 호출 (이 항목으로) (`calls`): 0개", said)
        self.assertIn("이 테이블의 내용을 바꾸는 코드 (`writes`): 31개 중 31개", said)
        self.assertIn("order_daily_info ← * calls (calls): 0", self.said(query, "누가 order_daily_info 를 불러?"))

    def test_changed_refuted_and_removed_ones_are_in_no_list_and_the_number_says_so(self) -> None:
        question = "tax_rate_day 에 누가 써?"
        said, asked = self.said(answer, question), self.said(query, question)
        self.assertIn("5개 중 3개, 1개는 원본이 바뀜, 1개는 검토에서 틀렸다고 함", said)
        self.assertIn("3 of 5, 1 changed, 1 refuted", asked)
        for text in (said, asked):
            self.assertEqual(self.listed(text), ["late_0", "late_1", "late_2"])
        group = self.group(question, "writes", "in")
        self.assertEqual([group[k] for k in ("total", "shown", "changed", "refuted", "unchecked", "gone")], [5, 3, 1, 1, 0, 0])
        with_them = self.said(answer, question, "--include-stale")
        self.assertIn("5개 중 4개, 1개는 검토에서 틀렸다고 함", with_them)
        self.assertRegex(with_them, r"late_3` .*\[changed\]")

    def test_writers_in_two_sources_and_one_of_them_away(self) -> None:
        question = "stock_level_now 에 누가 써?"
        self.assertIn("4개 중 4개", self.said(answer, question))
        (self.top / "far").rename(self.top / "gone")
        self.addCleanup((self.top / "gone").rename, self.top / "far")
        said, asked = self.do(answer, question), self.do(query, question)
        self.assertIn("4개 중 4개, 2개는 원본을 확인하지 못함", said)
        self.assertIn("4 of 4, 2 could not be checked", asked)
        self.assertEqual((self.listed(said), self.listed(asked)), (["stock_c", "stock_d", "stock_a", "stock_b"], ["stock_c", "stock_d", "stock_a", "stock_b"]))
        for name in ("stock_c", "stock_d"):
            self.assertRegex(said, rf"{name}` .*\[원본 미확인\]")
            self.assertRegex(asked, rf"{name}\b.*\[unchecked\]")
        out = self.do(answer, question, "--json")
        packet = json.loads(out[out.index("{"):])
        group = next(group for group in packet["relations"][0]["groups"] if group["rel"] == "writes")
        self.assertEqual(group["unchecked"], 0)
        self.assertEqual([item.get("status") for item in group["items"]], ["unchecked", "unchecked", None, None])

    def test_two_names_in_one_question_have_a_list_each(self) -> None:
        packet = self.packet("order_daily_info 와 month_total_sum 에 누가 써?")
        self.assertEqual({one["label"]: [g["shown"] for g in one["groups"] if g["rel"] == "writes"] for one in packet["relations"]},
                         {"order_daily_info": [31], "month_total_sum": [300]})
        self.assertEqual(len(self.listed(self.said(answer, "order_daily_info 와 month_total_sum 에 누가 써?"))), 332)

    def test_a_relation_without_evidence_keeps_its_mark(self) -> None:
        lines = self.said(answer, "order_daily_info").splitlines()
        self.assertIn("관계의 근거 없음", next(line for line in lines if "month_step_8`" in line))
        self.assertNotIn("관계의 근거 없음", next(line for line in lines if "order_step_8`" in line))

    def test_an_everyday_word_starts_beside_the_word_of_its_type_only(self) -> None:
        for question in ("order 테이블에 누가 써?", "who writes the order table?", "order"):
            with self.subTest(question):
                self.assertEqual(self.listed(self.said(answer, question)), ["put_order"])
        for question in ("order 값을 누가 써?", "in which order are the rows written?"):
            with self.subTest(question):
                self.assertNotIn("## 1a.", self.said(answer, question))
                self.assertEqual(self.packet(question)["relations"], [])

    def test_all_things_of_one_name_are_named(self) -> None:
        said, packet = self.said(answer, "same_name_log 테이블에 누가 써?"), self.packet("same_name_log 테이블에 누가 써?")
        self.assertEqual(len(packet["relations"]), 13)
        for n in range(13):
            self.assertRegex(said, rf"`tbl\.db/s{n:02}\.same_name_log`\*\* .*관계 {n + 1}개")
        self.assertEqual(len(self.listed(said)), 91)
        self.assertEqual(packet["relation_layers"]["direct_by_kind"], {"writes": 91})
        first = said.split("## 1a.")[1].splitlines()[1]
        self.assertIn("13개", first)
        self.assertRegex(first, r"answer\.py --kb <dir> tbl\.db/s\d\d\.same_name_log")
        one = self.packet("tbl.db/s12.same_name_log")["relations"]
        self.assertEqual([(r["id"], r["groups"][0]["shown"]) for r in one], [("tbl.db/s12.same_name_log", 13)])

    def test_what_only_shares_words_stands_below_in_a_part_of_its_own(self) -> None:
        said, asked = self.said(answer, "order_daily_info 테이블에 누가 써?"), self.said(query, "order_daily_info 테이블에 누가 써?")
        above, below = said.split("## 2a.")
        self.assertNotIn("order_save_", above)
        self.assertIn("order_save_", below)
        self.assertLess(asked.index("[relations] "), asked.index("order_save_"))
        self.assertLess(len(said), 16_000)  # 31 short lines and ten rows; it was 80 kB

    def test_facts_and_edges_stay_as_they_were(self) -> None:
        packet = self.packet("month_total_sum 테이블에 누가 써?")
        self.assertEqual((len(packet["edges"]), len(packet["relations"][0]["groups"][0]["items"])), (200, 300))
        self.assertGreater(packet["edges_left_out"], 99)

    def test_what_the_text_does_not_name_counts_as_not_shown(self) -> None:
        without = []
        for question in ("누가 order_daily_info 테이블에 써", "send_mail_now", "same_name_log 테이블에 써"):
            counted = []

            def count(*args, really=answer_uc.waiting):
                counted.append((args[3], really(*args)))
                return counted[-1][1]
            with self.subTest(question=question), mock.patch.object(answer_uc, "waiting", count):
                text = self.do(answer, question)
                self.assertIn("## 1a.", text)
                shown = {key.removeprefix("node:") for key in counted[0][0] if key.startswith("node:")}
                rows = text[:text.index("## 3. ")] + (text[text.index("## 6. "):] if "## 6. " in text else "")  # 3 names the ends of other relations
                self.assertEqual(shown, {i for i in re.findall(r"`([^`\n]+)`", rows) if i.startswith(("fn.", "tbl.", "mod."))})
                if more := counted[0][1]:
                    self.assertIn(f"{more.cut}개는 여기 없습니다", text)
                else:
                    without.append(question)
                    self.assertNotIn("개는 여기 없습니다", text)
        self.assertIn("send_mail_now", without)  # two rows hold it: too few for the line

    def test_a_question_without_a_name_has_no_relations_part(self) -> None:
        for command in (answer, query):
            out = self.said(command, "누가 테이블에 써?")
            self.assertNotIn("1a.", out)
            self.assertNotIn("[relations]", out)


if __name__ == "__main__":
    unittest.main()
