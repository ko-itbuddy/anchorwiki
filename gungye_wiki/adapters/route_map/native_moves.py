"""What opens another screen: `navigation.navigate("Order")` and its kin, in the function that is run.

Only what React Navigation gives counts as `navigation`. A name that is not written out is a gap.
"""

from __future__ import annotations

from gungye_wiki.adapters.route_map.native_names import destructured, name_of, nodes_of, of_navigation, opens, taken_from, written
from gungye_wiki.adapters.route_map.syntax import Node, required, text
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import Project, Ref, _arguments, _function, _unwrap
from gungye_wiki.domain.route_map import SCREEN, split_path
from gungye_wiki.ports.route_map import ReadResult

_MOVES = ("navigate", "push", "replace", "popTo", "jumpTo")
_GIVERS = ("useNavigation", "createNavigationContainerRef", "useNavigationContainerRef")
_ACTIONS = ("CommonActions", "StackActions", "TabActions", "DrawerActions", "NavigationActions")
_PROP = "navigation"  # React Navigation hands it to every screen under this name
_NAMES = ("name", "routeName", "screen")  # where an object says the screen
_DEPTH = 12


class Moves:
    def __init__(self, repo: str, project: Project, result: ReadResult) -> None:
        self.repo, self.project, self.result = repo, project, result

    def run(self) -> None:
        for at in nodes_of(self.project):
            if at.node.type == "call_expression" and self._moves(at) and (given := _arguments(at.node)):
                said = self._opens(at, at.at(given[0]))
                if len(given) > 1:
                    self._inside(at, at.at(given[1]), said)

    def _moves(self, call: Ref) -> bool:
        function = _function(call.node)
        if function is None:
            return False
        if function.type == "member_expression":
            return text(child(function, "property")) in _MOVES and self.navigates(call.at(required(function, "object")))
        found = destructured(self.project, call.at(function)) if function.type == "identifier" else None
        return found is not None and found[0] in _MOVES and found[1] is not None and self.navigates(found[1])

    def navigates(self, at: Ref, depth: int = 0) -> bool:
        """Whether an expression stands for the `navigation` of React Navigation."""
        node = _unwrap(at.node)
        at = at.at(node)
        if depth > _DEPTH:
            return False
        if node.type == "call_expression":
            function = _function(node)
            if function is not None and function.type == "member_expression" and text(child(function, "property")) == "getParent":
                return self.navigates(at.at(required(function, "object")), depth + 1)
            return function is not None and _gives(*taken_from(self.project, at.at(function)), _GIVERS)
        if node.type == "member_expression":
            holder, name = required(node, "object"), text(child(node, "property"))
            return name == _PROP and text(holder) in ("props", "this.props") or name == "current" and self.navigates(at.at(holder), depth + 1)
        if node.type != "identifier":
            return False
        if (found := destructured(self.project, at)) is not None:
            return found[0] == _PROP
        symbol = self.project.resolve(text(node), at)
        if symbol is None:
            return False
        if symbol.kind == "var" and symbol.ref is not None:
            return self.navigates(symbol.ref, depth + 1)
        return symbol.kind == "param" and text(node) == _PROP or symbol.kind == "import" and _gives(*taken_from(self.project, at), _ACTIONS)

    def _opens(self, call: Ref, name: Ref) -> str | None:
        node, params = _unwrap(name.node), None
        if node.type == "object":
            entries = self.project.entries(name.at(node))[0]
            name = next((entries[key] for key in _NAMES if key in entries), name)
            params = entries.get("params")
        said = written(self.project, name)
        opens(self.repo, self.result, call, split_path(said) if said else "dynamic_screen", "" if said else name_of(name.node))
        if params is not None:
            self._inside(call, params, said)
        return said

    def _inside(self, call: Ref, params: Ref, outer: str | None) -> None:
        """`navigate("Shop", { screen: "Order" })` opens a screen of the navigator that `Shop` shows. Where `Shop` is a screen of this
        project and no screen has the other name, `screen` is a value that `Shop` is given."""
        node: Node = _unwrap(params.node)
        inner = self.project.entries(params.at(node))[0].get("screen") if node.type == "object" else None
        if inner is None:
            return
        named, screens = written(self.project, inner), {r.path for r in self.result.routes if r.verb == SCREEN}
        if not (outer and named and split_path(outer) in screens and split_path(named) not in screens):
            self._opens(call, params)


def _gives(package: str, name: str, names: tuple[str, ...]) -> bool:
    return name in names and (of_navigation(package) or package == "expo-router")
