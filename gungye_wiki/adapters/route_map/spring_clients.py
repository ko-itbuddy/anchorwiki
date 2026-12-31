"""What a Spring service asks of others: HTTP calls, and messages over RabbitMQ, Kafka and Amazon SQS.

Read: `RestTemplate`, `RestClient`, `WebClient`, `@FeignClient` and `@HttpExchange` interfaces.
A receiver counts only when its type is certain, and a base URL only when the text leads to it;
the rest are gaps.
"""

from __future__ import annotations

from dataclasses import replace

from gungye_wiki.adapters.route_map.broker_configs import config_kind, configured_messages, rabbit_bindings, vhost_name
from gungye_wiki.adapters.route_map.backend import ABSOLUTE, VERBS, finished, placeholders, slashed, variables, with_server
from gungye_wiki.adapters.route_map.java_code import (
    REST_CLIENT,
    REST_TEMPLATE,
    WEB_CLIENT,
    JavaCode,
    args,
    around,
    invocations,
    label,
)
from gungye_wiki.adapters.route_map.messages import RABBITMQ, message_gap, uses_of
from gungye_wiki.adapters.route_map.spring_queues import SpringQueues, _module, is_settings
from gungye_wiki.adapters.route_map.spring_settings import same_key
from gungye_wiki.adapters.route_map.spring_schedules import schedules
from gungye_wiki.adapters.route_map.spring_routes import _SHORTCUTS, _arguments, _Mark
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, named, parse, parse_loosely, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_values import OPAQUE, Value, lit, literal_text
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.route_map import Call, Gap, MapConfig, Unread
from gungye_wiki.ports.lsp import LanguageServer, Servers
from gungye_wiki.ports.route_map import ReadResult

READS = {"java": (
    "org.springframework.web.client", "org.springframework.web.reactive.function.client",
    "org.springframework.web.service.annotation", "org.springframework.cloud.openfeign")}  # the libraries it reads, as adapters/libraries/known.toml names them

_TEMPLATE = {
    "getForObject": "GET", "getForEntity": "GET", "headForHeaders": "HEAD", "postForObject": "POST",
    "postForEntity": "POST", "postForLocation": "POST", "patchForObject": "PATCH", "put": "PUT",
    "delete": "DELETE", "optionsForAllow": "OPTIONS", "exchange": "", "execute": "",
}
_TELLING = frozenset(_TEMPLATE) - {"put", "delete", "exchange", "execute"}  # names nothing else uses
_FLUENT = (REST_CLIENT, WEB_CLIENT)
_EXCHANGE = {"GetExchange": "GET", "PostExchange": "POST", "PutExchange": "PUT", "PatchExchange": "PATCH",
             "DeleteExchange": "DELETE"}
_FEIGN = "org.springframework.cloud.openfeign.FeignClient"
_SERVICE = "org.springframework.web.service.annotation."


def _is_site(node: Node) -> bool:
    """`template.getForObject(..)`, `client.get().uri(..)`, `@FeignClient`, `@GetExchange`"""
    if node.type in ("annotation", "marker_annotation"):
        return text(child(node, "name")).rpartition(".")[2] in ("FeignClient", *_EXCHANGE)
    if node.type != "method_invocation" or (holder := child(node, "object")) is None:
        return False
    return label(node) in _TELLING or label(node) == "uri" and holder.type == "method_invocation" and label(holder) in VERBS and not args(holder)


