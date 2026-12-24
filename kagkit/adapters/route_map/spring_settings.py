"""Settings files of a Spring module: which value a `${name}` has in which environment.

Order of the files, the last one wins: `application.*`, then `application-<environment>.*`; in each,
`config/` over the folder above it and `.properties` over yml; in one file the later document.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from kagkit.adapters.route_map.yaml_tree import Entry, YamlUnread, parse_yaml
from kagkit.domain.redaction import find_values

_FILE = re.compile(r"(^|/)src/main/resources/(config/)?application(?:-([\w-]+))?\.(properties|ya?ml)$")
_ON_PROFILE = ("spring.config.activate.on-profile", "spring.profiles")
_OTHER_CONDITION = "spring.config.activate.on-cloud-platform"
_CANONICAL = re.compile(r"[a-z0-9.\-\[\]]+")
_DEPTH = 10

Document = list[tuple[str, "str | None", int]]  # (key, value, line); None = there, but not readable


class SettingMissing(ValueError):
    """No file has the setting and the code gives no default."""

    reason = "setting_not_found"


class SettingUnsure(ValueError):
    """The setting is there, but which value counts cannot be told."""

    reason = "setting_not_certain"


def same_key(key: str) -> str:
    """`orderQueue`, `order-queue` and `order_queue` are one key."""
    return re.sub(r"[-_]", "", key.strip()).lower()


# The last words of a name whose value is never taken over.
_PRIVATE_WORDS = frozenset("token secret password passwd pwd pass credential credentials key".split())
_PRIVATE_END = re.compile(r"(token|secret|password|passwd|pwd|credentials?|(api|access|private|auth|sign|signing|encryption)key)\d*$")


def is_private(name: str, value: str = "") -> bool:
    """Whether a setting's name, or what it holds, says that its value is not to be shown."""
    words = re.findall(r"[a-z]+", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).lower())
    if "[" in name:
        words += [w.removesuffix("s") for w in words]  # `api-keys[0]` is one of several keys
    if any(w in _PRIVATE_WORDS or _PRIVATE_END.search(w) for w in words) or _PRIVATE_END.search(same_key(name)):
        return True
    return bool(value) and bool(find_values(f"{name}: {value}") or find_values(value))


def is_application_file(path: str) -> bool:
    return bool(_FILE.search(path))


def _properties(source: str) -> Iterator[Document]:
    document: Document = []
    rows = enumerate(source.splitlines(), 1)
    for number, raw in rows:
        if raw.rstrip() in ("#---", "!---"):
            yield document
            document = []
            continue
        text = raw.strip()
        if not text or text[0] in "#!":
            continue
        while (len(text) - len(text.rstrip("\\"))) % 2:
            text = text[:-1] + next(rows, (0, ""))[1].strip()
        found = re.match(r"((?:\\.|[^\\\s=:])+)\s*[=:]?\s*(.*)$", text)
        if found:
            key, value = (re.sub(r"\\(.)", r"\1", part) for part in found.groups())
            document.append((key, None if "\\u" in text else value, number))
    yield document


def _yaml(source: str) -> Iterator[Document]:
    def flat(entry: Entry, path: str) -> Iterator[tuple[str, str | None, int]]:
        if path and not entry.children:
            listed = path in _ON_PROFILE and entry.members and all(m.plain for m in entry.members)
            yield path, ",".join(entry.items) if listed else entry.value if entry.plain else None, entry.line
        for key, inner in entry.children.items():
            yield from flat(inner, f"{path}.{key}" if path and not key.startswith("[") else path + key)
        for number, inner in enumerate(entry.members):
            yield from flat(inner, f"{path}[{number}]")

    for root in parse_yaml(source):
        yield list(flat(root, ""))


def documents(name: str, source: str) -> Iterator[Document]:
    """The settings of a file, one list for each document in it. Raises `YamlUnread`."""
    return _properties(source) if name.endswith(".properties") else _yaml(source)


@dataclass(frozen=True)
class Setting:
    value: str | None
    file: str
    line: int
    environment: str | None  # "" = the default; None = a condition that is not a plain name
    group: tuple[bool, bool, bool]  # rank of the file
    document: int


@dataclass
class Settings:
    """What the application files of one module say."""

    found: dict[str, list[Setting]] = field(default_factory=dict)  # key as written -> its values
    environments: set[str] = field(default_factory=lambda: {""})
    unread: set[str] = field(default_factory=set)  # environments with a file that is not valid: it may set anything

    def add(self, name: str, source: str) -> None:
        place = _FILE.search(name)
        assert place is not None
        own = place.group(3) or ""
        group = (bool(own), bool(place.group(2)), name.endswith(".properties"))
        if own:
            self.environments.add(own)
        try:
            read = list(documents(name, source))
        except YamlUnread:
            self.unread.add(own)
            return
        for number, document in enumerate(read):
            values = {key: value for key, value, _ in document}
            condition = next((values[k] for k in _ON_PROFILE if k in values), "")
            names: list[str | None] = [n.strip() for n in condition.split(",")] if condition is not None else [None]
            if _OTHER_CONDITION in values or any(n is None or re.search(r"[^\w-]", n) for n in names):
                names = [None]
            elif own:
                names = [own] if names in ([""], [own]) else [None]
            self.environments.update(n for n in names if n)
            for key, value, line in document:
                self.found.setdefault(key, []).extend(Setting(value, name, line, n, group, number) for n in names)

    def _value(self, name: str, environment: str) -> Setting | None:
        if self.unread & {"", environment}:
            raise SettingUnsure(name)
        keys = [name]
        if _CANONICAL.fullmatch(name):  # only a name in small letters and dashes stands for the other spellings
            keys = [key for key in self.found if same_key(key) == same_key(name)]
        there = [s for key in keys for s in self.found.get(key, ()) if s.environment in ("", environment, None)]
        if not there:
            return None
        if any(s.environment is None for s in there):
            raise SettingUnsure(name)
        top = max(s.group for s in there)
        last = [s for s in there if s.group == top]
        if len({s.file for s in last}) > 1 and len({s.value for s in last}) > 1:
            raise SettingUnsure(name)
        chosen = max(last, key=lambda s: (s.document, s.line))
        if chosen.value is None:
            raise SettingUnsure(name)
        return chosen

    def fill(self, written: str, environment: str, depth: int = 0) -> tuple[str, tuple[Setting, ...]]:
        """`written` with every `${name}` and `${name:default}` replaced, and the settings used for it.

        A private value stays out: `{$name}` stands in its place, and its setting is not among those used.
        """
        text, used, at = "", [], 0
        while (start := written.find("${", at)) >= 0:
            end, level = start + 2, 1
            while end < len(written) and level:
                level += {"{": 1, "}": -1}.get(written[end], 0)
                end += 1
            name, colon, default = written[start + 2:end - 1].partition(":")
            if level or "${" in name or depth > _DEPTH:
                raise SettingUnsure(name)
            setting = self._value(name.strip(), environment)
            if setting is None and not colon:
                raise SettingMissing(name)
            value = default if setting is None else str(setting.value)
            if is_private(name.strip(), value):
                inside = value.strip("/")
                if "/" in inside and "${" not in inside:
                    raise SettingUnsure(name)  # how many parts of the address it fills is not told
                front, back = "/" * value.startswith("/"), "/" * (value.endswith("/") and len(value) > 1)
                text += f"{written[at:start]}{front}{{${name.strip()}}}{back}"
                at = end
                continue
            inner, more = self.fill(value, environment, depth + 1)
            text += written[at:start] + inner
            used += [*([setting] if setting else []), *more]
            at = end
        return text + written[at:], tuple(used)
