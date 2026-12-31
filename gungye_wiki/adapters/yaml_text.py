"""YAML read with `PyYAML`, which is loaded only where YAML is read: the hooks and `gye --version` do without it."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.program import starter


class YamlShapeError(ValueError):
    """A shape that is not read, or would be read as something else than what is written. The message holds no value."""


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


def read_kag_yaml(text: str, name: str) -> dict[str, Any]:
    """The settings of a `kag.yaml`: true, false, null and numbers are read as such, every other value is a text.

    `name` is the file that a `YamlShapeError` names, beside the line.
    """
    yaml = yaml_library()
    text = text.replace("\r\n", "\n")
    try:
        _refuse_marks(yaml, text, name)
        node = yaml.compose(text, Loader=yaml.BaseLoader)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        line = mark.line + 1 if mark else text.count("\n", 0, getattr(error, "position", 0)) + 1
        why = getattr(error, "problem", None) or getattr(error, "reason", "it is no YAML")
        raise YamlShapeError(f"{name} line {line}: {why}. {_how(why)}") from None
    if node is None:
        return {}
    if not isinstance(node, yaml.MappingNode):
        raise YamlShapeError(f"{name}: the top-level YAML document must be a mapping of `name: value` lines")
    found: dict[str, Any] = _value(yaml, node, text, name)
    return found


def _how(why: str) -> str:
    if "escape" in why or "hexdecimal" in why:
        return "Write the value in single quotes, where a backslash stays a backslash."
    if "'\\t'" in why:
        return "Tabs are not read here; write spaces."
    return "Write `name: value`, indented with spaces, and put a text with `: ` or a leading sign in quotes."


def _refused(name: str, mark: Any, why: str) -> YamlShapeError:
    return YamlShapeError(f"{name} line {mark.line + 1}: {why}")


def _refuse_marks(yaml: Any, text: str, name: str) -> None:
    """What `PyYAML` would take as a sign, and as nothing of the value."""
    for token in yaml.scan(text, Loader=yaml.BaseLoader):
        if isinstance(token, (yaml.AnchorToken, yaml.AliasToken, yaml.TagToken)):
            raise _refused(name, token.start_mark, "an alias (*name), an anchor (&name) or a tag (!name) is not read. "
                                                   "Write the value itself; if it is text, put it in quotes.")
        if isinstance(token, yaml.ScalarToken) and token.style == '"':
            after = text[token.start_mark.index : token.end_mark.index].replace("\\\\", "").split("\\")[1:]
            if any(part[:1] not in ('"', "n", "r", "t") for part in after):
                raise _refused(name, token.start_mark, "a backslash in double quotes would be read as something else. "
                                                       "Write the value in single quotes, where a backslash stays a backslash.")


def _value(yaml: Any, node: Any, text: str, name: str) -> Any:
    if isinstance(node, yaml.ScalarNode):
        rest = text[node.end_mark.index :].split("\n", 1)[0]
        if node.style is not None:
            if node.style in ("|", ">") and not node.value:
                raise _refused(name, node.start_mark, "nothing follows `|` or `>`; put it in quotes if it is the value")
            if rest.startswith("#"):
                raise _refused(name, node.start_mark, "`#` stands right after the closing quote; write a space before a comment")
            return node.value
        if rest.lstrip().startswith("#") and ('"' in node.value or "'" in node.value):
            raise _refused(name, node.start_mark, "what follows `#` is a comment here and would be lost; put the value in quotes")
        return _plain(node.value)
    if isinstance(node, yaml.SequenceNode):
        for item in node.value:
            after_dash = isinstance(item, yaml.CollectionNode) and not item.flow_style and text[: item.start_mark.index].rstrip(" ").endswith("-")
            if after_dash or node.flow_style and isinstance(item, yaml.MappingNode):
                raise _refused(name, item.start_mark, "a list item with `: ` or `- ` in it is not read as a text; put it in quotes")
        return [_value(yaml, item, text, name) for item in node.value]
    found: dict[str, Any] = {}
    for key, under in node.value:
        if not isinstance(key, yaml.ScalarNode) or key.style is None and ":" in key.value:
            raise _refused(name, key.start_mark, "a name has `:` in it; write `name: value`, with a space after the first `:`")
        if key.value in found:
            raise _refused(name, key.start_mark, f"duplicate YAML key: {key.value!r}")
        below = isinstance(under, yaml.ScalarNode) and under.style is None and under.start_mark.line > key.end_mark.line
        if below and ":" in under.value:
            raise _refused(name, under.start_mark, "`name:value` is one text in YAML; write `name: value`, with a space")
        found[key.value] = _value(yaml, under, text, name)
    return found


def _plain(text: str) -> Any:
    """A value without quotes; nothing after a name is an empty table."""
    low = text.lower()
    if not text:
        return {}
    if low in ("true", "false"):
        return low == "true"
    if low in ("null", "none", "~"):
        return None
    whole, point, rest = text.removeprefix("-").partition(".")
    if whole.isdecimal() and (rest.isdecimal() if point else True):
        return float(text) if point else int(text)
    return text