class SpringClientReader:
    name = "spring-clients"
    version = f"8+{grammar_version('tree-sitter-java')}+{grammar_version('PyYAML')}"
    side = "call"
    servers: tuple[str, ...] = ("java",)

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers

    def language(self, rel_path: str) -> str | None:
        if rel_path.endswith(".java"):
            return "java"
        return "spring-config" if is_settings(rel_path) or config_kind(rel_path) else None

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(_is_site(node) for name, source in files.items() if name.endswith(".java")
                   for node in walk(parse_loosely("java", source.encode("utf-8"))))

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        return with_server(self._servers, repo, "java", files, lambda server: self._read(repo, files, config, server))

    def _read(
        self, repo: str, files: dict[str, str], config: MapConfig, server: LanguageServer | None
    ) -> ReadResult:
        result = ReadResult()
        java = JavaCode(server)
        for name, source in one_by_one(sorted(files.items())):
            if is_settings(name) or config_kind(name):
                continue
            try:
                java.load(name, parse("java", source))
            except ParseFailed as error:
                result.unread.append(Unread(repo, name, f"parse_error: {error}"))
        found: list[Call | Gap] = []
        for name, root in java.roots.items():
            for call in invocations(root):
                item = _template_call(java, repo, name, call) or _fluent_call(java, repo, name, call)
                if item is not None:
                    found.append(item)
            for node in walk(root):
                if node.type == "interface_declaration":
                    found += _declared(java, repo, name, node)
        for item in dict.fromkeys(found):
            result.request(item)
        queues = SpringQueues(repo, java, files)
        messages = queues.result
        queues_found, messages.messages = messages.messages, []
        for message in queues_found:
            settings = queues.settings.get(_module(message.spot.file))
            if message.broker != RABBITMQ or settings is None:
                messages.messages.append(message)
                continue
            values = settings.values.get(same_key("spring.rabbitmq.virtual-host"), {"/"})
            if len(values) == 1 and not settings.unread and (vhost := vhost_name(next(iter(values)))):
                messages.messages.append(replace(message, vhost=vhost))
            else:
                messages.gaps.append(message_gap(message.role, message.broker, message.spot, "vhost_not_certain"))
        messages.messages.extend(configured_messages(repo, files))
        for path, data in files.items():
            if config_kind(path) == "rabbitmq":
                messages.bindings.extend(rabbit_bindings(data))
        uses, gaps = uses_of(messages, config)
        result.uses += [*uses, *schedules(repo, java)]
        result.gaps += gaps
        return result


def _verb(java: JavaCode, file: str, node: Node) -> str:
    """`HttpMethod.POST`, or `POST` through a static import."""
    holder, _, name = text(node).rpartition(".")
    return name if holder.rpartition(".")[2] in ("", "HttpMethod") and name.isupper() and name.lower() in VERBS else ""


def _template_call(java: JavaCode, repo: str, file: str, call: Node) -> Call | Gap | None:
    name, holder, given = label(call), child(call, "object"), args(call)
    if name not in _TEMPLATE or holder is None or not given:
        return None
    spot = java.spot(repo, file, call, child(call, "name"))
    if not java.kind(file, holder, (REST_TEMPLATE,)):
        if name not in _TELLING or java.kind(file, holder, _OTHER_TEMPLATES):
            return None
        return Gap("call", "unknown_client", repo, file, spot.line, _TEMPLATE[name], "", "", line_end=spot.line_end,
                   function=spot.function, function_lines=spot.function_lines)
    verb = _TEMPLATE[name]
    if not verb:
        verb = _verb(java, file, given[1]) if len(given) > 1 else ""
    return finished(spot, verb, java.url(file, given[0]), java.base(file, holder, REST_TEMPLATE))


_OTHER_TEMPLATES = ("org.springframework.boot.test.web.client.TestRestTemplate",)


def _fluent_call(java: JavaCode, repo: str, file: str, call: Node) -> Call | Gap | None:
    """`client.get().uri("/x/{id}", id)`; `call` is the part that names the verb."""
    name, holder, given = label(call), child(call, "object"), args(call)
    if holder is None or not ((name in VERBS and not given) or (name == "method" and len(given) == 1)):
        return None
    kind = java.kind(file, holder, _FLUENT)
    if not kind:
        return None
    verb = name.upper() if name in VERBS else _verb(java, file, given[0])
    after = call.parent
    if after.type != "method_invocation" or label(after) != "uri" or child(after, "object") != call or not args(after):
        return finished(java.spot(repo, file, call, child(call, "name")), verb, OPAQUE)
    return finished(java.spot(repo, file, after, child(call, "name")), verb, java.url(file, args(after)[0]),
                    java.base(file, holder, kind))


