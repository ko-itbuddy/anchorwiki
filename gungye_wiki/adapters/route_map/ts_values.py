"""What a URL expression is made of, and how it turns into (base, path).

A value is a tuple of parts:
  ("lit", text)          literal text
  ("base", text)         a constant that declares a base URL
  ("name", chain)        a name defined outside the code read here (env, import)
  ("value", name)        a runtime value
  ("opaque", "")         computed by code (a method result, an unreadable expression)
  ("undef", "")          an argument the caller did not pass
  ("arg", fn, i, name)   parameter `i` of function `fn`
  ("prop", fn, i, prop, default)  a property of an object parameter
  ("choice", test, then, other)   a ternary
"""

from __future__ import annotations

from dataclasses import dataclass
from string import ascii_uppercase, digits
from urllib.parse import urlsplit

from gungye_wiki.domain.route_map import PARAM, SAME_ORIGIN, Path, split_path

Value = tuple
_BASES = ("url", "uri", "base", "root", "host", "origin", "api", "endpoint", "server")
_PATHS = frozenset({"url", "uri", "path", "endpoint", "resource", "route"})

OPAQUE: Value = (("opaque", ""),)


def lit(text: str) -> Value:
    return (("lit", text),)


class Unreadable(Exception):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(reason)
        self.reason, self.detail = reason, detail


@dataclass(frozen=True)
class Interceptor:
    base: str = ""  # base it puts in front of relative HttpClient URLs
    guarded: bool = False  # leaves absolute URLs alone
    problem: str = ""


def is_baseish(name: str) -> bool:
    return name.rsplit(".", 1)[-1].lower().removesuffix("_").endswith(_BASES)


def _is_constant(name: str) -> bool:
    """`API_URL`: written as a constant is."""
    return len(name) > 1 and name[0] in ascii_uppercase and not name.strip(ascii_uppercase + digits + "_")


def _origin(text: str) -> str:
    """`https://host` or `//host` at the start of the text; "" without one."""
    try:
        parts = urlsplit(text)
    except ValueError:  # an address in brackets that is none
        return ""
    start = len(parts.scheme) + 1 if parts.scheme else 0
    return text[:start + 2 + len(parts.netloc)] if text.startswith("//", start) else ""


def _before_marks(text: str) -> str:
    """The text before its query or fragment."""
    return text.partition("?")[0].partition("#")[0]


def clean_base(text: str) -> str:
    """A literal base URL without user info and without a trailing slash."""
    first, *others = text.split("//")
    others = [piece[piece.index("@") + 1:] if "@" in piece.partition("/")[0] else piece for piece in others]
    return "//".join([first, *others]).rstrip("/") or SAME_ORIGIN


def literal_text(value: Value) -> str | None:
    if all(part[0] in ("lit", "base") for part in value):
        return "".join(part[1] for part in value)
    return None


def _truth(value: Value) -> bool | None:
    if any(part[0] in ("lit", "base") and part[1] for part in value):
        return True
    return False if all(part[0] in ("lit", "undef") for part in value) else None


def _before_query(value: Value) -> Value:
    found: list = []
    for part in value:
        if part[0] != "lit":
            found.append(part)
            continue
        head = _before_marks(part[1])
        if found and found[-1][0] == "lit":
            found[-1] = ("lit", found[-1][1] + head)
        elif head:
            found.append(("lit", head))
        if head != part[1]:
            break
    return tuple(found)


def settle(value: Value) -> Value:
    """Decide the ternaries; an undecided one is fine when only the query string differs."""
    found: list = []
    for part in value:
        if part[0] != "choice":
            found.append(part)
            continue
        test, then, other = part[1], part[2], part[3]
        truth = _truth(settle(test))
        if truth is not None:
            found += settle(then if truth else other)
            continue
        left, right = settle(then), settle(other)
        if _before_query(left) != _before_query(right):
            raise Unreadable("url_dynamic", "ternary")
        found += _before_query(left)
        if left != right:
            found.append(("lit", "?"))
    return tuple(found)


def _merged(value: Value) -> list:
    found: list = []
    for part in value:
        if part[0] == "lit" and found and found[-1][0] == "lit":
            found[-1] = ("lit", found[-1][1] + part[1])
        elif not (part[0] == "lit" and not part[1]):
            found.append(part)
    return found


def mentions(value: Value, fn: object) -> bool:
    return any(
        (part[0] in ("arg", "prop") and part[1] == fn)
        or (part[0] == "choice" and any(mentions(v, fn) for v in part[1:]))
        for part in value
    )


def _alternatives(value: Value) -> list[Value]:
    """The value with each ternary replaced by one of its branches."""
    found: list[Value] = [()]
    for part in value:
        branches = [*_alternatives(part[2]), *_alternatives(part[3])] if part[0] == "choice" else [(part,)]
        found = [head + tail for head in found for tail in branches][:16]
    return found


def passes_through(url: Value, fn: object) -> bool:
    """True when a parameter of `fn` shapes the path itself, not just fills one segment."""
    return any(_shapes(_merged(value), fn) for value in _alternatives(url))


