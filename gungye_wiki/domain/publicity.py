"""Whether a push would bring a knowledge base into a repository that anyone can read."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.git_address import is_scheme, on_a_drive, parts_of
from gungye_wiki.domain.peers import PUBLIC as DECLARED
from gungye_wiki.domain.peers import identity_of

PUBLIC, NOT_PUBLIC, UNKNOWN = "public", "not public", "unknown"

# The owner's choice: when nobody can tell whether the repository is public, or what is pushed, the push stops until a person has answered.
UNKNOWN_STOPS = True

_GIT_ANSWER = "application/x-git-upload-pack-advertisement"


@dataclass(frozen=True)
class Address:
    """Where a push goes, without login. `ask` is "" when it has no form that can be asked about."""

    shown: str
    ask: str = ""
    guessed: bool = False  # the web address was made out of one for ssh or git: the web may live elsewhere


def address_of(pushed_to: str, windows: bool = False) -> Address | None:
    """None = a folder on this computer. Git's own rules tell a folder from a server."""
    helper, double, _ = pushed_to.partition("::")
    if double and is_scheme(helper):
        return Address(_without_login(pushed_to))  # another program brings it somewhere
    if "://" in pushed_to:
        if pushed_to.lower().startswith("file://"):
            return None
        if not (found := parts_of(pushed_to)):
            return Address(_without_login(pushed_to))
        web = found.scheme.startswith("http")
        return _web(found.scheme if web else "https", found.host + (f":{found.port}" if found.port and web else ""), found.path, not web)
    if windows and on_a_drive(pushed_to):
        return None
    before, colon, _ = pushed_to.partition(":")
    if not colon or "/" in before or (windows and "\\" in before):
        return None
    if not (found := parts_of(pushed_to)):
        return Address(_without_login(pushed_to))
    return _web("https", found.host, "/" + found.path.lstrip("/"), True)


def _web(scheme: str, host: str, path: str, guessed: bool) -> Address:
    address = _printable(f"{scheme}://{host.lower()}{path.rstrip('/')}")
    return Address(address, address, guessed)


def _without_login(text: str) -> str:
    """For an address that cannot be read: a login can only stand before an `@`."""
    scheme, _, rest = text.partition(":")
    behind = next((sign for sign in ("//", ":") if is_scheme(scheme) and rest.startswith(sign)), "")
    start = f"{scheme}:{behind}" if behind else ""
    return _printable(start + text[len(start):].rpartition("@")[2].partition("?")[0].partition("#")[0])


def _printable(text: str) -> str:
    return "".join(c if c.isprintable() else "\N{REPLACEMENT CHARACTER}" for c in text)


@dataclass(frozen=True)
class Seen:
    """What a server answered to a question without login. `status` 0 = there was no answer."""

    status: int = 0
    kind: str = ""
    elsewhere: bool = False  # it led to another server, and not to a repository there
    trouble: str = ""

    def __str__(self) -> str:
        if self.elsewhere:
            return f"{self.status}, leads to another server"
        return f"{self.status} {_printable(self.kind)[:60]}".strip() if self.status else self.trouble or "no answer"


def verdict(seen: Seen, guessed: bool = False) -> str:
    """A wrong "not public" is the one answer that hurts, so only a clear refusal gives it. At a guessed
    address "there is nothing here" says as much about the guess: only "log in first" counts there."""
    if seen.status == 200 and seen.kind.split(";")[0].strip().lower() == _GIT_ANSWER:
        return PUBLIC
    if seen.status == 401 or not guessed and (seen.status in (403, 404) or seen.elsewhere):
        return NOT_PUBLIC
    return UNKNOWN


def kb_configs(folder: Iterable[tuple[str, bool]], links: Collection[str] = ()) -> list[str]:
    """The `kb.toml` of a folder that is a KB: `dumps/` lies beside it. `folder`: names, and whether each is a folder.
    `links`: the names that lead elsewhere; `dumps` may, wherever that is. In any case, as macOS and Windows open them."""
    entries = list(folder)
    if not any((is_folder or name in links) and name.casefold() == "dumps" for name, is_folder in entries):
        return []
    return [name for name, is_folder in entries if not is_folder and name.casefold() == "kb.toml"]


def is_declared(config: Mapping[str, Any] | None) -> bool:
    """`config`: a kb.toml, None when it cannot be read. One with a mistake declares nothing."""
    return config is not None and identity_of(config.get("kb")).visibility == DECLARED


@dataclass(frozen=True)
class Commands:
    """The commands a person can go on with, ready to paste."""

    declare: Sequence[str]
    not_public: str