def _attribute(java: JavaCode, mark: _Mark, *names: str) -> str | None:
    """Text of an annotation attribute; "" when it is not there, None when it cannot be read."""
    for key, values in _arguments(mark.node):
        if key in names:
            return java.literal(mark.file, values[0]) if len(values) == 1 else None
    return ""


def _declared(java: JavaCode, repo: str, file: str, node: Node) -> list[Call | Gap]:
    """The requests of a client interface: each mapped method is one call statement."""
    marks = java.marks(file, node)
    feign, exchange = marks.get("FeignClient"), marks.get("HttpExchange")
    imported = java.full(file, "FeignClient", (_FEIGN,)) if feign is not None and feign.file == file else _FEIGN
    if feign is not None and imported:
        base, front = _feign_base(java, feign)
    elif java.full(file, "HttpExchange", (_SERVICE + "HttpExchange",)) or any(
            java.full(file, n, (_SERVICE + n,)) for n in _EXCHANGE):
        feign, base, front = None, None, ()
        if exchange is not None:
            written = _attribute(java, exchange, "url", "value")
            front = placeholders(written) if written is not None else OPAQUE
    else:
        return []
    found: list[Call | Gap] = []
    served = False
    for member in named(child(node, "body")):
        if member.type != "method_declaration":
            continue
        own = java.marks(file, member)
        spot = java.spot(repo, file, member, child(member, "name"))
        for name, mark in own.items():
            if feign is not None and (name in _SHORTCUTS or name == "RequestMapping"):
                mapping = java.mapping(name, mark)
                shared = java.request_mapping(marks)
                verbs = mapping.verbs or (shared.verbs if shared else []) or [""]
                heads = (shared.paths if shared else []) or [""]
                urls = [slashed(front, placeholders(h), placeholders(t)) for h in heads for t in mapping.paths or [""]]
                if mapping.error or (shared is not None and shared.error):
                    urls = [OPAQUE]
            elif feign is None and (name in _EXCHANGE or name == "HttpExchange"):
                if not served:
                    served, base = True, _proxy_base(java, text(child(node, "name")))
                verb = _EXCHANGE.get(name) or _attribute(java, mark, "method") or ""
                written = _attribute(java, mark, "url", "value")
                verbs, urls = [verb], [slashed(front, placeholders(written) if written is not None else OPAQUE)]
            else:
                continue
            for verb in verbs:
                for url in urls:
                    found.append(finished(spot, verb, variables(url), base))
    return found


def _feign_base(java: JavaCode, mark: _Mark) -> tuple[Value, Value]:
    """(base, path put in front): `url`, or the service name the client looks up."""
    url = _attribute(java, mark, "url")
    name = _attribute(java, mark, "name", "value")
    path = _attribute(java, mark, "path")
    front = placeholders(path) if path is not None else OPAQUE
    if url is None or (not url and not name):
        return OPAQUE, front
    value = placeholders(url or name or "")
    written = literal_text(value)
    if written is not None and not written.startswith(ABSOLUTE):
        value = lit("http://" + written)
    return value, front


def _proxy_base(java: JavaCode, interface: str) -> Value | None:
    """Base of the only `createClient(X.class)` of the source, when its method names one base."""
    made = [
        (file, call) for file, root in java.roots.items() for call in invocations(root)
        if label(call) == "createClient" and [text(a) for a in args(call)] == [f"{interface}.class"]]
    if len(made) != 1:
        return OPAQUE
    file, call = made[0]
    method = around(call, ("method_declaration",))
    if method is None:
        return OPAQUE
    bases = set()
    for node in walk(method):
        if node.type == "method_invocation" and label(node) in ("create", "build") or node.type == "identifier":
            if node.type == "identifier" and node.parent.type not in ("argument_list",):
                continue
            if kind := java.kind(file, node, _FLUENT):
                bases.add(java.base(file, node, kind))
    return bases.pop() if len(bases) == 1 else OPAQUE

