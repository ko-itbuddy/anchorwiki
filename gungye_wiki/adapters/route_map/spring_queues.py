"""RabbitMQ, Kafka and Amazon SQS in a Spring service: who sends, who listens, and how queues are bound."""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from gungye_wiki.adapters.route_map.backend import Spot, settings_in
from gungye_wiki.adapters.route_map.java_code import JavaCode, args, invocations, label
from gungye_wiki.adapters.route_map.messages import (
    CONSUMES,
    KAFKA,
    PUBLISHES,
    RABBITMQ,
    SQS,
    Message,
    MessageRead,
    QueueBinding,
    message_gap,
)
from gungye_wiki.adapters.route_map.spring_routes import _annotation_nodes, _arguments, _simple
from gungye_wiki.adapters.route_map.spring_settings import ends_private, same_key, settings_place
from gungye_wiki.adapters.route_map.syntax import Node, lines, named, text, walk, required
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_values import Value
from gungye_wiki.adapters.route_map.yaml_tree import Entry, YamlUnread, parse_yaml
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.redaction import find_values
from gungye_wiki.domain.signs import is_word

READS = {"java": (
    "org.springframework.amqp", "org.springframework.kafka", "io.awspring.cloud.sqs", "org.apache.kafka.clients.producer")}  # the libraries it reads, as adapters/libraries/known.toml names them

_AMQP = "org.springframework.amqp."
_RABBIT = (_AMQP + "rabbit.core.RabbitTemplate", _AMQP + "core.AmqpTemplate", _AMQP + "rabbit.core.RabbitOperations",
           _AMQP + "rabbit.core.RabbitMessagingTemplate")
_KAFKA = ("org.springframework.kafka.core.KafkaTemplate", "org.springframework.kafka.core.KafkaOperations",
          "org.apache.kafka.clients.producer.KafkaProducer", "org.apache.kafka.clients.producer.Producer")
_RECORD = "org.apache.kafka.clients.producer.ProducerRecord"
_LISTENERS = {_AMQP + "rabbit.annotation.RabbitListener": RABBITMQ, "org.springframework.kafka.annotation.KafkaListener": KAFKA,
              "io.awspring.cloud.sqs.annotation.SqsListener": SQS}
_HANDLERS = {RABBITMQ: "RabbitHandler", KAFKA: "KafkaHandler", SQS: "SqsHandler"}  # of a listening class
_NAMED_BY = {RABBITMQ: ("queues",), KAFKA: ("topics",), SQS: ("value", "queueNames")}  # attributes of a listener
_QUEUE = _AMQP + "core.Queue"
_EXCHANGES = {_AMQP + f"core.{k.capitalize()}Exchange": k for k in ("direct", "topic", "fanout", "headers")}
_SENDS = ("convertAndSend", "send", "convertSendAndReceive", "convertSendAndReceiveAsType", "sendAndReceive")
_SQS = ("io.awspring.cloud.sqs.operations.SqsTemplate", "io.awspring.cloud.sqs.operations.SqsOperations")
_SENDERS = {**dict.fromkeys(_RABBIT, RABBITMQ), **dict.fromkeys(_KAFKA, KAFKA), **dict.fromkeys(_SQS, SQS)}
_SENDING = {RABBITMQ: (*_SENDS, "sendDefault"), KAFKA: (*_SENDS, "sendDefault"),  # methods of a sender
            SQS: ("send", "sendAsync", "sendMany", "sendManyAsync")}
_SEND_NAMES = frozenset(name for names in _SENDING.values() for name in names)
_BRANCHES = ("if_statement", "switch_expression", "switch_statement", "for_statement", "enhanced_for_statement",
             "while_statement", "do_statement", "try_statement", "try_with_resources_statement")


class _Unsure(Exception):
    pass


def _queue_name(written: str) -> str:
    """The name of an SQS queue as the map keeps it.

    A URL `https://sqs.<region>.amazonaws.com/<account>/<name>` and an ARN
    `arn:aws:sqs:<region>:<account>:<name>` give `<region>/<name>`; the account number is dropped.
    Anything else is a bare name. A bare name joins only a bare name, since it names no region.
    A text with `/` or `:` in any other shape is not taken over: it may hold an account number."""
    if "/" not in written and ":" not in written:
        return written
    arn = written.split(":")
    if len(arn) == 6 and arn[:3] == ["arn", "aws", "sqs"] and arn[3] and arn[4] and arn[5] and "/" not in written:
        return f"{arn[3]}/{arn[5]}"
    try:
        url = urlsplit(written)
    except ValueError:
        raise _Unsure("name_not_literal") from None
    service, _, host = url.netloc.lower().partition(".")
    region, path = host.removesuffix(".amazonaws.com"), url.path.split("/")
    if url.scheme != "https" or service != "sqs" or region == host or not is_word(region, "-") or len(path) != 3 or not path[1] or not path[2]:
        raise _Unsure("name_not_literal")
    return f"{region}/{path[2]}"


