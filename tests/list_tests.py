"""Which tests there are: `uv run python tests/list_tests.py [GROUP...]`.

Without a name: the groups, how many files and tests each holds, and what it is about. With the name of a group: its files,
and what each says of itself in its first line. `--not-on windows` (or linux, macos): the tests that are left out there, and why.

The groups stand in tests/groups.toml. A subject holds each test file once; `systems` and what it is made of
name the files again that try what differs between Windows, macOS and Linux.
"""
from __future__ import annotations

import argparse
import ast
import sys
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SYSTEMS = {"windows": ("nt", "win32"), "macos": ("posix", "darwin"), "linux": ("posix", "linux")}  # os.name and sys.platform


@dataclass(frozen=True)
class Group:
    about: str
    files: list[str]


def groups() -> dict[str, Group]:
    """Subjects first, then `systems` and its parts, `systems.links` for one."""
    said = tomllib.loads((TESTS / "groups.toml").read_text(encoding="utf-8"))
    found = {name: Group(one["about"], one["files"]) for name, one in said["subjects"].items()}
    parts = {f"systems.{name}": Group(one["about"], one["files"]) for name, one in said["systems"].items()}
    everything = sorted({file for one in parts.values() for file in one.files})
    return {**found, "systems": Group("What differs between Windows, macOS and Linux: all of the parts below", everything), **parts}


def _tree(file: str) -> ast.Module:
    return ast.parse((TESTS / f"{file}.py").read_text(encoding="utf-8"))


def first_line(tree: ast.Module) -> str:
    return (ast.get_docstring(tree) or "").partition("\n")[0]


def _tests(tree: ast.AST) -> list[ast.FunctionDef]:
    return [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")]


def left_out(tree: ast.Module, system: str) -> Iterator[tuple[str, str]]:
    """Tests and classes with a mark that leaves them out on this system: the name, and the reason that the mark gives."""
    name, platform = SYSTEMS[system]
    for node in ast.walk(tree):
        for mark in getattr(node, "decorator_list", []):
            if not (isinstance(mark, ast.Call) and isinstance(mark.func, ast.Attribute) and mark.func.attr in ("skipIf", "skipUnless") and len(mark.args) == 2):
                continue
            holds = _holds(mark.args[0], name, platform)
            if holds is not None and holds == (mark.func.attr == "skipIf"):
                yield node.name, ast.literal_eval(mark.args[1]) if isinstance(mark.args[1], ast.Constant) else ast.unparse(mark.args[1])


def _holds(said: ast.expr, name: str, platform: str) -> bool | None:
    """Whether a condition holds on a system; None where the system alone does not decide it."""
    if isinstance(said, ast.BoolOp):
        parts, decides = [_holds(one, name, platform) for one in said.values], isinstance(said.op, ast.Or)
        return decides if decides in parts else None if None in parts else not decides
    if isinstance(said, ast.UnaryOp) and isinstance(said.op, ast.Not):
        inner = _holds(said.operand, name, platform)
        return None if inner is None else not inner
    if isinstance(said, ast.Name) and said.id == "WINDOWS":
        return name == "nt"
    if isinstance(said, ast.Name) and said.id == "CLOSES":  # whether chmod keeps somebody out
        return False if name == "nt" else None
    if isinstance(said, ast.Call) and ast.unparse(said.func) == "hasattr" and "os" in ast.unparse(said.args[0]):
        return False if name == "nt" else True
    if isinstance(said, ast.Call) and ast.unparse(said.func) == "hasattr" and "signal" in ast.unparse(said.args[0]):
        return name != "nt"
    if isinstance(said, ast.Compare) and len(said.ops) == 1 and isinstance(said.comparators[0], ast.Constant):
        here = {"os.name": name, "sys.platform": platform}.get(ast.unparse(said.left))
        if here is not None and isinstance(said.ops[0], ast.Eq | ast.NotEq):
            return (here == said.comparators[0].value) == isinstance(said.ops[0], ast.Eq)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show the groups of tests, and what each test file tests.")
    parser.add_argument("group", nargs="*", help="show the files of these groups")
    parser.add_argument("--not-on", choices=SYSTEMS, help="the tests that are left out on this system, with the reason")
    args = parser.parse_args(argv)
    known = groups()
    if wrong := [name for name in args.group if name not in known]:
        parser.error(f"no group {', '.join(wrong)}; there are: {', '.join(known)}")
    if args.not_on:
        files = sorted({file for name in args.group or known for file in known[name].files})
        found = [(file, *one) for file in files for one in left_out(_tree(file), args.not_on)]
        for file, test, why in found:
            print(f"{file}.{test}: {why}")
        print(f"{len(found)} tests or classes are left out on {args.not_on}")
        return 0
    for name in args.group or known:
        trees = {file: _tree(file) for file in known[name].files}
        print(f"{name}: {len(trees)} files, {sum(len(_tests(tree)) for tree in trees.values())} tests. {known[name].about}")
        for file, tree in trees.items() if args.group else ():
            print(f"  {file} ({len(_tests(tree))}): {first_line(tree)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
