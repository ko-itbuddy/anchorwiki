"""A function that is put between another one and its decorator takes the decorator over, and the types say nothing.

What belongs to the `main` of a command is judged by that. The other functions stand here by name: who adds one on purpose adds its line.
Where mypy refuses the wrong neighbour (`tests/test_mypy_errors.py`), it is left to that."""

from __future__ import annotations

import ast
import unittest
from collections.abc import Iterator
from pathlib import Path

import tests  # noqa: E402, F401 - settings of its own

ROOT = Path(__file__).resolve().parents[1]
SEEN_BY_MYPY = {"cached_property", "classmethod", "contextmanager", "dataclass", "property", "runtime_checkable", "staticmethod"}
ON_MAIN = {"closes_snapshots", "plain_output", "telling_slow_files"}
UNDER = {
    "_reads_in_one_go": """
        gungye_wiki/application/query_uc.py:execute_query
    """,
    "cache": """
        gungye_wiki/adapters/cache/_paths.py:_say_unused
        gungye_wiki/adapters/program.py:_hash_of
        gungye_wiki/adapters/libraries/registry.py:declared
        gungye_wiki/adapters/libraries/registry.py:known
        gungye_wiki/adapters/markdown_outline.py:_inline_parser
        gungye_wiki/adapters/markdown_outline.py:_parser
        gungye_wiki/adapters/peer_folder.py:_moved_ids.ids
        gungye_wiki/adapters/route_map/syntax.py:_parser
        gungye_wiki/adapters/store/living.py:_program
        gungye_wiki/adapters/store/subtypes.py:_cached_detail_models
        gungye_wiki/adapters/system/on_path.py:_darwin_libc
        gungye_wiki/adapters/table_access/sql.py:_cutter
        gungye_wiki/adapters/vcs/git_env.py:_pattern_harmless
        gungye_wiki/adapters/vcs/git_env.py:_selected_developer_tool
        gungye_wiki/application/check_uc.py:copied_originals.exempt
        gungye_wiki/application/open_ends_uc.py:left_open.asked_for
        gungye_wiki/application/unstored_docs_uc.py:unstored_docs.stored
        gungye_wiki/domain/alignment.py:_pattern_carrying
        gungye_wiki/domain/model.py:_values_in
        gungye_wiki/domain/path_pattern.py:_tokens
        gungye_wiki/domain/told.py:_pattern_grade
        scripts/_log_lessons.py:_read_file.deleted
    """,
    "in_step": """
        gungye_wiki/adapters/vcs/git_env.py:_ask
        gungye_wiki/adapters/vcs/server_turns.py:_wait_for
        gungye_wiki/application/answer_uc.py:produce_answer
        scripts/_wiring.py:close_snapshots
        scripts/_wiring.py:load_kb_context
        scripts/_wiring.py:resolve_kb
    """,
    "locks_dumps": """
        gungye_wiki/application/build_uc.py:build_kb
        gungye_wiki/application/db_write_uc.py:write_db
        gungye_wiki/application/documents_uc.py:_follow
        gungye_wiki/application/draws_uc.py:draw_screens
        gungye_wiki/application/extract_uc.py:extract_sources
        gungye_wiki/application/fields_uc.py:draw_fields
        gungye_wiki/application/keywords_uc.py:_keep_jev
        gungye_wiki/application/keywords_uc.py:take_in
        gungye_wiki/application/lesson_index_uc.py:index_lessons
        gungye_wiki/application/lesson_write_uc.py:learned_again
        gungye_wiki/application/lesson_write_uc.py:write_lessons
        gungye_wiki/application/link_scan_uc.py:answer_none
        gungye_wiki/application/links_uc.py:remove_link
        gungye_wiki/application/log_add_uc.py:add_lines
        gungye_wiki/application/log_index_uc.py:index_log
        gungye_wiki/application/log_take_out_uc.py:take_lines_out
        gungye_wiki/application/map_write_uc.py:write_map
        gungye_wiki/application/migrate_uc.py:apply_pending_migrations
        gungye_wiki/application/read_from_uc.py:fill_read_from
        gungye_wiki/application/words_uc.py:judge_words
    """,
    "lru_cache": """
        gungye_wiki/adapters/codec/sqldump.py:_parsed_line
        gungye_wiki/adapters/codec/sqldump6.py:_parse_insert_header
        gungye_wiki/adapters/store/opened.py:_compiled_select_in
        gungye_wiki/adapters/store/rows.py:_insert_sql
        gungye_wiki/adapters/store/rows.py:_upsert_sql
        gungye_wiki/adapters/store/stored.py:_passages_beside_sql
        gungye_wiki/adapters/store/subtypes.py:_cached_edge_models
        gungye_wiki/adapters/store/subtypes.py:_cached_node_models
        gungye_wiki/adapters/store/subtypes.py:_compiled_select_in_sql
        gungye_wiki/adapters/table_access/sql.py:tokens
        gungye_wiki/domain/layer_rules.py:_check_module_cached
        gungye_wiki/domain/names.py:_address
        gungye_wiki/domain/row_time.py:_is_time
    """,
    "wraps": """
        gungye_wiki/application/locking.py:locks_dumps.run
        gungye_wiki/application/query_uc.py:_reads_in_one_go.run
        gungye_wiki/domain/steps.py:in_step.decorate.run
        scripts/_wiring.py:closes_snapshots.decorate.run
        scripts/_wiring.py:closes_snapshots.decorate.start
    """,
}


