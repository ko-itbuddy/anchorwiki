"""YAML read with `PyYAML`, which is loaded only where YAML is read: the hooks and `anc --version` do without it."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from kagkit.adapters.program import starter


class YamlReaderMissing(SystemExit):
    """Ends the command: a file whose settings nobody could read must not be taken for an empty one."""


def yaml_library() -> Any:
    try:
        import yaml
    except ImportError:
        raise YamlReaderMissing(
            "FAIL YAML is read with the package PyYAML, which this Python does not have "
            f"({sys.executable}). Run: {starter(Path(__file__).resolve().parents[2])} install parsers --yes"
        ) from None
    return yaml


def read_head(header: str) -> dict[str, str]:
    """The head of a Markdown file as text for every name; a list or a table stays as it is written."""
    yaml = yaml_library()
    lines = header.split("\n")
    try:
        node = yaml.compose(header, Loader=yaml.BaseLoader)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        at = min(mark.line, len(lines) - 1) if mark else 0
        why = getattr(error, "problem", None) or str(error)
        raise ValueError(f"the head of a Markdown file is no YAML at its line {at + 2}, `{lines[at]}` ({why}); put the value in quotes") from None
    if node is None:
        return {}
    if not isinstance(node, yaml.MappingNode):
        raise ValueError(f"the head of a Markdown file is no list of `name: value` lines: `{lines[0]}`")
    found: dict[str, str] = {}
    for name, value in node.value:
        written = header[value.start_mark.index : value.end_mark.index]
        if not isinstance(value, yaml.ScalarNode):
            found[str(name.value)] = written.strip()
            continue
        if value.style is None and value.value and header[value.end_mark.index :].split("\n", 1)[0].lstrip().startswith("#"):
            line = lines[value.end_mark.line]
            raise ValueError(f"the head of a Markdown file would lose what follows `#` in `{line}`; put the value in quotes")
        text = value.value.strip()
        found[str(name.value)] = " ".join(text.split()) if "\n" in text else text
    return found
