"""Calls to libraries are told from uncertain ones, and candidates are only what the receiver can mean."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.call_graph.reader import (  # noqa: E402
    JavaCallReader,
    PhpCallReader,
    PythonCallReader,
    TsFunctionCallReader,
)
from kagkit.domain.code_map import is_test_file  # noqa: E402
from tests.test_lsp import HAS_PARSERS  # noqa: E402

LINKED, OPEN = "linked", "open"


def told(reader, files: dict[str, str], file: str) -> dict[str, object]:
    """Marker at the end of a line -> what became of the call there: nothing (a library's), linked, or candidates."""
    facts = {f.path: f for f in reader.read("s", files)}
    assert not facts[file].error, facts[file].error
    assert not any(f.unaccounted for f in facts.values()), "a call was read and is nowhere"
    found: dict[str, object] = {}
    for number, text in enumerate(files[file].split("\n"), 1):
        _, mark, name = text.rpartition("//" if not file.endswith(".py") else "#")
        if not mark:
            continue
        name, _, called = name.strip().partition(" ")
        refs = [r for r in facts[file].refs if r.line <= number <= r.line_end and r.name == called]
        assert len(refs) < 2, (text, refs)
        ref = refs[0] if refs else None
        found[name] = None if ref is None else LINKED if ref.target else [t[1] for t in ref.among] or (
            "nothing" if "no such member" in ref.reason else OPEN)
    return found


@unittest.skipUnless(HAS_PARSERS, "parsers missing")
class TestReceivers(unittest.TestCase):
    def test_java(self) -> None:
        files = {
            "p/Store.java": "package p;\npublic interface Store { void save(Item i); Item find(); }\n",
            "p/SqlStore.java": "package p;\npublic class SqlStore implements Store { public void save(Item i) {} public Item find() { return null; } }\n",
            "p/Item.java": "package p;\npublic class Item { private Tag tag; public void save() {} }\n",
            "p/Tag.java": "package p;\npublic class Tag { public void save() {} public void get() {} public void run() {} }\n",
            "p/Job.java": "package p;\nimport lib.Task;\npublic class Job extends Task { public void run() {} }\n",
            "q/Session.java": "package q;\npublic class Session { public void save() {} }\n",
            "p/Use.java": """package p;
import lib.Client;
import lib.Session;
import lib.Task;
import java.util.List;
public class Use<T> {
  private final Client client;
  private Session session;
  private Store store;
  private Task task;
  private List<Item> items;
  private T any;
  void go(Client other, Tag client2) {
    client.save(); // field save
    session.save(); // same_name_elsewhere save
    store.save(null); // interface save
    task.run(); // may_be_a_job run
    items.get(0); // list get
    items.get(0).save(); // element save
    any.save(); // type_parameter save
    client.options().save(); // library_result save
    client.load(Item.class).save(); // given_a_class save
    store.find().save(); // own_result save
    var made = store.find();
    made.save(); // inferred save
    store.find().getTag().save(); // generated_getter save
    Client client = null;
    for (Tag t : tags()) { t.save(); } // loop save
    items.forEach(x -> x.save()); // lambda save
    { Tag session = null; session.save(); } // shadowed save
    store.get(); // not_a_member get
  }
}
""",
        }
        self.assertEqual(told(JavaCallReader(), files, "p/Use.java"), {
            "field": None, "same_name_elsewhere": None, "interface": ["SqlStore.save(Item)", "Store.save(Item)"],
            "may_be_a_job": ["Job.run()"], "list": None, "element": OPEN, "type_parameter": OPEN, "library_result": None,
            "given_a_class": OPEN, "own_result": ["Item.save()"], "inferred": ["Item.save()"], "generated_getter": ["Tag.save()"],
            "loop": ["Tag.save()"], "lambda": OPEN, "shadowed": ["Tag.save()"], "not_a_member": "nothing",
        })

    def test_php(self) -> None:
        files = {
            "app/User.php": "<?php\nnamespace App;\nuse Lib\\Model;\nclass User extends Model {\n use Slugs;\n"
                            "  function posts() { return $this->hasMany(Post::class)->latest(); }\n  function save() {}\n  function get() {}\n}\n",
            "app/Slugs.php": "<?php\nnamespace App;\ntrait Slugs { function slug() {} }\n",
            "app/Post.php": "<?php\nnamespace App;\nclass Post { function user() {} function create() {} function save() {} }\n",
            "app/Use.php": """<?php
namespace App;
use Lib\\Model;
use Lib\\Client as Http;
use Lib\\Schema;
class Uses {
  private $made;
  public function __construct(private Post $post, Model $model, Http $http) { $this->model = $model; $this->http = $http; $this->made = make(); }
  function go(User $user, $any, Http $http, Post|User $either) {
    auth()->user(); // helper user
    $this->model->slug(); // may_be_a_user slug
    $this->http->save(); // property save
    $http->save(); // alias save
    $user->posts()->create([]); // relation create
    $user->create([]); // inherited create
    Schema::create('x'); // facade create
    $this->post->save(); // promoted save
    $any->save(); // untyped save
    $either->save(); // union save
    $this->made->save(); // library_helper save
    $this->lost->save(); // unknown_property save
    app(Post::class)->save(); // given_a_class save
    $http->find()->save(); // library_result save
    factory(Post::class)->times(3)->create(); // factory create
    factory(Post::class)->create()->save(); // made_by_factory save
    foreach ($user->get() as $user) { $user->save(); } // reused_name save
  }
}
""",
        }
        self.assertEqual(told(PhpCallReader(), files, "app/Use.php"), {
            "helper": None, "may_be_a_user": ["Slugs.slug"], "property": None, "alias": None, "relation": None,
            "inherited": "nothing", "facade": None, "promoted": ["Post.save"], "untyped": OPEN, "union": OPEN,
            "library_helper": None, "unknown_property": OPEN, "given_a_class": OPEN, "library_result": OPEN,
            "reused_name": ["User.save"], "factory": None, "made_by_factory": OPEN,
        })

    def test_typescript(self) -> None:
        files = {
            "tsconfig.json": '{"compilerOptions": {"paths": {"@shop/*": ["./shop/*"]}}}',
            "shop/cart.ts": "export class Cart { get() {} set() {} next() {} }\nexport const cart = make();\nexport type Alias = Cart;\n",
            "shop/stop.ts": "import { Guard } from 'lib';\nexport class Stop extends Guard { next() {} }\n",
            "shop/tab.ts": "export class Tab extends HTMLElement { open() {} }\n",
            "packages/kit/index.ts": "export function get() {}\n",
            "use.ts": """import { Router, inject, signal, Guard } from '@angular/core';
import agent from 'superagent';
import { ElementRef } from '@angular/core';
import { ComponentFixture } from '@angular/core/testing';
import { HttpClient } from '@angular/common/http';
import { HttpClient as Other } from 'elsewhere';
import { Cart, cart, Alias } from '@shop/cart';
import { kit } from '@mono/kit';
import { Subject } from 'rxjs';
export class Use<T> {
  private seen = new Subject<Cart>();
  private flag = signal(false);
  private held = signal(new Cart());
  private router = inject(Router);
  private own = inject(Cart);
  constructor(private http: Router, private any: any, private a: Alias, private t: T, private guard: Guard) {}
  async web(fixture: ComponentFixture<unknown>, own: ElementRef, client: HttpClient, other: Other, x: string) {
    fixture.nativeElement.querySelector('form').set(1); // element_of_fixture set
    own.nativeElement.get(); // element_ref get
    fixture.componentInstance.get(); // instance get
    fixture.nativeElement.querySelector('tab').open(); // custom_element open
    document.querySelector('tab').open(); // custom_in_document open
    const r = await client.post(`/x/${x}`, {}, { observe: 'response' }).toPromise();
    r.headers.get('a'); // headers get
    r.body.get(); // response_body get
    const o = await other.post(`/x/${x}`, given()).toPromise();
    o.headers.get('a'); // other_client get
  }
  go(list: Cart[], given: Cart) {
    this.seen.next(null); // subject next
    this.flag.set(true); // signal set
    this.router.get(); // injected get
    this.own.get(); // injected_own get
    this.http.get(); // parameter get
    this.any.get(); // any get
    this.a.get(); // alias get
    this.t.get(); // type_parameter get
    this.guard.next(); // may_be_a_stop next
    agent.get('x'); // package get
    kit.get(); // workspace_package get
    cart.get(); // mapped_import get
    given.get(); // typed get
    list[0].get(); // element get
    this.held().get(); // held_value get
    document.body.get(); // global get
    list.forEach(c => c.get()); // lambda get
    this.gone.get(); // unknown_field get
  }
}
""",
        }
        self.assertEqual(told(TsFunctionCallReader(), files, "use.ts"), {
            "subject": None, "signal": None, "injected": None, "injected_own": ["Cart.get"], "parameter": None, "any": OPEN,
            "alias": OPEN, "type_parameter": OPEN, "may_be_a_stop": ["Stop.next"], "package": None, "workspace_package": OPEN,
            "mapped_import": OPEN, "typed": ["Cart.get"], "element": OPEN, "held_value": OPEN, "global": None,
            "lambda": OPEN, "unknown_field": OPEN, "element_of_fixture": None, "element_ref": None, "instance": OPEN,
            "custom_element": ["Tab.open"], "custom_in_document": ["Tab.open"], "headers": None, "response_body": OPEN,
            "other_client": OPEN,
        })

    def test_python(self) -> None:
        files = {
            "shop/__init__.py": "",
            "shop/cart.py": "class Cart:\n    def get(self): pass\n    def run(self): pass\n\nclass Big(Cart):\n    def get(self): pass\n",
            "shop/job.py": "from lib import Task\n\nclass Job(Task):\n    def run(self): pass\n    def start(self): pass\n",
            "use.py": """import os
import lib.client
from lib import Task, load, replace
from shop.cart import Cart
from shop import cart as module

class Use:
    def __init__(self, cart: Cart, task: Task, any):
        self.cart = cart
        self.task = task
        self.any = any
        self.data = {}
        self.env = os.environ

    def go(self, items: list[Cart], maybe: Cart | None, name: str, *rest):
        self.env.get("x")  # library_value get
        self.data.get("x")  # dictionary get
        self.data["x"].get()  # element get
        self.any.get()  # untyped get
        self.task.run()  # may_be_a_job run
        load("x").get()  # library_result get
        load(Cart).get()  # given_a_class get
        maybe.get()  # optional get
        name.get()  # text get
        items[0].get()  # list_element get
        for one in items:
            one.get()  # loop get
        module.run()  # own_module run
        again = os.environ
        again = Cart()
        again.get()  # assigned_twice get
""",
        }
        self.assertEqual(told(PythonCallReader(), files, "use.py"), {
            "library_value": None, "dictionary": None, "element": OPEN, "untyped": OPEN, "may_be_a_job": ["Job.run"],
            "library_result": None, "given_a_class": OPEN, "optional": ["Big.get", "Cart.get"], "text": None,
            "list_element": OPEN, "loop": OPEN, "own_module": OPEN, "assigned_twice": OPEN,
        })

    def test_a_call_that_leaves_the_source_is_counted(self) -> None:
        facts, = PhpCallReader().read("s", {"Seeds.php": (
            "<?php\nclass Seeds {\n  public function create() {}\n"
            "  public function run() {\n    factory(User::class)->times(2)->create();\n    $x->create();\n  }\n}\n")})
        self.assertEqual((facts.outside_by_receiver, facts.outside_by_server, facts.unaccounted), (1, 0, 0))
        self.assertEqual(facts.calls_read, len(facts.refs) + 1)
        self.assertEqual([r.line for r in facts.refs if r.name == "create"], [6])

    def test_files_of_tests_and_stubs(self) -> None:
        for path in ("src/test/java/p/ATest.java", "src/testing/router-stubs.ts", "a.spec.ts", "web/__mocks__/api.js", "test_a.py",
                     "pkg/conftest.py", "p/OwnerServiceTests.java", "p/MockClient.java", "tests/a.php", "x/fake-api.ts", "a_test.py"):
            self.assertTrue(is_test_file(path), path)
        for path in ("src/main/java/p/Contest.java", "src/latest/a.ts", "p/spec/OwnerSpec.java", "attest.py", "a/Mockingbird.ts",
                     "src/greatest.ts", "app/Testimony.php", "p/Audit.java"):
            self.assertFalse(is_test_file(path), path)


if __name__ == "__main__":
    unittest.main()
