"""Follow Python instance attributes and dependency-injector providers through source."""

import unittest

import tests  # noqa: F401

from gungye_wiki.adapters.call_graph.reader import PythonCallReader
from gungye_wiki.domain.code_facts import RefFact


FILES = {
    "shop/__init__.py": "",
    "shop/wiring.py": """from dependency_injector import providers
from dependency_injector.providers import Factory as make

class Client:
    def fetch(self): pass
    def rare(self): pass

class Other:
    def fetch(self): pass

singleton = providers.Singleton(Client)
factory = make(provides=Client)
""",
    "shop/base.py": """from . import wiring

class Base:
    @property
    def client(self):
        return wiring.singleton()

    @property
    def second(self):
        return wiring.factory()

    @property
    def via_cached(self):
        return self.cached

    def __init__(self):
        self.cached = wiring.Client()

class Middle(Base):
    pass
""",
    "shop/use.py": """from .base import Middle as Parent
from . import wiring as services
from .wiring import singleton as provide

class Child(Parent):
    def run(self):
        self.client.fetch()
        self.second.fetch()
        self.cached.fetch()
        self.via_cached.fetch()

class Override(Child):
    @property
    def client(self):
        return services.Other()

    def __init__(self):
        self.cached = services.Other()

    def run(self):
        self.client.fetch()
        self.cached.fetch()
        self.via_cached.fetch()

def root(unknown):
    services.factory().fetch()
    provide().fetch()
    unknown.rare()
    unknown.fetch()
""",
}


def calls(caller: str, name: str) -> list[RefFact]:
    facts = next(f for f in PythonCallReader().read("shop", FILES) if f.path == "shop/use.py")
    return [r for r in facts.refs if r.from_qualname == caller and r.name == name]


class PythonBaseProperties(unittest.TestCase):
    def test_inherited_properties_and_initializer(self) -> None:
        refs = calls("Child.run", "fetch")
        self.assertEqual([r.target for r in refs], [("shop/wiring.py", "Client.fetch")] * 4)

    def test_child_overrides_base_property_and_initializer(self) -> None:
        refs = calls("Override.run", "fetch")
        self.assertEqual([r.target for r in refs], [("shop/wiring.py", "Other.fetch")] * 3)

    def test_wrapped_providers_via_module_and_import_aliases(self) -> None:
        refs = calls("root", "fetch")
        self.assertEqual([r.target for r in refs], [("shop/wiring.py", "Client.fetch")] * 2 + [None])
        self.assertEqual(refs[-1].among, ())

    def test_unique_name_without_receiver_is_a_candidate_only(self) -> None:
        ref, = calls("root", "rare")
        self.assertIsNone(ref.target)
        self.assertEqual(ref.among, (("shop/wiring.py", "Client.rare"),))
