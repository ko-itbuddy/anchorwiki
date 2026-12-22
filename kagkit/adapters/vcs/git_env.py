"""The one place that starts git.

A folder that came from someone else brings git settings of its own, and git runs programs, sends
logins and opens other folders as they say. A list of dangerous settings always misses one. So a
repository is used only when its own settings hold nothing but what `_HARMLESS` names, and when
its git folder is its own. Anything else needs a line in the user's trust list (`trust.py`).
Looking at the settings starts nothing. The settings of the user (global, system, environment)
are theirs and go on working.

Values from a KB or a repository never become options: `_COMMANDS` holds the options that exist
here, and everything else is passed after `--end-of-options`.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from kagkit.adapters.vcs import git_facts
from kagkit.adapters.vcs.trust import how_to_trust, is_trusted, settings_dir, shown
from kagkit.domain.model import UntrustedRepositoryError

_REDIRECT_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
)
_SAFE_CONFIG = {
    # A bare repository committed inside a checkout can carry settings: never discover one.
    "safe.bareRepository": "explicit",
    "core.hooksPath": os.devnull,
    "core.fsmonitor": "false",
    "core.sparseCheckout": "false",
    "gc.auto": "0",  # it also prunes worktrees
    "maintenance.auto": "false",
    "log.showSignature": "false",  # starts gpg
    "log.follow": "false",
    "log.diffMerges": "separate",  # what `log -m` means
    # Settings given here do not reach git inside a submodule, and its own settings are not checked.
    "submodule.recurse": "false",
    "fetch.recurseSubmodules": "false",
}
_TELLING = threading.Lock()
_PROTOCOLS = "file:git:http:https:ssh"

# Command -> (options always given, further options that may be given). An option that is not here
# is refused, so no value can turn into one.
_COMMANDS: dict[str, tuple[tuple[str, ...], frozenset[str]]] = {
    "cat-file": ((), frozenset({"-e", "blob", "--batch", "--batch-check=%(objecttype) %(objectname)"})),
    "config": ((), frozenset({"--get"})),
    "fetch": (("--no-recurse-submodules",), frozenset({"--quiet", "--no-prune", "--no-tags", "--refmap="})),
    "log": (
        ("--no-ext-diff", "--no-textconv"),
        frozenset({
            "-1", "-n30", "-m", "-p", "-z", "--all", "--full-history", "--name-only", "--no-color", "--no-renames",
            "--first-parent", "--raw", "--no-abbrev", "--format=%x01%H", "--format=%H", "--format=%cI", "--format=%x00", "--pretty=format:__COMMIT__%h",
        }),
    ),
    "ls-files": ((), frozenset({"-z"})),
    "ls-remote": ((), frozenset({"--symref"})),
    "ls-tree": ((), frozenset({"-r", "-z", "--name-only"})),
    "merge-base": ((), frozenset({"--is-ancestor"})),
    "remote": ((), frozenset()),
    # rev-parse repeats `--end-of-options` in its answer unless it has to verify one name.
    "rev-parse": (("--verify",), frozenset({"--quiet", "--is-shallow-repository", "--symbolic-full-name"})),
    "rev-list": ((), frozenset({"--count"})),
    # Git would run the filters of a submodule by the settings of that submodule.
    "status": (("--ignore-submodules=all",), frozenset({"--porcelain"})),
    "symbolic-ref": ((), frozenset({"--quiet", "--short"})),
    "worktree add": ((), frozenset({"--quiet", "--detach"})),
    "worktree remove": ((), frozenset({"--force"})),
}
_ASKS_ALONE = {("rev-parse", "--show-toplevel"), ("rev-parse", "--git-common-dir"), ("rev-parse", "--is-shallow-repository")}

_NAME = r"(?!-)[^\0-\x20\x7f~^:?*\[\\]+"  # of a remote or a branch, in any script: never an option
_BOOL = r"true|false|yes|no|on|off|0|1|"
_ANY = r"[^\0]*"
_REMOTE_ADDRESS = (
    r"(?:https?|ssh|git)://(?:(?!-)[^/@\s]*@)?[A-Za-z0-9\[][^/\s\\]*(?:/[^\0-\x1f]*)?"
    r"|(?:(?!-)[\w.+-]+@)?[A-Za-z0-9][\w.-]+:(?!:|//)[^\0-\x1f]*"  # user@host:path; no `C:\path`, `file://` or `helper::`
)
_LFS = "git-lfs (?:clean -- %f|smudge (?:--skip )?-- %f|filter-process(?: --skip)?)"
# Key -> the values it may have without a question. Both must match in full.
_HARMLESS: tuple[tuple[str, str], ...] = (
    # Written by `git init` and `git clone`, also for shallow, sparse and partial clones.
    (r"core\.repositoryformatversion", r"[01]"),
    (r"core\.(?:filemode|bare|symlinks|ignorecase|precomposeunicode|logallrefupdates)", _BOOL + "|always"),
    (r"core\.sparsecheckout(?:cone)?", _BOOL),  # switched off by `_SAFE_CONFIG`
    (r"index\.sparse", _BOOL),  # the form of the index
    (r"extensions\.(?:worktreeconfig|relativeworktrees|preciousobjects|noop)", _BOOL),
    (r"extensions\.objectformat", "sha1|sha256"),
    (r"extensions\.refstorage", "files|reftable"),
    (r"extensions\.partialclone", _NAME),
    (rf"remote\.{_NAME}\.url", _REMOTE_ADDRESS),
    (rf"remote\.{_NAME}\.pushurl", _ANY),  # nothing is ever pushed; people write "DISABLED" here
    (rf"remote\.{_NAME}\.(?:fetch|push)", r"[+^]?(?!-)[^\0-\x20\x7f~^:?\[\\]+(?::(?!-)[^\0-\x20\x7f~^:?\[\\]+)?"),
    (rf"remote\.{_NAME}\.(?:promisor|prune|prunetags|mirror|skipfetchall|skipdefaultupdate)", _BOOL),
    (rf"remote\.{_NAME}\.partialclonefilter", r"[a-z]+:[A-Za-z0-9:=+]+"),
    (rf"remote\.{_NAME}\.(?:tagopt|followremotehead)", r"[A-Za-z-]*"),
    (r"branch\..+\.(?:remote|pushremote)", rf"\.|{_NAME}|{_REMOTE_ADDRESS}"),  # an address: `gh pr checkout`
    (r"branch\..+\.merge", rf"refs/{_NAME}"),
    (r"branch\..+\.rebase", _BOOL + "|merges|interactive"),
    # Submodules are never read, updated or fetched.
    (r"submodule\.active", _ANY),
    (r"submodule\..+\.(?:url|active|branch)", _ANY),
    (r"submodule\..+\.update", "checkout|rebase|merge|none"),
    # Names and habits for committing, pushing, pulling and merging, which is never done here.
    (r"user\.(?:name|email|signingkey)", _ANY),
    (r"(?:commit|tag)\.gpgsign", _BOOL),
    (r"push\.(?:default|autosetupremote|followtags)", "[a-z]*"),
    (r"pull\.(?:rebase|ff)", "[a-z]*"),
    (r"(?:fetch\.prune|rebase\.auto(?:stash|squash)|rerere\.enabled)", _BOOL),
    (r"merge\.conflictstyle", "[a-z0-9]*"),
    (r"init\.defaultbranch", _ANY),
    # How git itself turns line ends and long names; no program takes part.
    (r"core\.(?:autocrlf|safecrlf|longpaths|quotepath|untrackedcache)", _BOOL + "|input|warn|keep"),
    (r"core\.eol", "lf|crlf|native"),
    # Switched off by `_SAFE_CONFIG`: husky writes the first, `git maintenance` and scalar the others.
    (r"core\.hookspath", _ANY),
    (r"core\.fsmonitor", _BOOL),
    (r"gc\.auto", "[0-9]*"),
    (r"maintenance\.(?:auto|strategy)", "[a-z]*"),
    # What `git lfs install --local` and git-lfs itself write.
    (r"filter\.lfs\.(?:clean|smudge|process)", _LFS),
    (r"filter\.lfs\.required", _BOOL),
    (r"lfs\.repositoryformatversion", "[01]"),
    (r"lfs\.https?://[^\s]+\.access", "basic|none|negotiate|ntlm"),
    # Notes of editors and of the GitHub command line; git does not know them.
    (r"branch\..+\.(?:vscode-merge-base|gh-merge-base|github-pr-owner-number|gk-[a-z-]+|description)", _ANY),
    (rf"remote\.{_NAME}\.gh-resolved", _ANY),
)
_HARMLESS_RE = tuple(
    (re.compile(key, re.IGNORECASE | re.DOTALL), re.compile(value, re.DOTALL)) for key, value in _HARMLESS
)
_PROTOCOL_KEY = re.compile(r"protocol\..*", re.IGNORECASE | re.DOTALL)
_REMOTE_KEY = re.compile(rf"remote\.({_NAME})\.(url|promisor)", re.IGNORECASE)


@dataclass(frozen=True)
class _Repository:
    folder: Path  # the folder a trust line names
    addresses: dict[str, str]  # remote -> its address in the settings of the repository
    trusted: bool
    lazy: bool  # a partial clone: reading may fetch
    own_protocols: bool  # the user has rules for protocols


def git_env() -> dict[str, str]:
    """A commit id must always mean the same files and history: no replaced objects, no grafts."""
    env = {k: v for k, v in os.environ.items() if k not in _REDIRECT_VARS}
    env.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.path.join(os.devnull, "none"))
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_LITERAL_PATHSPECS="1")
    return env


def _program() -> str:
    """Windows looks for a program in the current folder first, which may be the foreign one."""
    if os.name == "nt":
        for folder in os.get_exec_path():
            if os.path.isabs(folder) and os.path.isfile(found := os.path.join(folder, "git.exe")):
                return found
        raise FileNotFoundError("git.exe is not on PATH")
    return "git"


def _command(args: list[str]) -> list[str]:
    config = [part for key, value in _SAFE_CONFIG.items() for part in ("-c", f"{key}={value}")]
    return [_program(), "--no-pager", *config, *args]


def _checked(args: list[str]) -> list[str]:
    """The arguments with every value behind `--end-of-options`."""
    words = 2 if args[0] == "worktree" else 1
    name = " ".join(args[:words])
    if name not in _COMMANDS:
        raise ValueError(f"git {shown(name)} is not a command used here")
    always, known = _COMMANDS[name]
    rest = args[words:]
    if tuple(args) in _ASKS_ALONE:
        return list(args)
    if any("\0" in value for value in rest):
        raise ValueError(f"git {name}: a value holds a zero byte")
    cut = rest.index("--") if "--" in rest else len(rest)
    options = 0
    while options < cut and rest[options] in known:
        options += 1
    values, paths = rest[options:cut], rest[cut:]
    if any(value.startswith("-") for value in values):
        raise ValueError(f"git {name}: {shown(next(v for v in values if v.startswith('-')))!r} is not a value")
    end = ["--end-of-options"] if values else []
    return [*args[:words], *always, *rest[:options], *end, *values, *paths]


def run_git(cwd: Path | str, args: list[str], env: dict[str, str] | None = None, **how: Any) -> subprocess.CompletedProcess[Any]:
    """Run git in `cwd`, unless that repository holds something the user has not accepted."""
    command, given = _prepared(cwd, args)
    return subprocess.run(command, cwd=str(cwd), env={**given, **(env or {})}, capture_output=True, check=False, **how)


@contextmanager
def stream_git(cwd: Path | str, args: list[str]) -> Iterator[IO[bytes]]:
    """The same for a long answer: its output as it comes. Git is stopped when the block ends."""
    command, given = _prepared(cwd, args)
    with subprocess.Popen(
        command, cwd=str(cwd), env=given, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as process:
        assert process.stdout is not None
        try:
            yield process.stdout
        finally:
            process.kill()


def _prepared(cwd: Path | str, args: list[str]) -> tuple[list[str], dict[str, str]]:
    command = _command(_checked(args))
    repo = git_facts.once(("git-trust", str(cwd)), lambda: _examine(Path(cwd)))
    given = git_env()
    if repo is not None:
        if not (repo.trusted or repo.own_protocols):
            given.setdefault("GIT_ALLOW_PROTOCOL", _PROTOCOLS)
        if repo.lazy or args[0] in ("fetch", "ls-remote"):
            _tell_first_contact(repo)
    return command, given


def _examine(cwd: Path) -> _Repository | None:
    """None outside a repository."""
    listed = _ask(cwd, "config", "--list", "--show-scope", "-z")
    if listed.returncode != 0:
        raise UntrustedRepositoryError(
            f"git could not list its settings in {shown(cwd)} (exit {listed.returncode}); git 2.30 or newer is needed"
        )
    parts = listed.stdout.split("\0")
    entries = [(scope, *entry.partition("\n")[::2]) for scope, entry in zip(parts[::2], parts[1::2])]
    own = [(key, value) for scope, key, value in entries if scope not in ("system", "global", "command")]
    where = _ask(cwd, "rev-parse", "--show-toplevel", "--absolute-git-dir", "--git-common-dir")
    lines = where.stdout.removesuffix("\n").split("\n")
    if where.returncode != 0 or len(lines) != 3:
        if own or where.returncode == 0:
            raise UntrustedRepositoryError(
                f"git was not started in {shown(cwd)}: this is not an ordinary checkout ({shown(where.stderr.strip(), 200)})"
            )
        return None
    top, git_dir = Path(lines[0]).resolve(), Path(lines[1])
    common = (cwd / lines[2]).resolve()
    folder = top if git_dir.resolve() == common else common.parent if common.name == ".git" else common
    odd = {}
    for key, value in own:
        if key.lower() == "core.worktree" and _is_checkout_of((common / value).resolve(), common):
            folder = (common / value).resolve()  # a submodule: the settings and the checkout name each other
        elif not any(k.fullmatch(key) and v.fullmatch(value) for k, v in _HARMLESS_RE):
            odd[f"{key}={value}"] = key
    odd.update({fact: fact for fact in _odd_places(top, git_dir, common)})
    trusted = bool(odd) and is_trusted(folder, odd)
    if odd and not trusted:
        names = sorted(set(odd.values()))
        more = f" and {len(names) - 5} more" if len(names) > 5 else ""
        raise UntrustedRepositoryError(
            f"git was not started in {shown(folder, 400)}: the folder holds git settings that a plain clone does not "
            f"have ({', '.join(shown(name) for name in names[:5])}{more}). Such settings can start programs, "
            "send logins elsewhere or open other folders. If someone else gave you this folder, clone the repository "
            f"yourself instead. If you made the settings (a deploy key, a login helper, a filter): "
            f"{how_to_trust(folder, odd)}"
        )
    found = [(m, value) for key, value in own if (m := _REMOTE_KEY.fullmatch(key))]
    return _Repository(
        folder,
        {m.group(1): value for m, value in found if m.group(2).lower() == "url"},
        trusted,
        lazy=any(m.group(2).lower() == "promisor" for m, _ in found),
        own_protocols=any(_PROTOCOL_KEY.fullmatch(key) for _, key, _ in entries),
    )


def _is_checkout_of(checkout: Path, git_dir: Path) -> bool:
    try:
        said = (checkout / ".git").read_text(encoding="utf-8").rstrip("\n")
    except (OSError, UnicodeDecodeError):
        return False
    return said.startswith("gitdir: ") and (checkout / said.removeprefix("gitdir: ")).resolve() == git_dir


def _odd_places(top: Path, git_dir: Path, common: Path) -> list[str]:
    """Ways in which the git folder is not the folder's own: pointers, links, borrowed objects."""
    odd = []
    entry, real = top / ".git", git_dir.resolve()
    if entry.is_symlink() or not (entry.is_dir() and entry.resolve() == real or _points_back(real, entry)):
        odd.append(f".git leads to {real}")
    linked = real.parent.name == "worktrees" and real.parent.parent == common and _points_back(real, entry)
    if common != real and not linked:
        odd.append(f"commondir leads to {common}")
    for name in ("alternates", "http-alternates"):
        try:
            lines = (common / "objects" / "info" / name).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        odd += [f"objects/info/{name} leads to {line}" for line in lines if line and not line.startswith("#")]
    for place in {real, common}:
        odd += [f".git/{link.relative_to(place).as_posix()} leads to {link.resolve()}" for link in _links_out(place)]
    return odd


