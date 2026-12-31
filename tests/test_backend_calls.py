"""Calls and messages between programs: what is certain is read, every trap stays a gap."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from gungye_wiki.adapters.lsp.pool import LocalServers  # noqa: E402
from gungye_wiki.adapters.route_map.backend import Spot  # noqa: E402
from gungye_wiki.adapters.route_map.messages import Message, MessageRead, QueueBinding, topic_matches, uses_of  # noqa: E402
from gungye_wiki.adapters.route_map.php_clients import PhpClientReader  # noqa: E402
from gungye_wiki.adapters.route_map.python_clients import PythonClientReader  # noqa: E402
from gungye_wiki.adapters.route_map.spring_clients import SpringClientReader  # noqa: E402
from gungye_wiki.domain.node_id import new_id  # noqa: E402
from gungye_wiki.domain.route_map import Binding, MapConfig, Route, SourceConfig, join, show_path  # noqa: E402
from scripts import add_source  # noqa: E402
from test_map_kb import KbCase, run  # noqa: E402
from test_map_write import commit, git  # noqa: E402
from tests import sourced  # noqa: E402
from tests.test_lsp import HAS_PARSERS, NEEDS_JAVA, _ready  # noqa: E402

NEEDS_PARSERS = unittest.skipUnless(HAS_PARSERS, "parsers missing")
IMPORTS = """package shop;
import org.springframework.beans.factory.annotation.*;
import org.springframework.boot.web.client.RestTemplateBuilder;
import org.springframework.context.annotation.Bean;
import org.springframework.http.HttpMethod;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestTemplate;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.util.UriComponentsBuilder;
"""


def requests(read) -> list[str]:
    return [f"{c.verb} {c.base} {show_path(c.path)} {c.function}" for c in read.calls]


def java(body: str, imports: str = IMPORTS, **more: str) -> dict[str, str]:
    return {"src/main/java/shop/A.java": imports + body, **{f"src/main/java/shop/{k}.java": v for k, v in more.items()}}


@NEEDS_PARSERS
class TestSpringClients(unittest.TestCase):
    def read(self, files: dict[str, str]):
        return SpringClientReader().read("shop", files, MapConfig())

    def test_rest_template(self) -> None:
        read = self.read(java("""class A {
  private static final String ONE = "/orders/{id}";
  private final RestTemplate rest = new RestTemplate();
  @Value("${orders.url}") private String url;
  private final String stock;
  A(@Value("${stock.base-url:http://localhost}") String stock) { this.stock = stock; }
  void a(long id) {
    rest.getForObject(url + ONE, String.class, id);
    rest.postForEntity("http://orders/api/orders", null, String.class);
    rest.exchange(String.format("%s/items/%d", stock, id), HttpMethod.DELETE, null, Void.class);
    String full = UriComponentsBuilder.fromHttpUrl(url).path("/orders").queryParam("q", id).toUriString();
    rest.getForEntity(full, String.class);
  }
}
"""))
        self.assertEqual(requests(read), [
            "GET orders.url /orders/{} A.a", "POST http://orders /api/orders A.a",
            "DELETE stock.base-url /items/{} A.a", "GET orders.url /orders A.a"])
        self.assertEqual(read.gaps, [])

    def test_fluent_clients_take_the_base_of_their_bean(self) -> None:
        read = self.read(java("""class A {
  private final WebClient web;
  private final RestClient rest = RestClient.builder().baseUrl("http://stock/v2").build();
  A(WebClient web) { this.web = web; }
  void a(long id) {
    web.get().uri("/orders/{id}", id).retrieve();
    web.method(HttpMethod.PUT).uri(b -> b.path("/orders/{id}").queryParam("x", 1).build(id)).retrieve();
    rest.post().uri("/items").retrieve();
  }
}
""", Config=IMPORTS + """class Config {
  @Bean WebClient web(WebClient.Builder builder, @Value("${orders.url}") String url) {
    return builder.baseUrl(url).build();
  }
}
"""))
        self.assertEqual(requests(read), [
            "GET orders.url /orders/{} A.a", "PUT orders.url /orders/{} A.a", "POST http://stock/v2 /items A.a"])

    def test_traps_are_gaps_and_never_calls(self) -> None:
        read = self.read(java("""class A {
  RestTemplate rest;
  WebClient web;
  Cache cache;
  Map<String, String> map;
  String base;
  void set(String base) { this.base = base; }
  void again() { this.base = other(); }
  void a(String url, boolean x) {
    rest.getForObject("/orders", String.class);
    rest.getForObject(url, String.class);
    rest.getForObject(base + "/orders", String.class);
    rest.getForObject("http://" + url + "/orders", String.class);
    rest.exchange("http://orders/a", method(), null, String.class);
    web.get().uri("/orders").retrieve();
    cache.put("http://orders/a", 1);
    cache.get().uri("/orders");
    map.delete("/orders");
  }
}
""", Config=IMPORTS + """class Config {
  @Bean WebClient one() { return WebClient.create("http://one"); }
  @Bean WebClient two() { return WebClient.create("http://two"); }
}
"""))
        self.assertEqual(requests(read), [])
        self.assertEqual([g.line - IMPORTS.count("\n") for g in read.gaps], [10, 11, 12, 13, 14, 15])

    def test_a_value_that_changes_is_a_gap(self) -> None:
        read = self.read(java("""class A {
  RestTemplate rest;
  void a(boolean b) {
    String u = "http://one"; if (b) u = "http://two";
    rest.getForObject(u + "/a", String.class);
    String v = "http://one"; v += "/x";
    rest.getForObject(v, String.class);
  }
}
"""))
        self.assertEqual((read.calls, len(read.gaps)), ([], 2))

    def test_a_class_with_the_same_simple_name_is_not_the_client(self) -> None:
        own = "package shop;\nclass RestTemplate { Object put(String a, Object b) { return null; } }\n"
        body = 'class A { RestTemplate rest; void a() { rest.put("http://orders/a", 1); } }\n'
        self.assertEqual(self.read(java(body, "package shop;\n", RestTemplate=own)).calls, [])
        self.assertEqual(self.read(java(body, "package shop;\nimport org.springframework.web.client.*;\n",
                                        RestTemplate=own)).calls, [])
        self.assertEqual(len(self.read(java(body, "package shop;\nimport org.springframework.web.client.*;\n")).calls), 1)

    def test_client_interfaces(self) -> None:
        head = ("package shop;\nimport org.springframework.cloud.openfeign.FeignClient;\n"
                "import org.springframework.web.bind.annotation.*;\nimport org.springframework.web.service.annotation.*;\n")
        read = self.read(java("""@FeignClient(name = "orders", path = "/api")
