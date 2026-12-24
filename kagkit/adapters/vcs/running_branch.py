"""Reads files of the running branch by git alone, one `git cat-file --batch` per repository. Nothing is fetched."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path

from kagkit.adapters.vcs.git_env import repository_at, run_git
from kagkit.adapters.vcs.git_vcs import plain_ref
from kagkit.ports.running_branch import Ask, OnBranch

_REFS = (("refs/remotes/origin/", "origin/"), ("refs/heads/", ""))  # what origin had when last fetched, then a branch of this clone


def files_on(asks: Collection[Ask]) -> dict[Ask, OnBranch]:
    found: dict[Ask, OnBranch] = {}
    repositories: dict[Path, tuple[Path, list[tuple[Ask, str]]]] = {}  # the shared git folder -> (a checkout, what is asked)
    for ask in asks:
        folder, branch, path = ask
        try:
            plain_ref(branch)
            here = Path(folder).resolve()
            repo = repository_at(here) if here.is_dir() else None
        except (OSError, RuntimeError):
            found[ask] = OnBranch(untold="git 저장소를 열 수 없음")
            continue
        if repo is None:
            found[ask] = OnBranch(untold="이 컴퓨터에 그 저장소가 없음")
        elif repo.lazy:  # a file that is missing may only not be loaded yet, and loading it asks the server
            found[ask] = OnBranch(untold="partial clone 이라 파일이 다 있지 않음")
        elif "\n" in path or "\r" in path:
            found[ask] = OnBranch(untold="파일 이름에 줄바꿈이 있음")
        else:
            inside = (here.relative_to(repo.top.resolve()) / path).as_posix()
            repositories.setdefault(repo.common, (repo.top, []))[1].append((ask, inside))
    for top, wanted in repositories.values():
        found.update(_read(top, wanted))
    return found


def _read(top: Path, wanted: list[tuple[Ask, str]]) -> dict[Ask, OnBranch]:
    branches = dict.fromkeys(ask[1] for ask, _ in wanted)
    names = [f"{ref}{branch}^{{commit}}" for branch in branches for ref, _ in _REFS]
    names += [f"{ref}{ask[1]}:{inside}" for ask, inside in wanted for ref, _ in _REFS]
    names = list(dict.fromkeys(names))
    asked = "".join(f"{name}\n" for name in names).encode("utf-8", "surrogateescape")
    done = run_git(top, ["cat-file", "--batch"], {"GIT_NO_LAZY_FETCH": "1"}, input=asked)
    if done.returncode != 0:
        return {ask: OnBranch(untold="git 이 파일을 읽지 못함") for ask, _ in wanted}
    objects = dict(zip(names, _objects(done.stdout, len(names)), strict=True))
    found = {}
    for ask, inside in wanted:
        branch = ask[1]
        ref, short = next(((r, s) for r, s in _REFS if objects[f"{r}{branch}^{{commit}}"]), ("", ""))
        if not ref:
            found[ask] = OnBranch(untold=f"`{branch}` 브랜치를 이 컴퓨터에 받아 둔 것이 없음")
            continue
        tip = objects[f"{ref}{branch}^{{commit}}"]
        assert tip is not None
        there = objects[f"{ref}{branch}:{inside}"]
        kind, blob, content = there or ("", "", b"")
        found[ask] = OnBranch(f"{short}{branch}@{tip[1][:7]}", blob if kind == "blob" else "", _text(content) if kind == "blob" else None)
    return found


def _objects(out: bytes, count: int) -> list[tuple[str, str, bytes] | None]:
    """(type, id, content) for each name that was asked, None for one that git does not have."""
    objects: list[tuple[str, str, bytes] | None] = []
    at = 0
    for _ in range(count):
        end = out.index(b"\n", at)
        head, at = out[at:end].split(b" "), end + 1
        if len(head) != 3 or not head[2].isdigit():  # `<name> missing`
            objects.append(None)
            continue
        size = int(head[2])
        objects.append((head[1].decode(), head[0].decode(), out[at:at + size]))
        at += size + 1
    return objects


def _text(content: bytes) -> str | None:
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return None