def _points_back(git_dir: Path, entry: Path) -> bool:
    """A linked worktree or a submodule: the repository it leads to names this checkout itself."""
    if not entry.is_file():
        return False
    try:
        back = (git_dir / "gitdir").read_text(encoding="utf-8").rstrip("\n")
        return (git_dir / back).resolve() == entry.resolve()
    except (OSError, UnicodeDecodeError):
        pass
    said = _ask(git_dir, "config", "--file", str(git_dir / "config"), "--get", "core.worktree").stdout.rstrip("\n")
    return bool(said) and (git_dir / said).resolve() == entry.parent.resolve()


def _links_out(git_dir: Path) -> list[Path]:
    """Links below the git folder that lead out of it. Git would read and write through them."""
    found, waiting = [], [git_dir]
    while waiting:
        folder = waiting.pop()
        for entry in os.scandir(folder):
            if entry.is_symlink():
                if not Path(entry.path).resolve().is_relative_to(git_dir):
                    found.append(Path(entry.path))
            elif entry.is_dir(follow_symlinks=False) and not (folder == git_dir and entry.name == "modules"):
                waiting.append(Path(entry.path))
    return sorted(found)


def _ask(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Only for questions that start nothing, whatever the settings say."""
    return subprocess.run(
        _command(list(args)), cwd=str(cwd), env=git_env(), capture_output=True, check=False,
        text=True, encoding="utf-8", errors="surrogateescape",
    )


def not_accepted(cwd: Path, facts: list[str]) -> str:
    """How the user can accept something else found in this repository; "" when they did."""
    repo = git_facts.once(("git-trust", str(cwd)), lambda: _examine(cwd))
    folder = repo.folder if repo is not None else cwd
    return "" if is_trusted(folder, facts) else how_to_trust(folder, facts)


def _host(address: str) -> str:
    rest = address.partition("://")[2] or address.partition(":")[0]
    return rest.partition("/")[0].rpartition("@")[2]


def _tell_first_contact(repo: _Repository) -> None:
    """Opening a KB contacts the addresses its folders name. Say which, once for each folder."""
    if repo.trusted:
        return
    with _TELLING:  # remotes are asked from several threads
        _tell_new_hosts(repo)


def _tell_new_hosts(repo: _Repository) -> None:
    seen = settings_dir() / "contacted-hosts.txt"
    try:
        known = set(seen.read_text(encoding="utf-8").splitlines())
    except (OSError, UnicodeDecodeError):
        known = set()
    fresh = sorted({f"{shown(_host(a))} {shown(repo.folder, 400)}" for a in repo.addresses.values()} - known)
    for line in fresh:
        host, _, folder = line.partition(" ")
        print(f"NOTE first contact with {host}: the git settings in {folder} name this address", file=sys.stderr, flush=True)
    if fresh:
        try:
            seen.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with seen.open("a", encoding="utf-8") as out:
                out.write("".join(f"{line}\n" for line in fresh))
        except OSError:
            pass  # it is said again next time
