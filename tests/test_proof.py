"""What cited lines must show: the host of a base address, and whose method is called."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.domain.proof import Host, Lines, body_of, calls_constructor, chain_of, host_of, missing_none_line, missing_receiver, names_host, plain_path, receivers_of  # noqa: E402
from tests.effort import must_end  # noqa: E402


class TestHost(unittest.TestCase):
    def test_which_bases_name_a_host(self) -> None:
        for base, host in (
            ("https://api.example.org/api", Host("api.example.org", "")),
            ("https://user@API.example.org:8443", Host("api.example.org", "")),
            ("http://orders/api", Host("orders", "")),
            ("http://localhost:8080/x", Host("localhost", "8080")),
            ("https://127.0.0.1", Host("127.0.0.1", "443")),
            ("http://[::1]:9000", Host("[::1]", "9000")),
            ("mq:amqp://broker.example.org:5672", Host("broker.example.org", "")),
            ("db:mysql://db.example.org/shop", Host("db.example.org", "")),
        ):
            self.assertEqual(host_of(base), host, base)
        for base in ("API_URL", "environment.apiUrl", "/api", "db:default", "mq:kafka", "https://${HOST}/api", "http://{host}"):
            self.assertIsNone(host_of(base), base)

    def test_a_line_names_the_whole_host(self) -> None:
        host = host_of("https://api.example.org")
        for line in ("url=https://api.example.org", "server_name api.example.org;", "url: 'https://API.example.org:443/x'", "at api.example.org."):
            self.assertTrue(names_host(host, line), line)
        for line in ("url=https://my-api.example.org", "url=https://api.example.org.test", "x.api.example.org", "example.org",
                     "# api.example.org", "  // https://api.example.org", " * api.example.org", "<!-- api.example.org -->", ""):
            self.assertFalse(names_host(host, line), line)

    def test_this_machine_is_known_by_its_port(self) -> None:
        host = host_of("http://localhost:8080")
        for line in ("server.port=8080", "  port: 8080", "EXPOSE 8080", "url=http://localhost:8080/", "app.listen(8080)"):
            self.assertTrue(names_host(host, line), line)
        for line in ("server.port=18080", "server.port=80801", "url=http://localhost", "timeout=8080", "# port 8080"):
            self.assertFalse(names_host(host, line), line)


class TestReceiver(unittest.TestCase):
    def test_what_stands_before_a_call(self) -> None:
        for text, found in (
            ("save(x)", []), ("return run(save(1), ...save(2))", []), ("new save()", []),
            ("mail.save(x)", ["mail"]), ("$this->mail->save()", ["mail"]), ("Mail::save()", ["Mail"]), ("a?.save()", ["a"]),
            ("this.mailer().save()", ["mailer"]), ("this.save()", ["this"]), ("a()()\n  .save()", [""]), ("x['save']()", ["x"]),
            ("save(mail.save())", ["mail"]), ("$user?->save()", ["$user"]), ("saveAll()", None), ("", None),
        ):
            self.assertEqual(receivers_of("save", text), found, text)

    AT, TARGET = Lines("s", "a.ts", 9, 9), Lines("s", "lib/mail.ts", 20, 30)

    def problem(self, statement: str, *cited: tuple[str, int, str], target: Lines | None = None, name: str = "Mail.save") -> str:
        lines = [(Lines("s", path, line, line), text) for path, line, text in cited]
        return missing_receiver("save", statement, self.AT, target or self.TARGET, name, lines)

    def test_only_a_plain_call_inside_one_file_needs_no_line(self) -> None:
        near = Lines("s", "a.ts", 1, 3)
        self.assertEqual(self.problem("save(x)", target=near, name="save"), "")
        self.assertIn("'this.save'", self.problem("this.save(x)", target=near))
        self.assertIn("'mail.save'", self.problem("mail.save(x)", target=near))
        self.assertIn("'save' at a.ts:9", self.problem("save(x)", name="save"))
        other = Lines("t", "a.ts", 1, 3)  # the same path in another source
        self.assertTrue(self.problem("save(x)", target=other, name="save"))
        self.assertTrue(self.problem("aliased(x)", target=near, name="save"))

    def test_which_line_counts(self) -> None:
        call = "mail.save(x)"
        for cited in (("a.ts", 2, "private mail: Sender;"), ("b.ts", 1, "bind(Sender, Mail);"), ("a.ts", 1, "import x from './mail'")):
            self.assertEqual(self.problem(call, cited), "", cited)
        for cited in (("a.ts", 9, call), ("lib/mail.ts", 21, "class Mail {"), ("a.ts", 3, "private mails: Mails;"), ("a.ts", 4, "other.save()")):
            self.assertTrue(self.problem(call, cited), cited)
        self.assertEqual(self.problem("save(x)", ("a.ts", 1, "import { save } from '~/m'"), name="save"), "")
        self.assertTrue(self.problem("this.save(x)", ("a.ts", 1, "this.x = 1")))


class TestChain(unittest.TestCase):
    def test_every_name_a_call_hangs_on(self) -> None:
        for statement, name, words in (
            ("const x = response.headers.get('a');", "get", {"response", "headers"}),
            ("fixture.nativeElement.querySelector('form').dispatchEvent(new Event('s'));", "dispatchEvent", {"fixture", "nativeElement", "querySelector"}),
            ("$this->app->register(X::class);", "register", {"app"}), ("$user->update($request->get('user'));", "update", {"$user"}),
            ("tabs[i].on(a.b);", "on", {"tabs"}), ("this.go(mail.x);", "go", set()), ("go(mail);", "go", set()),
        ):
            with self.subTest(statement):
                self.assertEqual(chain_of(name, statement), words)

    def test_a_wider_range_does_not_bring_the_call_back_in(self) -> None:
        at, target = Lines("api", "a.java", 6, 6), Lines("api", "b.java", 1, 3)
        wide = [(Lines("api", "a.java", 6, 7), "mail.send();\n}")]
        self.assertIn("no cited line shows", missing_receiver("send", "mail.send();", at, target, "Mail.send", wide))
        self.assertIn("no cited line shows", missing_none_line("send", "mail.send();", at, wide, "Mail mail;"))
        whole = [(Lines("api", "a.java", 5, 7), "Mail mail = x;\nmail.send();\n}")]
        self.assertEqual(missing_receiver("send", "mail.send();", at, target, "Mail.send", whole), "")
        self.assertEqual(missing_none_line("send", "mail.send();", at, whole, "Mail mail = x;"), "")
        self.assertEqual(missing_none_line("send", "mail.send();", at, [], "class A {}"), "")  # nothing else says more

    def test_the_head_of_a_definition_calls_nothing(self) -> None:
        for line, name, body in (
            ("def run(self):", "run", ""), ("def run(self) -> Mail: send()", "run", " send()"), ("void run(Mail m) { send(); }", "run", " send(); }"),
            ("const run = () => send();", "run", " send();"), ("const run = async ({mail}) => send(mail);", "run", " send(mail);"),
            ("static void run()", "run", ""),
        ):
            with self.subTest(line):
                self.assertEqual(body_of(name, line), body)

    def test_a_constructor_is_called_without_its_name(self) -> None:
        for target, line, called in (("fn.a/B.java::Base.Base", "super(x);", True), ("fn.a/b.py::B.__init__", "super().__init__(x)", True),
                                     ("fn.a/b.php::B.__construct", "return new static($x);", True), ("fn.a/b.py::B.__init__", "return self.x", False),
                                     ("fn.a/B.java::Base.run", "super(x);", False)):
            with self.subTest(line):
                self.assertEqual(calls_constructor(target, line), called)

    def test_one_spelling_for_a_path(self) -> None:
        for path, plain in (("a/b.ts", "a/b.ts"), ("./a//b.ts", "a/b.ts"), ("a\\b.ts", "a/b.ts"), ("a/x/../b.ts", "a/b.ts"),
                            ("../b.ts", "../b.ts"), ("../../b.ts", "../../b.ts"), ("/a/./b.ts", "/a/b.ts")):
            with self.subTest(path):
                self.assertEqual(plain_path(path), plain)

    def test_a_long_literal_is_gone_over(self) -> None:
        text = "x('" + "a" * 2_000_000 + "').b.go()"
        with must_end("a chain behind a long literal"):
            self.assertEqual((chain_of("go", text), receivers_of("go", text)), ({"b", "x"}, ["b"]))


if __name__ == "__main__":
    unittest.main()
