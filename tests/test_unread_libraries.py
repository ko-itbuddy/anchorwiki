"""A library that the code uses and no reader reads is said: after the map, and beside a list it could shorten."""

from __future__ import annotations

import importlib
import pkgutil
import unittest

import tests  # noqa: F401 - settings of its own
from kagkit.adapters import route_map, table_access
from kagkit.adapters.libraries.registry import declared, known

def reader_modules() -> list[str]:
    found = []
    for package in (route_map, table_access):
        for info in pkgutil.iter_modules(package.__path__):
            module = importlib.import_module(f"{package.__name__}.{info.name}")
            if any(isinstance(item, type) and item.__module__ == module.__name__ and item.__name__.endswith("Reader")
                   and hasattr(item, "read") for item in vars(module).values()):
                found.append(module.__name__)
    return found


class DeclaredTest(unittest.TestCase):
    def test_every_reader_declares_what_it_reads(self) -> None:
        modules = reader_modules()
        self.assertGreater(len(modules), 10)
        for name in modules:
            with self.subTest(name):
                self.assertTrue(getattr(importlib.import_module(name), "READS", None), "add READS to this module")

    def test_what_is_declared_stands_on_the_list(self) -> None:
        for eco, names in declared().items():
            on_list = {name for one in known() if one.eco == eco for name in (*one.imports, *one.packages)}
            self.assertEqual(sorted(names - on_list), [], eco)

    def test_names_of_the_list_are_their_own(self) -> None:
        names = [one.name for one in known()]
        self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
