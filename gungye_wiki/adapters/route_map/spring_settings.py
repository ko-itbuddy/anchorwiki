"""Settings files of a Spring module: which value a `${name}` has in which environment.

Order of the files, the last one wins: `application.*`, then `application-<environment>.*`; in each,
`config/` over the folder above it and `.properties` over yml; in one file the later document.
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterator
from dataclasses import dataclass, field, replace

from gungye_wiki.adapters.route_map.yaml_tree import Entry, YamlUnread, parse_yaml
from gungye_wiki.domain.redaction import find_values
from gungye_wiki.domain.signs import at_humps, is_word

_ON_PROFILE = ("spring.config.activate.on-profile", "spring.profiles")
_INCLUDE = "spring.profiles.include"
_GROUP = "spring.profiles.group."
_OTHER_CONDITION = "spring.config.activate.on-cloud-platform"
_CANONICAL = frozenset("abcdefghijklmnopqrstuvwxyz0123456789.-[]")
_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "f": "\f"}  # any other escaped character stands for itself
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
    return key.strip().replace("-", "").replace("_", "").lower()


# The last words of a name whose value is never taken over.
_PRIVATE_WORDS = frozenset("token secret password passwd pwd pass credential credentials key".split())
_PRIVATE_ENDS = ("token", "secret", "password", "passwd", "pwd", "credential", "credentials", "apikey", "accesskey", "privatekey",
                 "secretkey", "authkey", "signkey", "signingkey", "encryptionkey")


def ends_private(key: str) -> bool:
    """For a name as `same_key` gives it; a number behind it changes nothing."""
    return key.rstrip("0123456789").endswith(_PRIVATE_ENDS)


def is_private(name: str, value: str = "") -> bool:
    """Whether a setting's name, or what it holds, says that its value is not to be shown."""
    words = "".join(c if c.isascii() and c.isalpha() else " " for c in at_humps(name, " ").lower()).split()
    if "[" in name:
        words += [w.removesuffix("s") for w in words]  # `api-keys[0]` is one of several keys
    if any(w in _PRIVATE_WORDS or ends_private(w) for w in words) or ends_private(same_key(name)):
        return True
    return bool(value) and bool(find_values(f"{name}: {value}") or find_values(value))


def settings_place(path: str, names: tuple[str, ...] = ("application",)) -> tuple[bool, str] | None:
    """(in `config/`, environment) of a settings file with one of these names; None for any other file."""
    folder, name = posixpath.split(path)
    stem, _, ending = name.rpartition(".")
    base, dash, environment = stem.partition("-")
    if ending not in ("properties", "yml", "yaml") or base not in names or dash and not is_word(environment, "_-"):
        return None
    under = f"/{folder}"
    config = under.endswith("/src/main/resources/config")
    return (config, environment) if config or under.endswith("/src/main/resources") else None


def is_application_file(path: str) -> bool:
    return settings_place(path) is not None


def _escaped(text: str, at: int) -> tuple[str, int]:
    """The character written at `at`, and where the next one begins."""
    if text[at] == "\\" and at + 1 < len(text):
        return _ESCAPES.get(text[at + 1], text[at + 1]), at + 2
    return text[at], at + 1


def _property(text: str) -> tuple[str, str] | None:
    """(key, value) of one logical line as `java.util.Properties` splits it: the key ends at the first
    `=`, `:` or white space that no backslash holds."""
    key, value, at = "", "", 0
    while at < len(text) and text[at] not in "=:" and not text[at].isspace():
        one, at = _escaped(text, at)
        key += one
    if not key:
        return None
    rest = text[at:].lstrip()
    if rest.startswith(("=", ":")):
        rest = rest[1:].lstrip()
    at = 0
    while at < len(rest):
        one, at = _escaped(rest, at)
        value += one
    return key, value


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
        found = _property(text)
        if found:
            document.append((found[0], None if "\\u" in text else found[1], number))
    yield document