def _name(mark: str) -> str:
    """`@functools.cache  # why` and `@lru_cache(maxsize=8)`: the last word before the arguments."""
    return mark.partition("#")[0].partition("(")[0].strip().rpartition(".")[2]


def _decorated(text: str) -> Iterator[tuple[str, str]]:
    """(decorator, function that has it), without those that mypy looks at."""
    lines = (line.lstrip() for line in text.splitlines())
    if {_name(line[1:]) for line in lines if line.startswith("@")} <= SEEN_BY_MYPY:  # most files: they need not be parsed
        return
    waiting: list[tuple[str, ast.AST]] = [("", ast.parse(text))]
    while waiting:
        above, node = waiting.pop()
        for one in ast.iter_child_nodes(node):
            here = above
            if isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                here = f"{above}{one.name}."
                yield from ((name, here[:-1]) for mark in one.decorator_list if (name := _name(ast.unparse(mark))) not in SEEN_BY_MYPY)
            waiting.append((here, one))


class TestDecoratorsStay(unittest.TestCase):
    maxDiff = None  # every function that is meant

    def test_each_one_is_on_the_function_that_it_was_written_for(self) -> None:
        found = {(name, f"{path.relative_to(ROOT).as_posix()}:{function}")
                 for folder in ("gungye_wiki", "scripts", "agent-src") for path in (ROOT / folder).rglob("*.py")
                 for name, function in _decorated(path.read_text(encoding="utf-8"))}
        self.assertGreater(sum(name in ON_MAIN for name, _ in found), 40)
        written = {(name, place) for name, places in UNDER.items() for place in places.split()}
        wrong = sorted((name, place) for name, place in found - written if name not in ON_MAIN or not place.endswith(":main"))
        self.assertEqual(
            (wrong, sorted(written - found)), ([], []),
            "the first list has a decorator that is not written down for it, the second has lost its own. Where both name one file, the first function was put "
            "between the second and its decorator: move it above the decorator. The decorators in ON_MAIN belong to the `main` of a command. If a change is "
            "meant, change the line in UNDER")

    def test_a_function_put_in_between_is_seen(self) -> None:
        for mark in ("in_step('load')", "functools.cache  # once", "functools.lru_cache(\n    maxsize=8,\n)", "closes_snapshots('query')"):
            for inside in ("", "class A:\n    ", "def outer():\n    "):
                with self.subTest(mark=mark, inside=inside):
                    text = f"{inside}@{mark}\n{' ' * 4 * bool(inside)}def old(): ...\n"
                    name, above = _name(mark), {"c": "A.", "d": "outer."}.get(inside[:1], "")
                    self.assertEqual(list(_decorated(text)), [(name, f"{above}old")])
                    put = text.replace("def old", f"def new(): ...\n{' ' * 4 * bool(inside)}def old")
                    self.assertEqual(list(_decorated(put)), [(name, f"{above}new")])
        self.assertEqual(list(_decorated("class A:\n    @property\n    def old(self): ...\n")), [])


if __name__ == "__main__":
    unittest.main()