@dataclass
class _Settings:
    """Values of the settings files of one module; a key with two values has none."""

    values: dict[str, set[str | None]] = field(default_factory=dict)  # None = there, but not readable
    unread: bool = False  # a file is not valid: it may set anything

    def add(self, key: str, value: str | None) -> None:
        self.values.setdefault(same_key(key), set()).add(value)

    def text(self, written: str, depth: int = 0) -> str:
        """`written` with its `${..}` filled in from the settings files."""
        if depth > 10 or "#{" in written:
            raise _Unsure("name_from_expression")

        def one(name: str, default: str | None) -> str:
            found = self.values.get(same_key(name), set())
            if self.unread or None in found:
                raise _Unsure("setting_not_certain")
            if len(found) > 1:
                raise _Unsure("setting_has_several_values")
            value = next(iter(found)) if found else default
            if value is None:
                raise _Unsure("setting_not_found")
            if ends_private(same_key(name)) or find_values(f"{name.strip()}: {value}") or find_values(value):
                raise _Unsure("setting_is_private")
            return self.text(value, depth + 1) if found else value

        filled, at = "", 0
        for start, end, name, default in settings_in(written):
            filled += written[at:start] + one(name, default)
            at = end
        filled += written[at:]
        if "${" in filled:
            raise _Unsure("name_from_expression")
        return filled


def _read_settings(settings: _Settings, name: str, source: str) -> None:
    if name.endswith(".properties"):
        for raw in source.splitlines():
            key, sep, value = raw.partition("=")
            if sep and not key.lstrip().startswith(("#", "!")):
                settings.add(key, value.strip())
        return

    def walk_entry(entry: Entry, path: str) -> None:
        if path and not entry.children:
            settings.add(path, entry.value if entry.plain else None)
        for key, inner in entry.children.items():
            walk_entry(inner, f"{path}.{key}" if path else key)

    try:
        for document in parse_yaml(source):
            walk_entry(document, "")
    except YamlUnread:
        settings.unread = True


def _module(path: str) -> str:
    return path[: path.index("src/")] if "src/" in path else posixpath.dirname(path)


def is_settings(path: str) -> bool:
    return settings_place(path, ("application", "bootstrap")) is not None


