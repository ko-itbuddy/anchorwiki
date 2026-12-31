"""Amazon SQS in a Spring service: who sends to a queue and who listens to it."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters.route_map.spring_clients import SpringClientReader  # noqa: E402
from gungye_wiki.domain.route_map import Binding, MapConfig, SourceConfig  # noqa: E402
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
    def test_sender_and_listener_of_two_repositories_meet(self) -> None:
        sender = read("shop", """class A {
  SqsTemplate sqs;
  void a(Object body) { sqs.send("orders", body); }
}
""", SHARED)
        listener = read("stock", """class A {
  @SqsListener("orders") void a(String m) {}
}
""", SHARED)
        self.assertEqual(queues(sender, "publishes"), {("cloud", "sqs/orders")})
        self.assertEqual(queues(listener, "consumes"), queues(sender, "publishes"))
        self.assertEqual((sender.gaps, listener.gaps), ([], []))
        self.assertEqual([u.attrs for u in listener.uses], [{"broker": "sqs", "kind": "queue"}])

    def test_without_a_binding_a_queue_belongs_to_its_repository(self) -> None:
        found = read("shop", 'class A { @SqsListener("orders") void a(String m) {} }\n')
        self.assertEqual(queues(found, "consumes"), {("shop", "sqs/orders")})
        self.assertEqual({(g.reason, g.base) for g in found.gaps}, {("unbound_base", "mq:sqs")})

    def test_another_name_is_another_queue(self) -> None:
        sender = read("shop", 'class A { SqsTemplate sqs; void a() { sqs.send("orders", 1); } }\n', SHARED)
        listener = read("stock", 'class A { @SqsListener("orders-dead") void a(String m) {} }\n', SHARED)
        self.assertEqual(queues(sender, "publishes") & queues(listener, "consumes"), set())

    def test_a_queue_and_a_topic_of_one_name_stay_apart(self) -> None:
        sender = read("shop", """class A {
  SqsTemplate sqs;
  KafkaTemplate<String, String> kafka;
  void queue() { sqs.send("orders", "v"); }
  void topic() { kafka.send("orders", "v"); }
}
""", SHARED)
        listener = read("stock", 'class A { @KafkaListener(topics = "orders") void a(String m) {} }\n', SHARED)
        self.assertEqual(uses(sender), ["publishes sqs/orders A.queue", "publishes kafka/orders A.topic"])
        self.assertEqual(queues(sender, "publishes") & queues(listener, "consumes"), {("cloud", "kafka/orders")})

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

    def test_every_way_of_sending(self) -> None:
        found = read("shop", """class A {
  static final String ORDERS = "orders";
  SqsTemplate template;
  SqsOperations operations;
  void a(Object body) { template.send(ORDERS, body); }
  void b(Object body) { template.sendAsync("mail", body); }
  void c(java.util.List<Object> all) { operations.sendMany("audit", all); }
  void d(java.util.List<Object> all) { operations.sendManyAsync("late", all); }
  void e(Object body) { template.send(to -> to.queue("paid").payload(body)); }
  void f(Object body) { template.sendAsync((to) -> to.payload(body).queue(ORDERS).delaySeconds(1)); }
  void g(Object body) {
    template.send(to -> {
      to.queue("sent");
      to.payload(body);
    });
  }
}
""")
        self.assertEqual(reasons(found), [])
        self.assertEqual(uses(found), [
            "publishes sqs/orders A.a", "publishes sqs/mail A.b", "publishes sqs/audit A.c", "publishes sqs/late A.d",
            "publishes sqs/paid A.e", "publishes sqs/orders A.f", "publishes sqs/sent A.g"])

    def test_a_send_whose_queue_is_not_certain_is_a_gap(self) -> None:
        found = read("shop", """class A {
  SqsTemplate sqs;
  Mailer mailer;
  void payload(Object body) { sqs.send(body); }
  void twice(Object body) { sqs.send(to -> to.queue("a").queue("b").payload(body)); }
  void none(Object body) { sqs.send(to -> to.payload(body)); }
  void foreign(Object body, Other other) { sqs.send(to -> to.payload(other.queue("a"))); }
  void branch(Object body, boolean late) {
    sqs.send(to -> {
      to.queue("a");
      if (late) to.delaySeconds(5);
    });
  }
  void variable(String name, Object body) { sqs.send(name, body); }
  void chosen(String name, Object body) { sqs.send(to -> to.queue(name)); }
  void other() { mailer.send("a", "b"); mailer.sendAsync("a", "b"); }
}
""")
        self.assertEqual(found.uses, [])
        self.assertEqual(reasons(found), [
            ("publishes", "A.payload", "default_destination"), ("publishes", "A.twice", "name_not_literal"),
            ("publishes", "A.none", "name_not_literal"), ("publishes", "A.foreign", "name_not_literal"),
            ("publishes", "A.branch", "name_not_literal"), ("publishes", "A.variable", "name_not_literal"),
            ("publishes", "A.chosen", "name_not_literal")])
        self.assertEqual({g.base for g in found.gaps}, {"mq:sqs"})

    def test_a_name_from_the_settings_files(self) -> None:
        found = read("shop", """class A {
  SqsTemplate sqs;
  @Value("${orders.queue}") String queue;
  void a(Object body) { sqs.send(queue, body); }
  void b(Object body) { sqs.send(to -> to.queue(queue).payload(body)); }
  @SqsListener("${orders.queue}") void c(String m) {}
}
""", application_yml="orders:\n  queue: orders\n")
        self.assertEqual(reasons(found), [])
        self.assertEqual(uses(found), [
            "publishes sqs/orders A.a", "publishes sqs/orders A.b", "consumes sqs/orders A.c"])

    def test_an_unknown_setting_is_a_gap_on_both_sides(self) -> None:
        found = read("shop", """class A {
  SqsTemplate sqs;
  @Value("${orders.queue}") String queue;
  void a(Object body) { sqs.send(queue, body); }
  @SqsListener("${QUEUE}") void b(String m) {}
}
""")
        self.assertEqual(found.uses, [])
        self.assertEqual(reasons(found), [
            ("publishes", "A.a", "setting_not_found"), ("consumes", "A.b", "setting_not_found")])

    def test_an_address_keeps_region_and_name_and_no_account(self) -> None:
        found = read("shop", f"""class A {{
  SqsTemplate sqs;
  @Value("${{orders.url}}") String url;
  @Value("${{account}}") String account;
  void a(Object body) {{ sqs.send("{URL}", body); }}
  void b(Object body) {{ sqs.send(to -> to.queue(url).payload(body)); }}
  void c(Object body) {{ sqs.send("https://sqs.us-east-1.amazonaws.com/" + account + "/orders", body); }}
  void d(Object body) {{ sqs.send("orders", body); }}
  @SqsListener("{ARN}") void e(String m) {{}}
  @SqsListener("${{orders.arn}}") void f(String m) {{}}
}}
""", application_properties=f"orders.url={URL}\norders.arn={ARN}\naccount={ACCOUNT}\n")
        self.assertEqual(reasons(found), [])
        self.assertEqual(uses(found), [
            "publishes sqs/eu-west-1/orders A.a", "publishes sqs/eu-west-1/orders A.b",
            "publishes sqs/us-east-1/orders A.c", "publishes sqs/orders A.d",
            "consumes sqs/eu-west-1/orders A.e", "consumes sqs/eu-west-1/orders A.f"])
        self.assertNotIn(ACCOUNT, repr(found))

    def test_an_address_of_another_shape_is_a_gap_and_shows_no_account(self) -> None:
        written = (f"http://localhost:4566/{ACCOUNT}/orders", f"https://queue.example.com/{ACCOUNT}/orders",
                   f"https://sqs.eu-west-1.amazonaws.com/{ACCOUNT}", f"sqs.eu-west-1.amazonaws.com/{ACCOUNT}/orders",
                   f"arn:aws:sqs:eu-west-1:{ACCOUNT}", f"arn:aws:sns:eu-west-1:{ACCOUNT}:orders",
                   f"https://[{ACCOUNT}/orders")
        methods = "".join(f'  @SqsListener("{name}") void a{i}(String m) {{}}\n' for i, name in enumerate(written))
        found = read("shop", "class A {\n" + methods + "}\n")
        self.assertEqual(found.uses, [])
        self.assertEqual([why for _, _, why in reasons(found)], ["name_not_literal"] * len(written))
        self.assertNotIn(ACCOUNT, repr(found))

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