interface A {
  @GetMapping("/orders/{id}") String one(@PathVariable long id);
  @RequestMapping("/orders") String any();
}
""", head, B=head + """@FeignClient(value = "stock", url = "${stock.url}/v1")
interface B { @PostMapping("items") void add(); }
""", C=IMPORTS + head.partition("\n")[2] + """@HttpExchange("/users")
interface C { @GetExchange("/{id}") String one(long id); }
class Setup {
  @Bean C users() {
    WebClient web = WebClient.builder().baseUrl("${not.a.setting}").build();
    return HttpServiceProxyFactory.builderFor(WebClientAdapter.create(web)).build().createClient(C.class);
  }
}
""", D=head + '@HttpExchange("/users")\ninterface D { @GetExchange("/x") String one(); }\n'))
        self.assertEqual(requests(read), [
            "GET http://orders /api/orders/{} A.one", "POST stock.url /v1/items B.add"])
        self.assertEqual({(g.function, g.reason) for g in read.gaps}, {
            ("A.any", "dynamic_verb"), ("C.one", "relative_path"), ("D.one", "non_literal_base")})

    def test_an_unbound_base_is_never_joined_by_its_path(self) -> None:
        calls = self.read(java('class A { void a() { new RestTemplate().delete("http://orders/orders/1"); } }\n')).calls
        routes = [Route("orders", "R.java", 1, "DELETE", ("orders", "{}"), "R.x")]
        links, gaps, _ = join(calls, routes, MapConfig())
        self.assertEqual((links, [g.reason for g in gaps]), ([], ["unbound_base"]))
        bound = MapConfig(sources={"shop": SourceConfig({"http://orders": Binding("orders")})})
        self.assertEqual(len(join(calls, routes, bound)[0]), 1)


RABBIT = """package shop;
import org.springframework.amqp.core.*;
import org.springframework.amqp.rabbit.annotation.*;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.kafka.annotation.*;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.apache.kafka.clients.producer.ProducerRecord;
"""


def uses(read) -> list[str]:
    return [f"{u.rel} {u.owner} {u.name} {u.function}" for u in read.uses]


def reasons(read) -> list[tuple[int, str]]:
    return [(g.line, g.reason) for g in read.gaps if g.reason != "unbound_base"]


@NEEDS_PARSERS
class TestSpringQueues(unittest.TestCase):
    def read(self, body: str, config: MapConfig | None = None, **settings: str):
        files = java(body, RABBIT)
        files |= {f"src/main/resources/{k.replace('__', '.').replace('_', '-')}": v for k, v in settings.items()}
        return SpringClientReader().read("shop", files, config or MapConfig())

    def test_queues_exchanges_and_topics(self) -> None:
        read = self.read("""class A {
  static final String KEY = "order.created";
  RabbitTemplate rabbit;
  KafkaTemplate<String, String> kafka;
  @Value("${app.topic}") String topic;
  void send(Object body) {
    rabbit.convertAndSend("orders", KEY, body);
    rabbit.convertAndSend("mail", body, m -> m);
    kafka.send(topic, "k", "v");
    kafka.send(new ProducerRecord<>("audit", "v"));
  }
  @RabbitListener(queues = {"${app.queue}", "mail"}) void on(String m) {}
  @KafkaListener(topics = "${app.topic}") void topic(String m) {}
  @Bean Queue created() { return new Queue("created-orders"); }
  @Bean TopicExchange orders() { return new TopicExchange("orders"); }
  @Bean Binding b() { return BindingBuilder.bind(created()).to(orders()).with("order.*"); }
  @RabbitListener(bindings = @QueueBinding(value = @org.springframework.amqp.rabbit.annotation.Queue("late"),
    exchange = @Exchange(value = "orders", type = "topic"), key = "order.late")) void late(String m) {}
}
""", application__yml="app:\n  queue: created-orders\n  topic: ${TOPIC:order-events}\n")
        self.assertEqual(reasons(read), [])
        self.assertEqual(uses(read), [
            "publishes shop rabbitmq/orders/order.created A.send", "publishes shop rabbitmq/created-orders A.send",
            "publishes shop rabbitmq/mail A.send", "publishes shop kafka/order-events A.send",
            "publishes shop kafka/audit A.send", "consumes shop rabbitmq/created-orders A.on",
            "consumes shop rabbitmq/mail A.on", "consumes shop kafka/order-events A.topic",
            "consumes shop rabbitmq/late A.late", "consumes shop rabbitmq/orders/order.late A.late"])
        self.assertEqual({g.base for g in read.gaps}, {"mq:rabbitmq", "mq:kafka"})  # no broker is bound yet

    def test_traps_are_gaps(self) -> None:
        read = self.read("""class A {
  RabbitTemplate rabbit;
  KafkaTemplate<String, String> kafka;
  Mailer mailer;
  void send(String name, Object body, Object other) {
    rabbit.convertAndSend(body);
    rabbit.convertAndSend(name, body);
    rabbit.convertAndSend("a", body, other);
    kafka.send(name, "v");
    kafka.send(record());
    mailer.send("a", "b");
  }
  @RabbitListener(queues = "${gone}") void a(String m) {}
  @RabbitListener(queues = "${two}") void b(String m) {}
  @RabbitListener(queues = "#{queue.name}") void c(String m) {}
  @KafkaListener(topicPattern = "order.*") void d(String m) {}
}
""", application__properties="two=x\n", application_prod__properties="two=y\n")
        self.assertEqual(read.uses, [])
        self.assertEqual([g.rel for g in sorted(read.gaps, key=lambda g: g.line)], ["publishes"] * 5 + ["consumes"] * 4)
        first = RABBIT.count("\n")
        self.assertEqual([(line - first, why) for line, why in reasons(read)], [
            (6, "default_destination"), (7, "name_not_literal"), (8, "exchange_not_certain"), (9, "name_not_literal"),
            (10, "name_not_literal"), (13, "setting_not_found"), (14, "setting_has_several_values"),
            (15, "name_from_expression"), (16, "name_is_a_pattern")])

    def test_a_name_from_a_private_setting_is_a_gap(self) -> None:
        read = self.read("""class A {
  @RabbitListener(queues = "${plain}") void a(String m) {}
  @RabbitListener(queues = "${mail.token}") void b(String m) {}
  @RabbitListener(queues = "${via}") void c(String m) {}
  @RabbitListener(queues = "${mail.apiKey:plumharbor3}") void d(String m) {}
  @RabbitListener(queues = "${note}") void e(String m) {}
  @RabbitListener(queues = "${order.routing-key}") void f(String m) {}
}
""", application__properties="plain=orders\norder.routing-key=paid\nmail.token=plumharbor1\nvia=${mail.token}\n"
                         "note=gh" "p_plumharbor2Plumharbor2Plumharbor2Pl\n")
        self.assertEqual(sorted(u.function for u in read.uses), ["A.a", "A.f"])
        self.assertEqual([why for _, why in reasons(read)], ["setting_is_private"] * 4)
        self.assertNotIn("plumharbor", repr(read).lower())

    def test_a_listener_with_the_same_simple_name_is_not_one(self) -> None:
        files = java('class A { @KafkaListener(topics = "a") void a() {} }\n', "package shop;\n",
                     KafkaListener="package shop;\n@interface KafkaListener { String topics(); }\n")
        self.assertEqual(SpringClientReader().read("shop", files, MapConfig()).uses, [])

    def test_sources_share_a_queue_only_through_a_binding(self) -> None:
        body = 'class A { RabbitTemplate rabbit; void a() { rabbit.convertAndSend("mail", 1); } }\n'
        files = java(body, RABBIT)
        bound = MapConfig(sources={"shop": SourceConfig({"mq:rabbitmq": Binding("post")})})
        self.assertEqual(uses(SpringClientReader().read("shop", files, MapConfig())), ["publishes shop rabbitmq/mail A.a"])
        read = SpringClientReader().read("shop", files, bound)
        self.assertEqual((uses(read), read.gaps), (["publishes post rabbitmq/mail A.a"], []))
        self.assertEqual(uses(SpringClientReader().read("mail", files, bound)), ["publishes mail rabbitmq/mail A.a"])


class TestExchanges(unittest.TestCase):
    def names(self, *bindings: tuple[str, str, str]) -> tuple[list[str], list[str]]:
        spot = Spot("shop", "A.java", 1, 1, "A.a", (1, 1))
        read = MessageRead([Message("publishes", "rabbitmq", spot, "", "x", "a.b")],
                           [QueueBinding("x", k, r, q) for k, r, q in bindings])
        found, gaps = uses_of(read, MapConfig(bindings={"mq:rabbitmq": Binding("shop")}))
        return [u.name.removeprefix("rabbitmq/") for u in found], [g.reason for g in gaps]

    def test_bindings_lead_to_queues(self) -> None:
        self.assertEqual(self.names(("direct", "a.b", "q"), ("direct", "a.c", "r")), (["x/a.b", "q"], []))
        self.assertEqual(self.names(("fanout", "", "q"), ("fanout", "", "r")), (["x/a.b", "q", "r"], []))
        self.assertEqual(self.names(("direct", "a.*", "q")), (["x/a.b"], []))
        self.assertEqual(self.names(("headers", "a.b", "q")), ([], ["exchange_not_certain"]))
        self.assertEqual(self.names(("direct", "a.b", "q"), ("topic", "#", "r")), ([], ["exchange_not_certain"]))

    def test_topic_patterns(self) -> None:
        self.assertTrue(topic_matches("a.#", "a") and topic_matches("#.c", "a.b.c"))
        self.assertFalse(topic_matches("a.*", "a") or topic_matches("a.*", "a.b.c"))


PHP = """<?php
namespace App\\Services;
use Illuminate\\Support\\Facades\\Http;
use GuzzleHttp\\Client;
use App\\Jobs\\{SendMail, Plain as Direct};
use App\\Events\\Shipped;
class A {
  const PATH = '/orders';
  private string $url;
  private $stock;
  public function __construct(private Client $http) {
    $this->url = config('services.orders.url');
    $this->stock = new Client(['base_uri' => config('services.stock.url'), 'timeout' => 2]);
  }
"""
PHP_FILES = {
    "config/services.php": "<?php return ['stock' => ['url' => env('STOCK', 'http://stock')], 'deep' => ['url' => 'http://d/v1']];",
    "app/Jobs/SendMail.php": "<?php\nnamespace App\\Jobs;\nuse Illuminate\\Contracts\\Queue\\ShouldQueue;\n"
                             "class SendMail implements ShouldQueue {\n  public function handle() {}\n}\n",
    "app/Jobs/Plain.php": "<?php\nnamespace App\\Jobs;\nclass Plain { public function handle() {} }\n",
    "app/Events/Shipped.php": "<?php\nnamespace App\\Events;\nclass Shipped {}\n",
}


@NEEDS_PARSERS
class TestPhpClients(unittest.TestCase):
    def read(self, body: str, head: str = PHP):
        read = PhpClientReader().read("shop", {**PHP_FILES, "app/Services/A.php": head + body + "}\n"}, MapConfig())
        self.assertEqual(read.unread, [])
        return read

    def test_http_facade_and_guzzle(self) -> None:
        read = self.read("""  function a($id) {
    Http::get($this->url . "/orders/{$id}");
    Http::withToken('x')->baseUrl(env('ORDERS_URL'))->post('items', []);
    Http::withUrlParameters(['id' => 1])->get('http://orders/a/{id}');
    $c = Http::acceptJson(); $c->delete($this->url . self::PATH . '/1');
    $this->stock->request('GET', '/things');
    $this->http->get('http://abs/x');
    (new Client())->putAsync(sprintf('%s/n/%d', $this->url, $id));
  }
""")
        self.assertEqual(requests(read), [
            "GET services.orders.url /orders/{} A.a", "POST ORDERS_URL /items A.a", "GET http://orders /a/{} A.a",
            "DELETE services.orders.url /orders/1 A.a", "GET services.stock.url /things A.a", "GET http://abs /x A.a",
            "PUT services.orders.url /n/{} A.a"])
        self.assertEqual(read.gaps, [])

    def test_traps_are_gaps_and_never_calls(self) -> None:
        read = self.read("""  function a($url, $v) {
    Http::get('/orders');
    Http::get($url);
    Http::orders()->get('/x');
    Http::withOptions(['base_uri' => 'http://x'])->get('/x');
    Http::pool(fn ($p) => [$p->get('http://x/a')]);
    $this->http->get('/x');
    $x = new Client(); $x = $v; $x->get('http://abs/x');
    (new Client(['base_uri' => config('services.deep.url')]))->get('/x');
    (new Client(['base_uri' => config('services.unknown.url')]))->get('/x');
    $v->get('/x');
    $v->delete('orders');
  }
""")
        self.assertEqual(requests(read), [])
        first = PHP.count("\n")
        self.assertEqual(sorted({line - first for line, _ in reasons(read)}), [2, 3, 4, 5, 6, 7, 8, 9, 10])

    def test_a_value_that_changes_is_a_gap(self) -> None:
        read = self.read("""  function a($b) {
    $u = 'http://one'; if ($b) { $u = 'http://two'; }
    Http::get($u . '/a');
    $w = 'http://one'; $w .= '/x';
    Http::get($w);
    foreach ($b as $z) { Http::get($z); }
    Http::get($never . '/a');
  }
""")
        self.assertEqual((read.calls, len(read.gaps)), ([], 4))

    def test_another_class_named_http_or_client(self) -> None:
        head = "<?php\nnamespace App\\Services;\nuse App\\Http;\nclass A {\n"
        read = self.read("  function a() { Http::get('http://x/a'); (new Client())->get('http://x/a'); }\n", head)
        self.assertEqual((read.calls, read.gaps), ([], []))

    def test_jobs_but_not_events_or_direct_calls(self) -> None:
        read = self.read("""  function a($v) {
    SendMail::dispatch(1)->onQueue('m');
    dispatch(new SendMail());
    Shipped::dispatch();
    Direct::dispatch();
    dispatch($v);
  }
""")
        self.assertEqual(uses(read), [
            "consumes shop laravel/App\\Jobs\\SendMail SendMail.handle", "publishes shop laravel/App\\Jobs\\SendMail A.a",
            "publishes shop laravel/App\\Jobs\\SendMail A.a"])
        self.assertEqual([why for _, why in reasons(read)], ["job_not_certain"])


CHANGING = """import requests
BASE = "http://one"
def f(b):
    global BASE
    BASE = b
def g(b, u="http://one"):
    requests.get(BASE + "/a")
    requests.get(u + "/a")
    v = "http://one"
    v += "/x"
    requests.get(v)
"""
PYTHON = """import os, httpx, requests as rq
from requests import post
from urllib.parse import urljoin
from .conf import ORDERS, STOCK
from django.conf import settings
URL = os.environ["ORDERS_URL"]
"""


class TestPythonClients(unittest.TestCase):
    def read(self, body: str):
        return PythonClientReader().read("shop", {
            "app/a.py": PYTHON + body, "app/__init__.py": "",
            "app/conf.py": 'import os\nORDERS = "http://orders"\nSTOCK = os.getenv("STOCK_URL", "x")\n'}, MapConfig())

    def test_requests_and_httpx(self) -> None:
        read = self.read("""def a(id):
    rq.get(f"{URL}/orders/{id}")
    post(ORDERS + "/x")
    rq.request("PUT", "http://h/a/%s" % id)
    rq.delete(settings.ORDERS_URL + "/y")
    with httpx.Client(base_url=STOCK) as c:
        c.get("items")
    post(urljoin("http://h/a/b", "/c"))
class K:
    def __init__(self):
        self.c = httpx.AsyncClient(base_url="http://k/v1")
        self.s = rq.Session()
    async def go(self, id):
        await self.c.post("/n/{}".format(id))
        self.s.get(url="http://z/q?x=1")
""")
        self.assertEqual(requests(read), [
            "GET ORDERS_URL /orders/{} a", "POST http://orders /x a", "PUT http://h /a/{} a",
            "DELETE django.conf.settings.ORDERS_URL /y a", "GET STOCK_URL /items a", "POST http://h /c a",
            "POST http://k/v1 /n/{} K.go", "GET http://z /q K.go"])
        self.assertEqual(read.gaps, [])

    def test_a_value_that_changes_is_a_gap(self) -> None:
        read = PythonClientReader().read("shop", {"a.py": CHANGING}, MapConfig())
        self.assertEqual((read.calls, [g.line for g in read.gaps]), ([], [7, 8, 11]))

    def test_traps_are_gaps_and_never_calls(self) -> None:
        read = self.read("""def a(url, client, requests, c: httpx.Client):
    rq.get(url)
    rq.get("/orders")
    rq.request(url, "http://h/a")
    post(urljoin(URL, "x"))
    two = "http://one"; two = "http://two"
    rq.get(two + "/a")
    rq.get(f"http://{url}/a")
    c.get("/x")
    client.get("http://h/a")
    requests.get("http://h/b")
""")
        self.assertEqual(requests(read), [])
        self.assertEqual([line - PYTHON.count("\n") for line, _ in reasons(read)], [2, 3, 4, 5, 7, 8, 9])


SENDER = """class Sender {
  private final RestTemplate rest = new RestTemplate();
  RabbitTemplate rabbit;
  @Value("${orders.url}") String url;
  void ask(long id) { rest.getForObject(url + "/orders/{id}", String.class, id); }
  void send(Object body) { rabbit.convertAndSend("mail", body); }
}
"""


@NEEDS_PARSERS
class TestStored(KbCase):
    def bound(self, client: str, base: str, server: str, prefix: str = "") -> None:
        attrs = {"client": client, "base": base, "server": server, "prefix": prefix}
        gap = next(g["id"] for g in self.gaps("base-unbound") if g["base"] == base and g["at"].startswith(client + ":"))
        done = self.record("node", {
            "id": new_id("binding", client, base), "type": "binding", "label": base, "summary": "",
            "attrs_json": json.dumps(attrs)}, gap, *sourced.of_gap(self.kb, gap))
        self.assertEqual(done[0], 0, done)

    def test_an_unknown_queue_is_a_gap_of_messages(self) -> None:
        sender = SENDER.replace('"mail"', "name()")
        (self.root / "sender").mkdir()
        git(self.root / "sender", "init", "-b", "main")
        commit(self.root / "sender", {"src/main/java/shop/Sender.java": IMPORTS + RABBIT.partition("\n")[2] + sender})
        run(add_source.main, "sender", "../sender", "--kb", str(self.kb), "--kind", "code", "--branch", "main")
        self.map()
        self.assertEqual([(g["kind"], g["rel"]) for g in self.gaps("queue-dynamic")], [("message", "publishes")])
        self.assertEqual(self.edges("publishes"), {})

    def test_servers_meet_only_through_bindings(self) -> None:
        listener = 'class Listener {\n  @RabbitListener(queues = "mail") void on(String m) {}\n}\n'
        for name, body in (("sender", SENDER), ("post", listener)):
            (self.root / name).mkdir()
            git(self.root / name, "init", "-b", "main")
            commit(self.root / name, {f"src/main/java/shop/{body.split()[1]}.java":
                                      IMPORTS + RABBIT.partition("\n")[2] + body})
            done = run(add_source.main, name, f"../{name}", "--kb", str(self.kb), "--kind", "code", "--branch", "main")
            self.assertEqual(done[0], 0, done)
        self.map()
        at = "fn.sender/src/main/java/shop/Sender.java::Sender."
        on = "fn.post/src/main/java/shop/Listener.java::Listener.on(String)"
        self.assertEqual(self.edges("requests"), {})
        self.assertEqual({d for _, d in self.edges("publishes")} & {d for _, d in self.edges("consumes")}, set())

        self.bound("sender", "orders.url", "api", "/v1")
        self.bound("sender", "mq:rabbitmq", "post")
        self.map()
        self.assertEqual(set(self.edges("requests")), {(at + "ask(long)", "route.api/GET /v1/orders/{}")})
        ((sent, queue),) = self.edges("publishes")
        self.assertEqual((sent, set(self.edges("consumes"))), (at + "send(Object)", {(on, queue)}))


class TestRealServers(unittest.TestCase):
    def asked(self, reader, files: dict[str, str]):
        servers = LocalServers()
        servers._framework = lambda source, files: None
        self.addCleanup(servers.close)
        read = reader(servers).read("shop", files, MapConfig())
        self.assertEqual({(u.state, u.reason) for u in servers.uses()}, {("used", "")})
        return read

    @NEEDS_JAVA
    def test_constants_and_clients_of_other_files(self) -> None:
        read = self.asked(SpringClientReader, java("""class A extends Base {
  void a(long id) { rest.getForObject(Paths.ORDERS + "/{id}", String.class, id); }
}
""", Base=IMPORTS + "class Base { protected final RestTemplate rest = new RestTemplate(); }\n",
            Paths='package shop;\nclass Paths { static final String ORDERS = "http://orders/api"; }\n'))
        self.assertEqual(requests(read), ["GET http://orders /api/{} A.a"])

    @unittest.skipUnless(_ready("php"), "PHP language server or parsers missing")
    def test_php_members_of_a_parent(self) -> None:
        read = self.asked(PhpClientReader, {**PHP_FILES, "app/Services/Base.php": (
            "<?php\nnamespace App\\Services;\nuse GuzzleHttp\\Client;\nabstract class Base {\n  const ROOT = '/v2';\n"
            "  protected $url = 'http://orders';\n}\n"),
            "app/Services/A.php": (
            "<?php\nnamespace App\\Services;\nuse Illuminate\\Support\\Facades\\Http;\nclass A extends Base {\n"
            "  function a($x) {\n    Http::get($this->url . self::ROOT . '/a');\n    Http::get($x->url . '/a');\n  }\n}\n")})
        self.assertEqual(requests(read), ["GET http://orders /v2/a A.a"])
        self.assertEqual([line for line, _ in reasons(read)], [7])

    @unittest.skipUnless(_ready("python"), "Python language server or parsers missing")
    def test_python_members_of_a_parent(self) -> None:
        read = self.asked(PythonClientReader, {
            "app/__init__.py": "", "app/base.py": (
                "import httpx\n\n\nclass Base:\n    root = '/v2'\n\n    def __init__(self):\n"
                "        self.http = httpx.Client(base_url='http://orders')\n\n\nclass Other:\n    gone = 'http://no'\n"),
            "app/a.py": (
                "import httpx\nfrom app.base import Base\n\n\nclass A(Base):\n    def a(self):\n"
                "        self.http.get(self.root + '/a')\n        httpx.get(self.gone + '/a')\n")})
        self.assertEqual(requests(read), ["GET http://orders /v2/a A.a"])
        self.assertEqual([line for line, _ in reasons(read)], [8])


if __name__ == "__main__":
    unittest.main()