def _yaml(source: str) -> Iterator[Document]:
    def flat(entry: Entry, path: str) -> Iterator[tuple[str, str | None, int]]:
        if path and not entry.children:
            profiles = path in _ON_PROFILE or path == _INCLUDE or path.startswith(_GROUP)
            listed = profiles and entry.members and all(m.plain for m in entry.members)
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
    group_defs: dict[str, list[str]] = field(default_factory=dict)
    include_defs: dict[str, list[str]] = field(default_factory=dict)
    _standalone: set[str] = field(default_factory=lambda: {""})
    _conditions: set[str] = field(default_factory=set)
    unread: set[str] = field(default_factory=set)  # environments with a file that is not valid: it may set anything

    def add(self, name: str, source: str) -> None:
        place = settings_place(name)
        assert place is not None
        config, own = place
        group = (bool(own), config, name.endswith(".properties"))
        if own:
            self._standalone.add(own)
        try:
            read = list(documents(name, source))
        except YamlUnread:
            self.unread.add(own)
            return
        for number, document in enumerate(read):
            values = {key: value for key, value, _ in document}
            condition = next((values[k] for k in _ON_PROFILE if k in values), "")
            names: list[str | None] = [n.strip() for n in condition.split(",")] if condition is not None else [None]
            if _OTHER_CONDITION in values or any(n is None or n and not is_word(n, "_-") for n in names):
                names = [None]
            elif own:
                names = [own] if names in ([""], [own]) else [None]
            self._conditions.update(n for n in names if n)
            for key, value, line in document:
                if value and (key == _INCLUDE or key.startswith(_GROUP)):
                    members = [m.strip() for m in value.split(",") if is_word(m.strip(), "_-")]
                    if key == _INCLUDE:
                        for env in names:
                            if env is not None:
                                self.include_defs.setdefault(env, []).extend(members)
                    elif is_word(profile := key.removeprefix(_GROUP), "_-") and "" in names:
                        self.group_defs[profile] = members
                self.found.setdefault(key, []).extend(Setting(value, name, line, n, group, number) for n in names)

    @property
    def environments(self) -> set[str]:
        helpers = {m for defs in (self.group_defs, self.include_defs) for members in defs.values() for m in members}
        return self._standalone | self.group_defs.keys() | (self._conditions - helpers)

    def _profiles(self, environment: str) -> list[str]:
        # Visit dependencies first, so the requested environment has final say.
        order = [""]
        seen: set[str] = set()
        stack = [(environment, False)]
        while stack:
            name, done = stack.pop()
            if done:
                if name:
                    order.append(name)
            elif name not in seen:
                seen.add(name)
                stack.append((name, True))
                members = [*self.include_defs.get(name, []), *self.group_defs.get(name, [])]
                if name == environment and name:
                    members = [*self.include_defs.get("", []), *members]
                stack.extend((n, False) for n in reversed(members))
        return order

    def _value(self, name: str, environment: str) -> Setting | None:
        profiles = self._profiles(environment)
        if self.unread.intersection(profiles):
            raise SettingUnsure(name)
        keys = [name]
        if name and _CANONICAL.issuperset(name):  # only a name in small letters and dashes stands for the other spellings
            keys = [key for key in self.found if same_key(key) == same_key(name)]
        there = [s for key in keys for s in self.found.get(key, ()) if s.environment is None or s.environment in profiles]
        if not there:
            return None
        if any(s.environment is None for s in there):
            raise SettingUnsure(name)
        active = next(p for p in reversed(profiles) if any(s.environment == p for s in there))
        there = [s for s in there if s.environment == active]
        top = max(s.group for s in there)
        last = [s for s in there if s.group == top]
        if len({s.file for s in last}) > 1 and len({s.value for s in last}) > 1:
            raise SettingUnsure(name)
        chosen = max(last, key=lambda s: (s.document, s.line))
        if chosen.value is None:
            raise SettingUnsure(name)
        # Route labels follow the active profile, evidence keeps the defining file and line.
        return replace(chosen, environment=environment) if active and active != environment else chosen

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
