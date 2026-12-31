"""What a PHP service asks of others: Laravel's `Http` facade, Guzzle, and queued jobs."""

from __future__ import annotations

from gungye_wiki.adapters.route_map.backend import ABSOLUTE, VERBS, finished, joined, variables, with_server
from gungye_wiki.adapters.route_map.laravel_jobs import LaravelJobs
from gungye_wiki.adapters.route_map.laravel_routes import _arguments, _array, _string
from gungye_wiki.adapters.route_map.messages import uses_of
from gungye_wiki.adapters.route_map.php_code import PhpCode, chain
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, named, parse, parse_loosely, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_values import OPAQUE, Value
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.route_map import Call, Gap, MapConfig, Unread
from gungye_wiki.ports.lsp import LanguageServer, Servers
from gungye_wiki.ports.route_map import ReadResult

READS = {"php": ("Illuminate\\Support\\Facades\\Http", "GuzzleHttp")}  # the libraries it reads, as adapters/libraries/known.toml names them

_HTTP = "Illuminate\\Support\\Facades\\Http"
_GUZZLE = ("GuzzleHttp\\Client", "GuzzleHttp\\ClientInterface")
# Links of an `Http::` chain that leave the address alone.
_NEUTRAL = frozenset(
    "timeout connectTimeout retry attach contentType bodyFormat replaceHeaders sink dump async maxRedirects createPendingRequest".split())
_NEUTRAL_FRONTS = ("with", "as", "accept", "throw")
_SETS_ADDRESS = frozenset("withOptions withUrlParameters withMiddleware withRequestMiddleware".split())
_NO_REQUEST = ("fake", "assert", "response", "preventStray", "macro")  # how calls of `Http` begin that ask nobody


def _is_neutral(link: str) -> bool:
    return link in _NEUTRAL or link.startswith(_NEUTRAL_FRONTS) and link not in _SETS_ADDRESS


def _is_site(node: Node) -> bool:
    """`Http::get(..)`, `new Client(..)`"""
    if node.type == "scoped_call_expression":
        return text(child(node, "scope")).rpartition("\\")[2] == "Http" and not text(child(node, "name")).startswith(_NO_REQUEST)
    return node.type == "object_creation_expression" and any(
        n.type in ("name", "qualified_name") and text(n).lstrip("\\") in ("Client", "GuzzleHttp\\Client") for n in named(node)[:1])


class PhpClientReader:
    name = "php-clients"
    version = f"2+{grammar_version('tree-sitter-php')}"
    side = "call"
    servers: tuple[str, ...] = ("php",)

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers

    def language(self, rel_path: str) -> str | None:
        return "php" if rel_path.endswith(".php") and not rel_path.endswith(".blade.php") else None

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(_is_site(node) for source in files.values() if "Http::" in source or "Client" in source
                   for node in walk(parse_loosely("php", source.encode("utf-8"))))

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        return with_server(self._servers, repo, "php", files, lambda server: self._read(repo, files, config, server))

    @staticmethod
    def _read(repo: str, files: dict[str, str], config: MapConfig, server: LanguageServer | None) -> ReadResult:
        result = ReadResult()
        php = PhpCode(server)
        for name, source in one_by_one(sorted(files.items())):
            try:
                php.load(name, parse("php", source))
            except ParseFailed as error:
                result.unread.append(Unread(repo, name, f"parse_error: {error}"))
        for name, root in php.roots.items():
            for node in walk(root):
                if node.type not in ("member_call_expression", "nullsafe_member_call_expression", "scoped_call_expression"):
                    continue
                item = _facade(php, repo, name, node) or _guzzle(php, repo, name, node)
                if item is not None and item not in result.calls and item not in result.gaps:
                    result.request(item)
        uses, gaps = uses_of(LaravelJobs().read(repo, php), config)
        result.uses += uses
        result.gaps += gaps
        return result


def _verb(name: str, given: list[Node], explicit: str) -> tuple[str, list[Node]] | None:
    """(verb, arguments from the URL on) of `get(url)` or `request('GET', url)`."""
    if name.lower() in VERBS and given:
        return name.upper(), given
    if name == explicit and len(given) > 1:
        return (_string(given[0]) or "").upper(), given[1:]
    return None


