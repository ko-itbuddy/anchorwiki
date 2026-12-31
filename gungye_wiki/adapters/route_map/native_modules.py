"""Calls that leave JavaScript: `NativeModules.Printer.print()` runs Kotlin, Swift or C++ that is not read here.

Each one is a gap that names the module and what is called; where the module is written is never guessed.
"""

from __future__ import annotations

from gungye_wiki.adapters.route_map.native_names import destructured, nodes_of, taken_from, written
from gungye_wiki.adapters.route_map.syntax import lines, required, text
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import Project, Ref, _arguments, _function, _site_line, _unwrap, enclosing_function
from gungye_wiki.domain.route_map import Gap
from gungye_wiki.ports.route_map import ReadResult

REACT_NATIVE = "react-native"
_HOLDER, _REGISTRY = (REACT_NATIVE, "NativeModules"), (REACT_NATIVE, "TurboModuleRegistry")
_GET = ("get", "getEnforcing")
EXPO_MODULES = ("expo", "expo-modules-core")
_REQUIRE = ("requireNativeModule", "requireOptionalNativeModule")
WORDS = ("NativeModules", "TurboModuleRegistry", *_REQUIRE)  # without one of them a file calls no such module
_UNKNOWN = "?"  # a module whose name is only known while the program runs
_DEPTH = 12


class ModuleCalls:
    def __init__(self, repo: str, project: Project, result: ReadResult) -> None:
        self.repo, self.project, self.result = repo, project, result

    def run(self) -> None:
        for at in nodes_of(self.project):
            if at.node.type == "call_expression" and (called := self._called(at)):
                function, where = enclosing_function(at)
                self.result.gaps.append(Gap("call", "native_module", self.repo, at.file, _site_line(at), detail=called,
                                            line_end=lines(at.node)[1], function=function, function_lines=where))

    def _called(self, call: Ref) -> str:
        """`Printer.print`, or "" for a call that stays in JavaScript."""
        function = _function(call.node)
        if function is not None and function.type == "member_expression":
            module = self._module(call.at(required(function, "object")))
            return f"{module}.{text(child(function, 'property'))}" if module else ""
        found = destructured(self.project, call.at(function)) if function is not None and function.type == "identifier" else None
        module = self._module(found[1]) if found is not None and found[1] is not None else ""
        return f"{module}.{found[0]}" if found is not None and module else ""

    def _module(self, at: Ref, depth: int = 0) -> str:
        """The name of the native module an expression stands for; "" when it is none."""
        node = _unwrap(at.node)
        at = at.at(node)
        if depth > _DEPTH:
            return ""
        if node.type in ("member_expression", "subscript_expression"):
            if taken_from(self.project, at.at(required(node, "object"))) != _HOLDER:
                return ""
            if node.type == "member_expression":
                return text(child(node, "property"))
            return written(self.project, at.at(required(node, "index"))) or _UNKNOWN
        if node.type == "call_expression":
            return self._asked_for(at)
        if node.type == "ternary_expression":  # `NativeModules.Printer ? NativeModules.Printer : new Proxy(..)`
            return self._module(at.at(required(node, "consequence")), depth + 1)
        if node.type == "binary_expression" and text(child(node, "operator")) in ("??", "||"):
            return self._module(at.at(required(node, "left")), depth + 1)
        if node.type != "identifier":
            return ""
        if (found := destructured(self.project, at)) is not None:
            return found[0] if found[1] is not None and taken_from(self.project, found[1]) == _HOLDER else ""
        symbol = self.project.resolve(text(node), at)
        return self._module(symbol.ref, depth + 1) if symbol is not None and symbol.kind == "var" and symbol.ref is not None else ""

    def _asked_for(self, call: Ref) -> str:
        """`Printer` of `TurboModuleRegistry.getEnforcing("Printer")` and of `requireNativeModule("Printer")`."""
        function, given = _function(call.node), _arguments(call.node)
        if function is None or not given:
            return ""
        if function.type == "member_expression":
            asks = text(child(function, "property")) in _GET and taken_from(self.project, call.at(required(function, "object"))) == _REGISTRY
        else:
            package, name = taken_from(self.project, call.at(function))
            asks = package in EXPO_MODULES and name in _REQUIRE
        return (written(self.project, call.at(given[0])) or _UNKNOWN) if asks else ""