def stop_text(address: Address, folders: Sequence[str], found: str, seen: Seen, commands: Commands) -> str:
    """What the person at the terminal reads when a push was stopped, in both languages of the guide."""
    names = ", ".join(f"{_printable(folder)}/" if folder else "./" for folder in folders)
    declare = "\n".join(f"        {line}" for line in commands.declare)
    hint_ko = hint_en = ""
    if found == PUBLIC:
        what_ko = f"{address.shown} 는 누구나 읽을 수 있는 공개 저장소인데, 지식 베이스 {names} 는 공개라고 적혀 있지 않습니다."
        what_en = f"{address.shown} is a public repository, anyone can read it, and the knowledge base {names} is not declared public."
        first_ko = "서비스에서 저장소를 비공개로 바꾸고 다시 push 하세요."
        first_en = "make the repository private on the service, then push again."
    else:
        what_ko = f"{address.shown} 가 공개 저장소인지 알아내지 못했습니다({seen}). 지식 베이스 {names} 는 공개라고 적혀 있지 않습니다."
        what_en = f"could not find out whether {address.shown} is a public repository ({seen}). The knowledge base {names} is not declared public."
        first_ko = f"공개 저장소가 아닌 것을 알면 한 번만 답하세요. 다음부터는 묻지 않습니다:\n        {commands.not_public}"
        first_en = f"if you know that it is not public, say so once; it is not asked again:\n        {commands.not_public}"
        if "no secure connection" in seen.trouble:
            hint_ko = "\n참고: 사내 자가서명 인증서·프록시 환경이면 SSL_CERT_FILE에 사내 CA PEM을 지정하거나, 비공개 여부를 확인한 뒤 --not-public으로 등록하세요."
            hint_en = "\nNote: for a self-signed corporate CA or TLS proxy, set SSL_CERT_FILE to your CA PEM, or confirm it is private and run --not-public."
        elif address.guessed:
            hint_ko = "\n참고: SSH 주소는 HTTPS 경로로 추정 조회합니다. Bitbucket Data Center(/scm/)나 비표준 포트는 404·리다이렉트로 멈출 수 있으니 비공개 확인 후 --not-public으로 등록하세요."
            hint_en = "\nNote: SSH remotes are checked via a guessed HTTPS URL; services with /scm/ (such as Bitbucket Data Center) or custom ports may return 404/redirect—confirm it is private, then run --not-public."
    return f"""\
Gungye Wiki가 이 push를 멈췄습니다.
무엇: {what_ko}{hint_ko}
왜:   한 번 공개된 것은 되돌릴 수 없습니다. 오늘의 내용뿐 아니라 이력 전체가 올라갑니다.
할 일(하나만):
      {first_ko}
      누구나 읽어도 되는 내용이면 공개라고 적고 커밋한 뒤 다시 push 하세요:
{declare}
      이번 한 번만 알고 올리려면: git push --no-verify

Gungye Wiki stopped this push.
What: {what_en}{hint_en}
Why:  what was public once cannot be taken back; the whole history goes up, not only today's rows.
Do one:
      {first_en}
      if anyone may read it, declare it public, commit, and push again:
{declare}
      this once and knowingly: git push --no-verify"""


def unseen_text(address: Address, why: str, accept: Sequence[str], line: str) -> str:
    """The same when the pushed commits could not be looked at. `accept`: the commands that ask the user about the
    settings of this repository, `line`: what accepts them without a KB; neither when that is not what is in the way."""
    if accept:
        shown = "\n".join(f"        {command}" for command in accept)
        first_ko = f"터미널에서 직접 실행해 하나씩 보고 답한 뒤 다시 push 하세요:\n{shown}"
        first_en = f"run this yourself in a terminal, look at each one and answer, then push again:\n{shown}"
    elif line:
        first_ko = f"설정을 직접 본 뒤, 괜찮으면 아래 파일에 이 줄을 직접 넣고 다시 push 하세요:\n{line}"
        first_en = f"look at the settings yourself; if they are fine, add this line to this file yourself, then push again:\n{line}"
    else:
        first_ko = "위의 이유를 없앤 뒤 다시 push 하세요."
        first_en = "remove the reason above, then push again."
    reason = _printable((why.splitlines() or ["?"])[0])
    return f"""\
Gungye Wiki가 이 push를 멈췄습니다.
무엇: {address.shown} 로 무엇이 올라가는지 보지 못했습니다.
      {reason}
왜:   아무도 보지 못한 지식 베이스가 공개 저장소에 올라가면 되돌릴 수 없습니다.
할 일(하나만):
      {first_ko}
      이번 한 번만 알고 올리려면: git push --no-verify

Gungye Wiki stopped this push.
What: nobody could look at what goes up to {address.shown}.
      {reason}
Why:  a knowledge base that goes up to a public repository unseen cannot be taken back.
Do one:
      {first_en}
      this once and knowingly: git push --no-verify"""