def _shapes(parts: list, fn: object) -> bool:
    for i, part in enumerate(parts):
        if part[0] == "prop" and part[1] == fn:
            return True
        if part[0] != "arg" or part[1] != fn:
            continue
        before = parts[i - 1] if i else None
        after = parts[i + 1] if i + 1 < len(parts) else None
        if part[3].lower() in _PATHS or before is None or before[0] != "lit" or not before[1].endswith("/"):
            return True
        if before[1] == "/" and (i == 1 or parts[i - 2][0] in ("name", "base")):
            return True  # the first segment after the base
        if after is not None and not (after[0] == "lit" and after[1][:1] in ("/", "?", "#")):
            return True
    return False


def _env_name(name: str) -> bool:
    prefix, _, key = name.rpartition(".")
    return prefix in ("process.env", "import.meta.env") and key.isascii() and key.replace("$", "_").isidentifier()


def environment_base(base: Value | None) -> str:
    """Stable key for an Axios base assembled from environment names and source literals."""
    parts = _merged(settle(base)) if base else []
    env = [p for p in parts if p[0] == "name" and _env_name(p[1])]
    if not env or any(p[0] != "lit" and p not in env for p in parts):
        return ""
    if len(parts) == 1:
        return env[0][1]
    return "".join(p[1] if p[0] == "lit" else "${" + p[1] + "}" for p in parts)


def _client_base(base: Value, env: str) -> str:
    if env:
        return env
    parts = _merged(settle(base))
    if len(parts) == 1 and parts[0][0] in ("lit", "base"):
        text = parts[0][1]
        if not (text.startswith("/") or _origin(text)):
            raise Unreadable("relative_path", "baseURL")
        return clean_base(text)
    if len(parts) == 1 and parts[0][0] == "name":
        return parts[0][1]
    raise Unreadable("non_literal_base", "baseURL")


def _leading(parts: list) -> tuple[str, list]:
    """Split off a base written in front of the URL itself."""
    head = parts[0]
    after = parts[1][1] if len(parts) > 1 and parts[1][0] == "lit" else ""
    if head[0] == "base":
        return clean_base(head[1]), parts[1:]
    if head[0] == "name":
        if is_baseish(head[1]) or after[:1] in ("/", "?"):
            return head[1], parts[1:]
        constant = _is_constant(head[1].rsplit(".", 1)[-1])
        raise Unreadable("constant_reference" if constant else "non_literal_path", head[1])
    if head[0] == "lit" and (origin := _origin(head[1])):
        if origin == head[1] and len(parts) > 1 and not after:
            raise Unreadable("non_literal_base", "<origin>")
        return clean_base(origin), [("lit", head[1][len(origin):]), *parts[1:]]
    return "", parts


def _segments(parts: list) -> Path:
    joined, values = "", []
    for part in parts:
        if part[0] in ("lit", "base"):
            joined += part[1].replace("\0", "")
        else:
            joined += "\0"
            values.append(part)
    joined = _before_marks(joined)
    found: list[str] = []
    used = 0
    for segment in split_path(joined):
        if segment == "\0":
            part = values[used]
            used += 1
            kind = part[0]
            name = str(part[3] if kind == "arg" else part[1])
            if kind in ("name", "value") and _is_constant(name.rsplit(".", 1)[-1]):
                raise Unreadable("constant_reference", name)
            # A parameter as the first segment could stand for any resource: not linked.
            if kind not in ("value", "arg") or not found:
                raise Unreadable("non_literal_path", name if kind in ("name", "value", "arg") else "")
            found.append(PARAM)
        elif "\0" in segment:
            raise Unreadable("partial_segment")
        elif segment in (".", ".."):
            raise Unreadable("relative_path")
        else:
            found.append(segment)
    return tuple(found)


def assemble(url: Value, base: Value | None, interceptor: Interceptor | None, env: str = "") -> tuple[str, Path]:
    """(base, path segments) of one request, or `Unreadable` with the reason."""
    parts = _merged(settle(url))
    if not any(p[0] in ("lit", "base", "name") for p in parts):
        names = [p[1] if p[0] == "value" else p[3] for p in parts if p[0] in ("value", "arg")]
        if names and _is_constant(names[0].rsplit(".", 1)[-1]):
            raise Unreadable("constant_reference", names[0])
        raise Unreadable("non_literal_path", names[0] if names else "")
    head = parts[0]
    # A lone unknown global (`fetch(url)`) is not a setting that declares a URL.
    if len(parts) == 1 and head[0] == "name" and "." not in head[1] and not _is_constant(head[1]):
        raise Unreadable("non_literal_path", head[1])
    front, rest = _leading(parts)
    if not front and head[0] not in ("lit", "value", "arg"):
        raise Unreadable("non_literal_path")
    rooted = head[0] == "lit" and head[1].startswith("/")
    if interceptor is not None:
        if interceptor.problem:
            raise Unreadable(interceptor.problem, "interceptor")
        if not front:
            if not rooted:
                raise Unreadable("relative_path", "interceptor")
            front = interceptor.base
        elif not interceptor.guarded:
            raise Unreadable("interceptor_conflict", "interceptor")
    if not front:
        if base is not None:
            front = _client_base(base, env)
        elif rooted:
            front = SAME_ORIGIN
        elif head[0] == "lit":
            raise Unreadable("relative_path")
        else:
            raise Unreadable("non_literal_path")
    return front, _segments(rest)
