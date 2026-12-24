"""Amazon SQS in a Spring service: who sends to a queue and who listens to it."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.route_map.spring_clients import SpringClientReader  # noqa: E402
from kagkit.domain.route_map import Binding, MapConfig, SourceConfig  # noqa: E402
from tests.test_lsp import HAS_PARSERS  # noqa: E402

IMPORTS = """package shop;
import io.awspring.cloud.sqs.annotation.*;
import io.awspring.cloud.sqs.operations.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.kafka.core.KafkaTemplate;
"""
ACCOUNT = "123456789012"
URL = f"https://sqs.eu-west-1.amazonaws.com/{ACCOUNT}/orders"
ARN = f"arn:aws:sqs:eu-west-1:{ACCOUNT}:orders"
SHARED = MapConfig(bindings={"mq:sqs": Binding("cloud"), "mq:kafka": Binding("cloud")})


def read(repo: str, body: str, config: MapConfig | None = None, **settings: str):
    files = {"src/main/java/shop/A.java": IMPORTS + body}
    files |= {f"src/main/resources/{name.replace('_', '.')}": text for name, text in settings.items()}
    return SpringClientReader().read(repo, files, config or MapConfig())


def uses(found) -> list[str]:
    return [f"{u.rel} {u.name} {u.function}" for u in found.uses]


def reasons(found) -> list[tuple[str, str, str]]:
    return [(g.rel, g.function, g.reason) for g in found.gaps if g.reason != "unbound_base"]


def queues(found, rel: str) -> set[tuple[str, str]]:
    return {(u.owner, u.name) for u in found.uses if u.rel == rel}


@unittest.skipUnless(HAS_PARSERS, "parsers missing")
class TestSpringSqs(unittest.TestCase):
    def test_without_a_binding_a_queue_belongs_to_its_repository(self) -> None:
        found = read("shop", 'class A { @SqsListener("orders") void a(String m) {} }\n')
        self.assertEqual(queues(found, "consumes"), {("shop", "sqs/orders")})
        self.assertEqual({(g.reason, g.base) for g in found.gaps}, {("unbound_base", "mq:sqs")})

    def test_listeners_name_one_queue_or_many(self) -> None:
        found = read("shop", """class A {
  static final String ORDERS = "orders";
  @SqsListener(ORDERS) void a(String m) {}
  @SqsListener({"mail", "audit"}) void b(String m) {}
  @SqsListener(value = "late") void c(String m) {}
  @SqsListener(queueNames = {"paid", "sent"}, maxConcurrentMessages = "5") void d(String m) {}
  @io.awspring.cloud.sqs.annotation.SqsListener(queueNames = "full") void e(String m) {}
}
""")
        self.assertEqual(reasons(found), [])
        self.assertEqual(uses(found), [
            "consumes sqs/orders A.a", "consumes sqs/mail A.b", "consumes sqs/audit A.b", "consumes sqs/late A.c",
            "consumes sqs/paid A.d", "consumes sqs/sent A.d", "consumes sqs/full A.e"])

    def test_the_handlers_of_a_listening_class(self) -> None:
        found = read("shop", """@SqsListener("orders")
class A {
  @SqsHandler void text(String m) {}
  @SqsHandler void number(Integer m) {}
  void other(String m) {}
}
""")
        self.assertEqual(uses(found), ["consumes sqs/orders A.text", "consumes sqs/orders A.number"])

    def test_an_annotation_of_the_same_simple_name_is_not_one(self) -> None:
        files = {"src/main/java/shop/A.java": 'package shop;\nclass A { @SqsListener("a") void a() {} }\n',
                 "src/main/java/shop/SqsListener.java": "package shop;\n@interface SqsListener { String value(); }\n"}
        self.assertEqual(SpringClientReader().read("shop", files, MapConfig()).uses, [])

    def test_the_settings_of_a_source_bind_its_queues(self) -> None:
        bound = MapConfig(sources={"shop": SourceConfig({"mq:sqs": Binding("cloud")})})
        body = 'class A { @SqsListener("orders") void a(String m) {} }\n'
        self.assertEqual(queues(read("shop", body, bound), "consumes"), {("cloud", "sqs/orders")})
        self.assertEqual(queues(read("stock", body, bound), "consumes"), {("stock", "sqs/orders")})


if __name__ == "__main__":
    unittest.main()