def _facade(php: PhpCode, repo: str, file: str, node: Node) -> Call | Gap | None:
    links, start = chain(node)
    if not links or not node.type.endswith("call_expression"):
        return None
    if start.type == "variable_name" and (origin := php.made(start)) is not None and origin.type.endswith("call_expression"):
        before, start = chain(origin)
        links = [*before, *links]
    if start.type not in ("name", "qualified_name") or php.full(file, start) != _HTTP:
        return None
    name, given, _ = links[-1]
    spot = php.spot(repo, file, node, child(node, "name"))
    if name == "pool":
        return finished(spot, "", OPAQUE)
    asked = _verb(name, given, "send")
    if asked is None:
        return None
    verb, rest = asked
    base: Value | None = None
    filled = False
    for step, step_given, _ in links[:-1]:
        if step == "baseUrl" and len(step_given) == 1:
            base = php.value(file, step_given[0])
        elif step == "withUrlParameters":
            filled = True
        elif step == "withOptions" and step_given and _option(step_given[0], "base_uri") is False:
            continue
        elif not _is_neutral(step):
            base = OPAQUE  # a macro or an option that may set the address
    url = php.value(file, rest[0])
    if filled:
        url = OPAQUE if any(p[0] == "lit" and "{+" in p[1] for p in url) else variables(url)
    if base is not None and base != OPAQUE:
        url = _after_base(url)
    return finished(spot, verb, url, base)


def _after_base(url: Value) -> Value:
    """`orders` and `/orders` mean the same behind a Laravel base URL."""
    if url and url[0][0] == "lit" and not url[0][1].startswith(("/", *ABSOLUTE)):
        return (("lit", "/" + url[0][1]), *url[1:])
    return url


def _option(node: Node, key: str) -> Node | bool | None:
    """The value of an array option; False = it is not set, None = the options cannot be read."""
    items = _array(node)
    if items is None or any(len(i) != 2 or _string(i[0]) is None and "::" not in text(i[0]) for i in items):
        return None
    for item in items:
        if _string(item[0]) == key:
            return item[1]
    return False


def _guzzle(php: PhpCode, repo: str, file: str, node: Node) -> Call | Gap | None:
    if node.type == "scoped_call_expression":
        return None
    name = text(child(node, "name"))
    asked = _verb(name.removesuffix("Async"), _arguments(node), "request")
    if asked is None:
        return None
    made = php.made(child(node, "object"))
    if made is None:
        address = php.value(file, asked[1][0])
        if not (address and address[0][0] == "lit" and address[0][1].startswith(ABSOLUTE)):
            return None
        spot = php.spot(repo, file, node, child(node, "name"))  # a full address, but by whom?
        return Gap("call", "unknown_client", repo, file, spot.line, asked[0], line_end=spot.line_end,
                   function=spot.function, function_lines=spot.function_lines)
    base: Value | None = None
    if made.type == "object_creation_expression":
        cls = next((n for n in named(made) if n.type in ("name", "qualified_name")), None)
        if cls is None or php.full(file, cls) not in _GUZZLE:
            return None
        given = _arguments(made) or [a for n in named(made) if n.type == "arguments" for a in _plain(n)]
        option = _option(given[0], "base_uri") if given else False
        base = OPAQUE if option is None else php.value(file, option) if option else None
    elif made.type in ("simple_parameter", "property_promotion_parameter"):
        kind = child(made, "type")
        if kind is None or php.full(file, _type_name(kind)) not in _GUZZLE:
            return None
        base = OPAQUE  # it is made elsewhere
    else:
        return None
    verb, rest = asked
    url = php.value(file, rest[0])
    if base is not None and base != OPAQUE:
        url, base = joined(base, url, php.default(base)), None
    return finished(php.spot(repo, file, node, child(node, "name")), verb, url, base)


def _type_name(node: Node) -> Node:
    while node.type not in ("name", "qualified_name") and named(node):
        if len(named(node)) != 1:
            return node  # a union
        node = named(node)[0]
    return node


def _plain(holder: Node) -> list[Node]:
    return [named(a)[-1] if a.type == "argument" else a for a in named(holder)]
