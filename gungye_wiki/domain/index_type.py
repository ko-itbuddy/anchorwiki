"""The type of the row that says what was read of a code source. The program alone writes it, so it brings the type itself."""

from __future__ import annotations

from dataclasses import replace

from gungye_wiki.domain.pack_schema import FieldSpec, NodeTypeSpec, Pack

INDEX = "source_index"
_FIELDS = {
    name: FieldSpec(name, "text", required) for required, names in (
        (True, ("source", "commit", "tree", "analyzers", "coverage")), (False, ("methods", "inputs", "unaccounted"))) for name in names
}


def with_index(pack: Pack) -> Pack:
    """A pack that knows code and does not have the type gets it; one that has it keeps what it says."""
    knows_code = any(kind.adapter == "code" for kind in pack.evidence_kinds.values())
    if INDEX in pack.node_types or not pack.node_types or not knows_code:
        return pack
    return replace(pack, node_types={**pack.node_types, INDEX: NodeTypeSpec(INDEX, "소스 색인", dict(_FIELDS), writer="tool-only", category="code")})
