"""Laravel jobs: who puts one on a queue, and the `handle` method that takes it.

A job is named by its class. `X::dispatch()` is also how events are sent, so only a class of
this source that implements `ShouldQueue` counts as a queued job.
"""

from __future__ import annotations

from dataclasses import replace

from gungye_wiki.adapters.route_map.laravel_routes import _arguments
from gungye_wiki.adapters.route_map.messages import CONSUMES, LARAVEL, PUBLISHES, Message, MessageRead, message_gap
from gungye_wiki.adapters.route_map.php_code import PhpCode, chain
from gungye_wiki.adapters.route_map.syntax import Node, named, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child

READS = {"php": ("Illuminate\\Contracts\\Queue",)}  # the libraries it reads, as adapters/libraries/known.toml names them

_QUEUED = "Illuminate\\Contracts\\Queue\\ShouldQueue"
_FACADES = {"Illuminate\\Support\\Facades\\Bus": ("dispatch",),
            "Illuminate\\Support\\Facades\\Queue": ("push", "later", "pushOn")}
_STATIC = ("dispatch", "dispatchIf", "dispatchUnless", "dispatchAfterResponse")


class LaravelJobs:
    def read(self, source: str, php: PhpCode) -> MessageRead:
        result = MessageRead()
        jobs = {full: at for full, at in php.classes.items() if self._queued(php, full)}
        for full, (file, cls) in jobs.items():
            for member in named(child(cls, "body")):
                if member.type == "method_declaration" and text(child(member, "name")) == "handle":
                    spot = php.spot(source, file, member)
                    result.add(Message(CONSUMES, LARAVEL, replace(spot, line_end=spot.line), full))
        for file, root in php.roots.items():
            for node in walk(root):
                found = self._sent(php, file, node)
                if found is None:
                    continue
                spot = php.spot(source, file, node)
                if found in jobs:
                    result.add(Message(PUBLISHES, LARAVEL, spot, found))
                elif not found:
                    result.gaps.append(message_gap(PUBLISHES, LARAVEL, spot, "job_not_certain"))
        return result

    @staticmethod
    def _queued(php: PhpCode, full: str, depth: int = 0) -> bool:
        if full not in php.classes or depth > 10:
            return False
        file, cls = php.classes[full]
        for part in named(cls):
            names = [n for n in named(part) if n.type in ("name", "qualified_name")]
            if part.type == "class_interface_clause" and any(php.full(file, n) == _QUEUED for n in names):
                return True
            if part.type == "base_clause" and names and LaravelJobs._queued(php, php.full(file, names[0]), depth + 1):
                return True
        return False

    def _sent(self, php: PhpCode, file: str, node: Node) -> str | None:
        """Class of the job sent here; "" = a job that cannot be told, None = nothing is sent."""
        if node.type == "scoped_call_expression":
            name, holder = text(child(node, "name")), child(node, "scope")
            owner = php.full(file, holder)
            if owner in _FACADES and name in _FACADES[owner]:
                given = _arguments(node)
                at = 1 if name in ("later", "pushOn") else 0
                return self._class(php, file, given[at]) if len(given) > at else ""
            if name in _STATIC:
                # An event, or a class that is not here, is not known to be a job.
                return owner if self._queued(php, owner) else None
        if node.type == "function_call_expression" and text(child(node, "function")).lstrip("\\") == "dispatch":
            given = _arguments(node)
            return self._class(php, file, given[0]) if given else None
        if node.type == "member_call_expression" and text(child(node, "name")) == "dispatch" \
                and text(child(node, "object")) == "$this" and len(_arguments(node)) == 1:
            made = self._class(php, file, _arguments(node)[0])
            return made or None  # `$this->dispatch` is a common name for other things
        return None

    def _class(self, php: PhpCode, file: str, node: Node) -> str:
        links, start = chain(node)
        made = php.made(start if links else node)
        if made is None or made.type != "object_creation_expression":
            return ""
        cls = next((n for n in named(made) if n.type in ("name", "qualified_name")), None)
        full = php.full(file, cls) if cls is not None else ""
        return full if self._queued(php, full) else ""
