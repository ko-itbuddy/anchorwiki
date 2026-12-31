"""Explore Java calls from source when generated members lack server definitions."""

import importlib.util
import unittest

import tests  # noqa: F401

from gungye_wiki.adapters.call_graph.reader import JavaCallReader
from gungye_wiki.domain.code_facts import FileFacts


SOURCE = """import java.util.List;
import lombok.*;
import lombok.extern.slf4j.Slf4j;
import org.springframework.data.jpa.repository.JpaRepository;
class Owner { void pay(long id) {} }
@Data @Builder class Query { Owner owner; boolean ready; }
@Getter class ReadOnly { Owner owner; }
@Value class Immutable { Owner owner; }
class Plain { Owner owner; }
interface Orders extends JpaRepository<Owner, Long> {}
class Store {
    Owner byId(long id) { return null; }
    Owner byId(long id, String name) { return null; }
    Owner match(Long id) { return null; }
    Owner match(String name) { return null; }
}
@Slf4j class Client {
    Store store;
    void getters(Query q, ReadOnly r, Immutable i, Plain p) {
        q.getOwner().pay(1L);
        var o = q.getOwner();
        o.pay(2L);
        r.getOwner().pay(3L);
        i.getOwner().pay(4L);
        p.getOwner().pay(5L);
    }
    void calls(Query q, List<Query> all, Missing flow) {
        flow.map(x -> store.byId(1L));
        flow.map(x -> x.pay(1L));
        flow.map(x -> store.match(x));
        all.stream().map(x -> x.getOwner()).forEach(o -> o.pay(1L));
    }
    void external(Query q, Orders orders) {
        q.isReady();
        q.setOwner(new Owner());
        Query.builder().owner(new Owner()).build().getOwner();
        q.toBuilder().build();
        log.info("one");
        this.log.warn("two");
        orders.findById(1L);
        orders.findAll();
        orders.save(new Owner());
        orders.delete(new Owner());
    }
}
"""


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_java"), "Java parser missing")
class JavaLombokAndLambdas(unittest.TestCase):
    def read_source(self) -> FileFacts:
        with self.assertLogs("gungye_wiki.adapters.call_graph.reader", "WARNING") as said:
            facts, = JavaCallReader().read("shop", {"Shop.java": SOURCE})
        self.assertEqual(len(said.output), 1)
        self.assertIn("Lombok agent unverified", said.output[0])
        return facts

    def test_getter_chain_and_var_select_source_methods(self) -> None:
        pay = [r for r in self.read_source().refs if r.from_qualname.startswith("Client.getters(") and r.name == "pay"]
        self.assertEqual([r.target for r in pay], [("Shop.java", "Owner.pay(long)")] * 4 + [None])
        self.assertTrue(all(not r.exact for r in pay[:4]))

    def test_lambda_receiver_arity_and_overloads(self) -> None:
        refs = [r for r in self.read_source().refs if r.from_qualname.startswith("Client.calls(")]
        by_id, = (r for r in refs if r.name == "byId")
        self.assertEqual(by_id.target, ("Shop.java", "Store.byId(long)"))
        self.assertFalse(by_id.exact)
        self.assertEqual([r.target for r in refs if r.name == "pay"], [None, ("Shop.java", "Owner.pay(long)")])
        match, = (r for r in refs if r.name == "match")
        self.assertIsNone(match.target)
        self.assertEqual(match.among, (("Shop.java", "Store.match(Long)"), ("Shop.java", "Store.match(String)")))

    def test_generated_and_repository_members_are_outside(self) -> None:
        facts = self.read_source()
        external = {"isReady", "setOwner", "builder", "owner", "build", "getOwner", "toBuilder", "info",
                    "warn", "findById", "findAll", "save", "delete"}
        refs = [r for r in facts.refs if r.from_qualname.startswith("Client.external(")]
        self.assertFalse(external & {r.name for r in refs})
        outside = set(facts.receiver_lines)
        before, _, body = SOURCE.partition("    void external(Query q, Orders orders) {\n")
        for number, line in enumerate(body.splitlines(), before.count("\n") + 2):
            if any(f".{name}(" in line for name in external):
                self.assertIn(number, outside)
