"""Requests that a browser sends without a library: `XMLHttpRequest`, `navigator.sendBeacon`, `EventSource`, a form in JSX."""

from __future__ import annotations

from gungye_wiki.adapters.route_map.syntax import Node, named, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child

VERBS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
_FORMS = ("jsx_opening_element", "jsx_self_closing_element")
_WINDOWS = ("", "window.", "globalThis.", "self.")
_STATED = ("string", "template_string")


def may_ask(node: Node, forms: dict[int, tuple[str, Node | None]]) -> bool:
    """Whether this node, which is no call, may send a request."""
    if node.type == "new_expression":
        return _named(child(node, "constructor"), "EventSource")
    return node.type in _FORMS and node.start_byte in forms


def _named(node: Node | None, name: str) -> bool:
    return node is not None and text(node) in [f"{window}{name}" for window in _WINDOWS]


def _arguments(node: Node) -> list[Node]:
    holder = child(node, "arguments")
    return named(holder) if holder is not None and holder.type == "arguments" else []


def _attributes(form: Node) -> dict[str, Node]:
    """Keep expressions distinct from quoted attributes, including spreads and bare names."""
    found = {}
    for item in named(form):
        if item.type == "jsx_expression":
            found["..."] = item
        elif item.type == "jsx_attribute" and (parts := named(item)):
            value = parts[1] if len(parts) > 1 else item
            if value.type == "jsx_expression" and (values := named(value)):
                value = values[0]
            found[text(parts[0])] = value
    return found


def _literal(value: Node | None) -> str:
    return text(value)[1:-1].strip() if value is not None and value.type in _STATED else ""


def _owner(value: Node | None) -> str:
    name = _literal(value)
    return "" if "${" in name else name


def form_requests(root: Node) -> dict[int, tuple[str, Node | None]]:
    """Opening byte -> verb and address. Empty verb excludes a form. No address means a gap."""
    forms: dict[int, dict[str, Node]] = {}
    parents: list[tuple[int, int]] = []
    changed: set[int] = set()
    external: dict[str, list[int]] = {}
    for node in walk(root):
        if node.type not in _FORMS:
            continue
        while parents and parents[-1][0] <= node.start_byte:
            parents.pop()
        tag = child(node, "name")
        name = text(tag) if tag is not None else ""
        if name == "form":
            forms[node.start_byte] = _attributes(node)
            if node.type == "jsx_opening_element":
                parents.append((node.parent.end_byte, node.start_byte))
        elif name in ("button", "input"):
            attrs = _attributes(node)
            dynamic_owner = "form" in attrs and not _owner(attrs["form"])
            if not dynamic_owner and not any(k.lower() in ("formaction", "formmethod", "...") for k in attrs):
                continue
            if "..." not in attrs and _literal(attrs.get("type")).lower() in ("button", "reset"):
                continue
            if "form" in attrs:
                external.setdefault(_owner(attrs["form"]), []).append(node.start_byte)
            elif parents:
                changed.add(parents[-1][1])
    result: dict[int, tuple[str, Node | None]] = {}
    owners: set[str] = set()
    for start, given in forms.items():
        if "id" in given:
            owner = _owner(given["id"])
            owners.add(owner)
            if owner in external or "" in external or (not owner and external):
                changed.add(start)
        action = given.get("action")
        address = _literal(action)
        verb = _literal(given.get("method")).upper() if "method" in given else "GET"
        handler = given.get("onSubmit")
        handles = handler is not None and handler.type not in ("null", "undefined") and not (
            handler.type == "identifier" and text(handler) == "undefined")
        if start in changed or "..." in given or not verb or "${" in verb:
            result[start] = ("?", None)
        elif (verb == "DIALOG" or address.lower().startswith("javascript:") or (action is None and handles)
              or action is not None and action.type in ("arrow_function", "function_expression")):
            result[start] = ("", None)
        else:
            result[start] = (verb, action if address and not address.startswith("#") else None)
    # A control can target a form rendered elsewhere. Keep its own position if no form can own it.
    for owner, controls in external.items():
        if owner not in owners and "" not in owners and (owner or not owners):
            for start in controls:
                result[start] = ("?", None)
    return result


def is_xhr(made: Node | None) -> bool:
    return made is not None and made.type == "new_expression" and _named(child(made, "constructor"), "XMLHttpRequest")


def asked(node: Node, makes_xhr: bool) -> tuple[str | Node, Node] | None:
    """(the verb or where it stands, where the address stands) of a request. `makes_xhr`: the object of the call is an XMLHttpRequest;
    `.open("POST", address)` is one by its verb alone."""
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
