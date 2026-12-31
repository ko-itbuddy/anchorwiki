"""What a call is made on, as far as the text of its source settles it.

Asked only about calls that the language server could not place. A receiver whose type or import
comes from outside the source makes the call external; one of a known class leaves only the
members of that class as candidates. Whatever the text does not settle stays open: no answer.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

from gungye_wiki.adapters.call_graph.sites import FileCode, Site
from gungye_wiki.adapters.route_map.syntax import Node, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.qualified_name import last, without_types

Target = tuple[str, str]  # file, qualified name
DEPTH = 12


@dataclass(frozen=True)
class Origin:
    """Where a value comes from: a class of the source, or outside it when `names` is empty."""

    names: frozenset[str] = frozenset()  # simple class names
    loose: bool = False  # outside, but what its methods return may belong to the source: `List<Order>`
    outer: str = field(default="", compare=False)  # outside: the declared type, which a class here may extend
    package: str = field(default="", compare=False)  # outside: what it is imported from, when the text says so


OUT, LOOSE = Origin(), Origin(loose=True)


def outside(name: str, *, loose: bool = False, package: str = "") -> Origin:
    return Origin(loose=loose, outer=name, package=package)


def inside(name: str) -> Origin:
    return Origin(frozenset({name}))


@dataclass(frozen=True)
class Verdict:
    external: bool = False
    among: tuple[Target, ...] = ()  # not external: the members it can mean; () = the class shows none


EXTERNAL = Verdict(external=True)


@dataclass
class ClassInfo:
    file: str
    qualname: str
    node: Node
    supers: tuple[str, ...] = ()  # simple names


@dataclass
class Classes:
    """Classes of the source by simple name, with their parents and children."""

    by_name: dict[str, list[ClassInfo]] = field(default_factory=dict)

    def add(self, info: ClassInfo) -> None:
        self.by_name.setdefault(last(info.qualname), []).append(info)

    def family(self, names: Iterable[str]) -> list[ClassInfo]:
        """The classes of these names and everything above them that the source has."""
        found: list[ClassInfo] = []
        seen: set[str] = set()
        queue = sorted(names)
        while queue:
            name = queue.pop(0)
            if name in seen:
                continue
            seen.add(name)
            for info in self.by_name.get(name, ()):
                found.append(info)
                queue += info.supers
        return found

    def below(self, names: Iterable[str]) -> list[ClassInfo]:
        wanted, found, more = set(names), [], True
        while more:
            more = False
            for infos in self.by_name.values():
                for info in infos:
                    if info not in found and wanted & set(info.supers):
                        found.append(info)
                        wanted.add(last(info.qualname))
                        more = True
        return found


class Receivers:
    """Answers for the files of one source in one language."""

    def __init__(self, codes: Mapping[str, FileCode], tree: Callable[[str], object]) -> None:
        self.codes, self._tree = codes, tree
        self._trees: dict[str, object] = {}
        self._classes: Classes | None = None
        self.members: dict[Target, bool] = {
            (file, without_types(d.symbol.qualname)): True for file, code in codes.items() for d in code.definitions
        }

    def tree(self, file: str) -> object:
        if file not in self._trees:
            self._trees[file] = self._tree(file)
        return self._trees[file]

    @property
    def classes(self) -> Classes:
        if self._classes is None:
            self._classes = Classes()
            for file in self.codes:
                self._collect(file, self._classes)
        return self._classes

    def judge(self, file: str, site: Site) -> Verdict | None:
        """None when the text does not settle it."""
        found = self._judge(file, site)
        if found is None or isinstance(found, Verdict):
            return found
        if found.names:
            return self._members(found.names, site.name)
        # A value of a library's type can be an object of a class here that extends it.
        heirs = [last(c.qualname) for c in self.classes.below([found.outer])] if found.outer else []
        among = self._members(heirs, site.name)
        return among if among.among else EXTERNAL

    def _members(self, names: Iterable[str], name: str) -> Verdict:
        """`name` in these classes or above them, and what redefines it below."""
        names = list(names)
        family = [*self.classes.family(names), *self.classes.below(names)]
        among = {(c.file, f"{c.qualname}.{name}") for c in family}
        return Verdict(among=tuple(sorted(among & set(self.members))))

    def _top_level(self, name: str) -> Verdict:
        """A name that nothing in the file binds: a function of the source outside any class, or a global."""
        among = tuple(sorted(t for t in self.members if t[1] == name))
        return Verdict(among=among) if among else EXTERNAL

    def _collect(self, file: str, classes: Classes) -> None:
        raise NotImplementedError

    def _judge(self, file: str, site: Site) -> Origin | Verdict | None:
        raise NotImplementedError


def call_at(root: Node, site: Site, kinds: Iterable[str]) -> Node | None:
    """The call whose name is written at the place of `site`."""
    end = site.column + len(site.name.encode("utf-8"))
    node = root.descendant_for_point_range((site.row, site.column), (site.row, end))
    if node is None or text(node) != site.name:
        return None
    while node is not None and node.type not in kinds:
        node = node.parent
    return node


def around(node: Node, kinds: Iterable[str]) -> Node | None:
    node = node.parent
    while node is not None and node.type not in kinds:
        node = node.parent
    return node


def has_type_parameter(node: Node | None, name: str) -> bool:
    while node is not None:
        given = child(node, "type_parameters")
        if given is not None and any(text(n) == name for n in walk(given) if n.type in ("type_identifier", "identifier")):
            return True
        node = node.parent
    return False