class SpringQueues:
    """Reads the messages of a parsed source; `result` holds what was found."""

    def __init__(self, repo: str, java: JavaCode, files: dict[str, str]) -> None:
        self.repo, self.java, self.result = repo, java, MessageRead()
        self.settings: dict[str, _Settings] = {}
        for name, source in one_by_one(sorted(files.items())):
            if is_settings(name):
                _read_settings(self.settings.setdefault(_module(name), _Settings()), name, source)
        for name, root in self.java.roots.items():
            for call in invocations(root):
                self._publish(name, call)
                self._bound(name, call)
            for node in walk(root):
                if node.type in ("class_declaration", "method_declaration"):
                    self._listen(name, node)

    # ---- names -------------------------------------------------------------

    def _filled(self, file: str, value: Value) -> str:
        """The text of a value; settings are looked up in the module's settings files."""
        found = ""
        settings = self.settings.get(_module(file), _Settings())
        for part in value:
            if part[0] in ("lit", "base"):
                found += part[1]
            elif part[0] == "name":
                found += settings.text("${" + part[1] + "}")
            else:
                raise _Unsure("name_not_literal")
        if not found:
            raise _Unsure("name_not_literal")
        return found

    def _text(self, file: str, node: Node) -> str:
        return self._filled(file, self.java.value(file, node))

    def _marked(self, file: str, node: Node) -> str:
        """A name in an annotation, where `${key}` is written in the text itself."""
        written = self.java.literal(file, node)
        if written is None:
            raise _Unsure("name_not_literal")
        return self.settings.get(_module(file), _Settings()).text(written)

    # ---- publishers --------------------------------------------------------

    def _publish(self, file: str, call: Node) -> None:
        name, holder, given = label(call), child(call, "object"), args(call)
        if holder is None or name not in _SEND_NAMES:
            return
        broker = _SENDERS.get(self.java.kind(file, holder, _SENDERS))
        if broker is None or name not in _SENDING[broker]:
            return
        spot = self.java.spot(self.repo, file, call, child(call, "name"))
        send = {RABBITMQ: self._to_exchange, KAFKA: self._to_topic, SQS: self._to_queue}[broker]
        try:
            send(file, spot, name, given)
        except _Unsure as reason:
            self.result.gaps.append(message_gap(PUBLISHES, broker, spot, str(reason)))

    def _to_exchange(self, file: str, spot: Spot, _name: str, given: list[Node]) -> None:
        if len(given) < 2:
            raise _Unsure("default_destination")
        exchange, key = "", given[0]
        if len(given) >= 3:
            # (key, body, what to do with the message) or (exchange, key, body, ..)
            middle = self.java.value(file, given[1])
            if len(given) == 3 and not all(p[0] in ("lit", "base", "name") for p in middle):
                if given[2].type != "lambda_expression":
                    raise _Unsure("exchange_not_certain")
            else:
                key = given[1]
                first = self.java.value(file, given[0])
                exchange = "" if first in ((), (("lit", ""),)) else self._filled(file, first)
        routing = self.java.value(file, key)
        routing_key = "" if exchange and routing in ((), (("lit", ""),)) else self._filled(file, routing)
        if exchange:
            self._add(PUBLISHES, RABBITMQ, spot, exchange=exchange, routing_key=routing_key)
        else:
            self._add(PUBLISHES, RABBITMQ, spot, routing_key)  # the default exchange: the key is the queue

    def _to_topic(self, file: str, spot: Spot, name: str, given: list[Node]) -> None:
        if name != "send" or not given:
            raise _Unsure("default_destination")
        topic = given[0]
        if len(given) == 1 or topic.type == "object_creation_expression":
            if topic.type != "object_creation_expression" or not args(topic) or not self.java.full(
                    file, text(child(topic, "type")), (_RECORD,)):
                raise _Unsure("name_not_literal")
            topic = args(topic)[0]
        self._add(PUBLISHES, KAFKA, spot, self._text(file, topic))

    def _to_queue(self, file: str, spot: Spot, _name: str, given: list[Node]) -> None:
        """`send(queue, payload)`, or `send(to -> to.queue(queue).payload(..))`."""
        if len(given) == 1 and given[0].type == "lambda_expression":
            queue = self._chosen(given[0])
        elif len(given) >= 2:
            queue = given[0]
        else:
            raise _Unsure("default_destination")
        self._add(PUBLISHES, SQS, spot, _queue_name(self._text(file, queue)))

    def _chosen(self, options: Node) -> Node:
        """What the one `.queue(..)` on the lambda's own parameter is given; a block must run straight through."""
        given, body = required(options, "parameters"), required(options, "body")
        if given.type != "identifier":
            given = named(given)[0]
            given = child(given, "name") or given
        own, found = text(given), []
        for node in walk(body):
            if body.type == "block" and node.type in _BRANCHES:
                raise _Unsure("name_not_literal")
            if node.type != "method_invocation" or label(node) != "queue":
                continue
            root = child(node, "object")
            while root is not None and root.type == "method_invocation":
                root = child(root, "object")
            if root is not None and text(root) == own:
                found.append(args(node))
        if len(found) != 1 or len(found[0]) != 1:
            raise _Unsure("name_not_literal")
        return found[0][0]

    def _add(self, role: str, broker: str, spot: Spot, name: str = "", exchange: str = "", routing_key: str = "") -> None:
        self.result.add(Message(role, broker, spot, name, exchange, routing_key))

    # ---- consumers ---------------------------------------------------------

    def _listen(self, file: str, node: Node) -> None:
        for mark in _annotation_nodes(node):
            broker = _LISTENERS.get(self.java.full(file, text(child(mark, "name")), _LISTENERS))
            if broker is None:
                continue
            handlers = [node]
            if node.type == "class_declaration":
                handlers = [m for m in named(child(node, "body")) if m.type == "method_declaration"
                            and any(_simple(a) == _HANDLERS[broker] for a in _annotation_nodes(m))]
            first, last = lines(mark)
            for handler in handlers:
                around = self.java.spot(self.repo, file, handler)
                spot = Spot(self.repo, file, first, last, around.function, around.function_lines)
                try:
                    names = self._listened(file, mark, broker)
                    if not names:
                        raise _Unsure("name_not_literal")
                    for name in names:
                        self._add(CONSUMES, broker, spot, name)
                except _Unsure as reason:
                    self.result.gaps.append(message_gap(CONSUMES, broker, spot, str(reason)))

    def _listened(self, file: str, mark: Node, broker: str) -> list[str]:
        found: list[str] = []
        for key, values in _arguments(mark):
            if key in _NAMED_BY[broker]:
                found += [self._marked(file, v) for v in values]
            elif key in ("queuesToDeclare", "topicPartitions"):
                found += [self._inner(file, v, "value", "name", "topic") for v in values]
            elif key == "bindings":
                found += [self._declared_binding(file, v) for v in values]
            elif key == "topicPattern":
                raise _Unsure("name_is_a_pattern")
        return [_queue_name(name) for name in found] if broker == SQS else found

    def _inner(self, file: str, mark: Node, *names: str) -> str:
        for key, values in _arguments(mark) if mark.type == "annotation" else ():
            if key in names and len(values) == 1:
                return self._marked(file, values[0])
        raise _Unsure("name_not_literal")  # an anonymous queue

    def _declared_binding(self, file: str, mark: Node) -> str:
        """`@QueueBinding(value = @Queue("q"), exchange = @Exchange("e"), key = "k")`"""
        given = dict(_arguments(mark))
        queue = self._inner(file, given["value"][0], "value", "name") if "value" in given else ""
        if not queue or "exchange" not in given:
            raise _Unsure("name_not_literal")
        exchange = given["exchange"][0]
        kind = "direct"
        for key, values in _arguments(exchange):
            if key == "type":
                written = text(values[0])
                kind = (self.java.literal(file, values[0]) or written.rsplit(".", 1)[-1]).lower()
        name = self._inner(file, exchange, "value", "name")
        keys = [self._marked(file, v) for v in given.get("key", [])] or [""]
        for key in keys:
            self._bind(name, kind, key, queue)
        return queue

    # ---- bindings ----------------------------------------------------------

    def _bind(self, exchange: str, kind: str, key: str, queue: str) -> None:
        self.result.bindings.append(QueueBinding(exchange, kind, key, queue))

    def _bound(self, file: str, call: Node) -> None:
        """`BindingBuilder.bind(queue).to(exchange).with("key")`"""
        if label(call) != "to" or len(args(call)) != 1:
            return
        bind = child(call, "object")
        if bind is None or bind.type != "method_invocation" or label(bind) != "bind" or len(args(bind)) != 1 \
                or not self.java.full(file, text(child(bind, "object") or bind), (_AMQP + "core.BindingBuilder",)):
            return
        spot = self.java.spot(self.repo, file, call)
        try:
            _, queue = self._made(file, args(bind)[0], (_QUEUE,))
            kind, exchange = self._made(file, args(call)[0], tuple(_EXCHANGES))
            key = ""
            if _EXCHANGES[kind] != "fanout":
                after = call.parent
                if after.type != "method_invocation" or label(after) != "with" or not args(after):
                    raise _Unsure("name_not_literal")
                key = self._text(file, args(after)[0])
            self._bind(exchange, _EXCHANGES[kind], key, queue)
        except _Unsure as reason:
            self.result.gaps.append(message_gap(CONSUMES, RABBITMQ, spot, f"binding_{reason}"))

    def _made(self, file: str, node: Node, wanted: tuple[str, ...], depth: int = 0) -> tuple[str, str]:
        """(type, name) of a queue or an exchange: made here, by a bean method, or injected."""
        if depth > 10:
            raise _Unsure("name_not_literal")
        if node.type == "object_creation_expression":
            kind = self.java.full(file, text(child(node, "type")), wanted)
            if kind and args(node):
                return kind, self._text(file, args(node)[0])
        elif node.type == "method_invocation" and child(node, "object") is None:
            method = self.java.method(file, node)
            made = self.java.returned(method[1]) if method is not None else None
            if method is not None and made is not None:
                return self._made(method[0], made, wanted, depth + 1)
        elif node.type == "method_invocation":
            root = node
            while root.type == "method_invocation" and child(root, "object") is not None \
                    and required(root, "object").type == "method_invocation":
                root = child(root, "object")
            maker = text(child(root, "object")) if root.type == "method_invocation" and child(root, "object") else ""
            if label(node) == "build" and maker == "QueueBuilder" and wanted == (_QUEUE,) and args(root):
                return _QUEUE, self._text(file, args(root)[0])
            kind = _AMQP + f"core.{label(root).removesuffix('Exchange').capitalize()}Exchange"
            if label(node) == "build" and maker == "ExchangeBuilder" and kind in wanted and args(root):
                return kind, self._text(file, args(root)[0])
        elif node.type == "identifier" and (found := self.java.variable(file, node)) is not None:
            where, declared = found
            value = child(declared, "value") if declared.type == "variable_declarator" else None
            if value is not None:
                return self._made(where, value, wanted, depth + 1)
            written = self.java._type_node(declared)
            kind = self.java.full(where, text(written), wanted) if written is not None else ""
            bean = self.java.bean(where, declared, kind) if kind else None
            made = self.java.returned(bean[1]) if bean is not None else None
            if bean is not None and made is not None:
                return self._made(bean[0], made, wanted, depth + 1)
        raise _Unsure("name_not_literal")

