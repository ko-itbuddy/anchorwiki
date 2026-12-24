"""YAML of OpenAPI and Spring settings as keys, values and line numbers. `PyYAML` parses (extra `map`).

Only the tree of the text is taken over; no object is made from it. A text that is no YAML, or that
unfolds to far more than it says, is refused as a whole: a caller never sees a part of it as if it were all.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from kagkit.adapters.route_map.syntax import MissingParsers

_SIZE = 4_000_000  # characters of one file
_DEPTH = 50
_UNFOLDED = 100_000  # entries that aliases may add to those the text itself has
_TAG = "tag:yaml.org,2002:"


class YamlUnread(ValueError):
    """Why a text was not read. It never repeats the text, which may hold private values."""


@dataclass
class Entry:
    value: str = ""  # of a scalar, as written
    line: int = 0
    children: dict[str, Entry] = field(default_factory=dict)
    members: list[Entry] = field(default_factory=list)
    plain: bool = True  # `value` is what a program gets that loads the file

    @property
    def items(self) -> list[str]:
        """The members of a list that are plain values."""
        return [m.value for m in self.members if m.plain]


def _yaml() -> Any:
    try:
        import yaml
    except ImportError as error:
        raise MissingParsers(f"parsers are not installed ({error.name}); run with `uv run --extra map`") from error
    return yaml


def _as_written(tag: str, text: str) -> bool:
    """Whether a loader hands on a value without quotes as it stands: `0x10`, `010` and `yes` become something else."""
    try:
        if tag == _TAG + "int":
            return str(int(text)) == text
        if tag == _TAG + "float":
            return str(float(text)) == text
    except ValueError:
        return False
    return tag != _TAG + "bool" or text in ("true", "false")


class _Tree:
    def __init__(self, yaml: Any, allowed: int, at_sign: str) -> None:
        self.scalar, self.sequence, self.mapping = yaml.ScalarNode, yaml.SequenceNode, yaml.MappingNode
        self.left, self.at_sign = allowed, at_sign

    def text(self, node: Any) -> str:
        return node.value.replace(self.at_sign, "@")

    def entry(self, node: Any, line: int, depth: int = 0) -> Entry:
        self.left -= 1
        if self.left < 0 or depth > _DEPTH:  # an alias can also name the list it stands in
            raise YamlUnread("aliases unfold to too much")
        made = Entry(line=line)
        if isinstance(node, self.scalar):
            if node.tag == _TAG + "null":
                return made
            made.value = self.text(node)
            known = node.tag.startswith(_TAG) and node.tag != _TAG + "binary"
            made.plain = known and "\n" not in made.value and (bool(node.style) or _as_written(node.tag, made.value))  # a style is a quote
            return made
        made.plain = False
        if isinstance(node, self.sequence):
            made.members = [self.entry(n, n.start_mark.line + 1, depth + 1) for n in node.value]
            return made
        merged: dict[str, Entry] = {}
        for key, value in node.value:
            if not isinstance(key, self.scalar):
                continue
            if key.tag == _TAG + "merge":
                for source in value.value if isinstance(value, self.sequence) else [value]:
                    if not isinstance(source, self.mapping):
                        raise YamlUnread(f"line {key.start_mark.line + 1}: `<<` needs a mapping")
                    merged = {**self.entry(source, 0, depth + 1).children, **merged}
                continue
            made.children[self.text(key)] = self.entry(value, key.start_mark.line + 1, depth + 1)
        made.children = {**merged, **made.children}  # what stands there wins over what is merged in
        return made


def parse_yaml(text: str) -> list[Entry]:
    """One root per document, at least one."""
    yaml = _yaml()
    if len(text) > _SIZE:
        raise YamlUnread("too large")
    # Maven fills in `@name@` before anybody reads the file. YAML gives `@` no meaning but forbids it at the start
    # of a value, so another character stands for it while the text is parsed.
    at_sign = next(c for c in map(chr, range(0xE000, 0xF8FF)) if c not in text)
    given = text.replace("@", at_sign)
    loader = yaml.CSafeLoader if yaml.__with_libyaml__ else yaml.SafeLoader
    tree = _Tree(yaml, len(text) + _UNFOLDED, at_sign)
    try:
        depth = 0
        for event in yaml.parse(given, Loader=loader):  # composing calls itself for each level
            depth += isinstance(event, yaml.CollectionStartEvent) - isinstance(event, yaml.CollectionEndEvent)
            if depth > _DEPTH:
                raise YamlUnread(f"line {event.start_mark.line + 1}: too deep")
        return [tree.entry(root, 0) for root in yaml.compose_all(given, Loader=loader)] or [Entry()]
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None) or getattr(error, "context_mark", None)
        raise YamlUnread(f"line {mark.line + 1}: no valid YAML" if mark else "no valid YAML") from None
