"""Messages of one source, and the queues of the map they stand for.

Sources meet at a queue only when a binding `mq:<broker>` gives them the same owner; without
one, a queue belongs to the source that names it. A publisher that names a RabbitMQ exchange
reaches the queues its own source binds, and the pair of exchange and routing key, where a
consumer in another source with exactly that binding meets it. A queue or topic meets only one
of the same broker and the same name.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from kagkit.adapters.route_map.backend import Spot
from kagkit.domain.route_map import Gap, MapConfig, Use

PUBLISHES, CONSUMES = "publishes", "consumes"
RABBITMQ, KAFKA, SQS, LARAVEL = "rabbitmq", "kafka", "sqs", "laravel"
_KINDS = {RABBITMQ: "queue", KAFKA: "topic", SQS: "queue", "sns": "topic", LARAVEL: "job"}


@dataclass(frozen=True)
class Message:
    """One place that sends or receives. `name` is a queue, a topic or a job class; a RabbitMQ
    publisher that names an exchange has none."""

    role: str
    broker: str
    spot: Spot
    name: str = ""
    exchange: str = ""
    routing_key: str = ""


@dataclass(frozen=True)
class QueueBinding:
    """A queue bound to an exchange, as the source declares it."""

    exchange: str
    kind: str  # direct | topic | fanout | headers
    routing_key: str
    queue: str


@dataclass
class MessageRead:
    messages: list[Message] = field(default_factory=list)
    bindings: list[QueueBinding] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)

    def add(self, message: Message) -> None:
        if message not in self.messages:
            self.messages.append(message)


def message_gap(role: str, broker: str, spot: Spot, reason: str, detail: str = "") -> Gap:
    told = "" if reason == "unbound_base" else f"{reason}: {detail}".removesuffix(": ")
    return Gap("call", reason, spot.repo, spot.file, spot.line, detail=told, base=f"mq:{broker}",
               line_end=spot.line_end, function=spot.function, function_lines=spot.function_lines,
               rel="" if reason == "unbound_base" else role)


def topic_matches(pattern: str, key: str) -> bool:
    """RabbitMQ topic patterns: `*` is one word, `#` any number of words."""
    def match(p: Sequence[str], k: Sequence[str]) -> bool:
        if not p:
            return not k
        if p[0] == "#":
            return any(match(p[1:], k[i:]) for i in range(len(k) + 1))
        return bool(k) and p[0] in ("*", k[0]) and match(p[1:], k[1:])

    return match(pattern.split("."), key.split("."))


def _takes(binding: QueueBinding, key: str) -> bool:
    if binding.kind == "topic":
        return topic_matches(binding.routing_key, key)
    return binding.kind == "fanout" or binding.routing_key == key


def _exact(binding: QueueBinding) -> bool:
    """The binding takes one routing key and no other."""
    return binding.kind == "direct" or (binding.kind == "topic" and not {"*", "#"} & set(binding.routing_key.split(".")))


def uses_of(read: MessageRead, config: MapConfig) -> tuple[list[Use], list[Gap]]:
    """The queues of the map, and a gap for each use whose broker no binding names."""
    uses: list[Use] = []
    gaps = list(read.gaps)
    shown: set[tuple] = set()

    def use(item: Message, name: str, kind: str, owner: str) -> None:
        s = item.spot
        key = (item.role, s, owner, item.broker, name)
        if key not in shown:
            shown.add(key)
            uses.append(Use(item.role, s.repo, s.file, s.line, s.line_end, s.function, s.function_lines, "queue", owner,
                        f"{item.broker}/{name}", {"broker": item.broker, "kind": kind}))

    for item in read.messages:
        bound = config.binding(item.spot.repo, f"mq:{item.broker}")
        owner = bound.server if bound is not None else item.spot.repo
        if bound is None and item.broker != LARAVEL:  # a job class is only known in its own source
            gaps.append(message_gap(item.role, item.broker, item.spot, "unbound_base"))
        if item.exchange:
            there = [b for b in read.bindings if b.exchange == item.exchange]
            if len({b.kind for b in there}) > 1 or any(b.kind == "headers" for b in there):
                gaps.append(message_gap(item.role, item.broker, item.spot, "exchange_not_certain", item.exchange))
                continue
            use(item, f"{item.exchange}/{item.routing_key}", "routing-key", owner)
            for queue in sorted({b.queue for b in there if _takes(b, item.routing_key)}):
                use(item, queue, _KINDS[item.broker], owner)
            continue
        use(item, item.name, _KINDS[item.broker], owner)
        for binding in read.bindings if item.role == CONSUMES and item.broker == RABBITMQ else ():
            if binding.queue != item.name:
                continue
            if _exact(binding):
                use(item, f"{binding.exchange}/{binding.routing_key}", "routing-key", owner)
            elif bound is not None:
                gaps.append(message_gap(item.role, item.broker, item.spot, "binding_takes_several_keys", binding.exchange))
    return uses, gaps
