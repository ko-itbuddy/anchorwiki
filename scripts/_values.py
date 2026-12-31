"""What answer.py and query.py hand on for a question about an empty value: the followed columns, the reader of definitions, the commands to print."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from gungye_wiki.adapters.ddl.check_query import check_query
from gungye_wiki.adapters.vcs.trust import quoted
from scripts._wiring import KBContext, make_vcs_by_kind

if TYPE_CHECKING:
    from gungye_wiki.application.ask_value_uc import AskedValues
    from gungye_wiki.domain.table_named import CodeText
    from gungye_wiki.ports.ddl import DdlReader


def _definition_reader() -> DdlReader:
    """Imported only when a verdict is asked for: it needs the extra `ddl`."""
    from gungye_wiki.adapters.ddl.by_file import DefinitionReader

    return DefinitionReader()


def _texts_in(path: str, content: str) -> Sequence[CodeText] | None:
    from gungye_wiki.adapters.table_access.texts_in_code import texts_in

    return texts_in(path, content)


def asked_values(ctx: KBContext) -> AskedValues:
    """Called only for a question about an empty value: it brings the readers of definitions with it."""
    from gungye_wiki.adapters.route_map.commit_tree import CommitSourceTree
    from gungye_wiki.application.ask_value_uc import AskedValues
    from gungye_wiki.application.can_it_be_uc import SqlReading

    kb, code = str(ctx.kb_dir), make_vcs_by_kind()["code"]
    return AskedValues(
        follow=ctx.cfg.follow,
        sql=SqlReading(lambda pinned: CommitSourceTree(code, pinned), _definition_reader, _texts_in),
        to_follow=lambda column: f"uv run --extra map --extra ddl scripts/map.py --kb {quoted(kb)} --follow {quoted(column)}",
        to_read=f"uv run --extra map --extra ddl scripts/map.py --kb {quoted(kb)}",
        to_close=f"uv run scripts/map.py --kb {quoted(kb)} --gaps --fillable",
        to_judge=lambda question: f"uv run --extra map --extra ddl scripts/answer.py --kb {quoted(kb)} {quoted(question)}",
        to_check=check_query,
    )
