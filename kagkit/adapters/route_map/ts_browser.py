"""Requests that a browser sends without a library: `XMLHttpRequest`, `navigator.sendBeacon`, `EventSource`, a form in JSX."""

from __future__ import annotations

from kagkit.adapters.route_map.syntax import Node, named, text
from kagkit.adapters.route_map.syntax import field as child

VERBS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
_FORMS = ("jsx_opening_element", "jsx_self_closing_element")
_WINDOWS = ("", "window.", "globalThis.", "self.")
_STATED = ("string", "template_string")


def may_ask(node: Node) -> bool:
    """Whether this node, which is no call, may send a request."""
    if node.type == "new_expression":
        return _named(child(node, "constructor"), "EventSource")
    return node.type in _FORMS and _named(child(node, "name"), "form")


def _named(node: Node | None, name: str) -> bool:
    return node is not None and text(node) in [f"{window}{name}" for window in _WINDOWS]


def _arguments(node: Node) -> list[Node]:
    holder = child(node, "arguments")
    return named(holder) if holder is not None and holder.type == "arguments" else []


def _attributes(form: Node) -> dict[str, Node]:
    """Name -> the text that is written for it. A function or a name is not one: `action={save}` calls it and asks for no address."""
    found = {}
    for item in named(form):
        if item.type == "jsx_attribute" and len(parts := named(item)) == 2:
            value = named(parts[1])[0] if parts[1].type == "jsx_expression" and named(parts[1]) else parts[1]
            found[text(parts[0])] = value
    return found


def is_xhr(made: Node | None) -> bool:
    return made is not None and made.type == "new_expression" and _named(child(made, "constructor"), "XMLHttpRequest")


def asked(node: Node, makes_xhr: bool) -> tuple[str | Node, Node] | None:
    """(the verb or where it stands, where the address stands) of a request. `makes_xhr`: the object of the call is an XMLHttpRequest;
    `.open("POST", address)` is one by its verb alone."""
    if node.type in _FORMS:
        given = _attributes(node)
        action, verb = given.get("action"), given.get("method")
        if action is None or action.type not in _STATED or text(action).strip("\"'`")[:1] in ("", "#"):
            return None
        return "GET" if verb is None else text(verb).strip("\"'").upper() if verb.type == "string" else verb, action
    args = _arguments(node)
    if not args:
        return None
    if node.type == "new_expression":
        return "GET", args[0]
    function = child(node, "function")
    if function is None or function.type != "member_expression":
        return None
    method = text(child(function, "property") or function)
    if method == "sendBeacon" and _named(child(function, "object"), "navigator"):
        return "POST", args[0]
    if method == "open" and len(args) > 1 and (makes_xhr or args[0].type == "string" and text(args[0]).strip("\"'").upper() in VERBS):
        return args[0], args[1]
    return None
