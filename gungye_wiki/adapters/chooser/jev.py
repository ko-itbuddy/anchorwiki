"""Jev, a classification service of TypeSafe, chooses among the keywords that are there. Off unless the user of
this computer turns it on in their own settings; a knowledge base has no say in it.

Request and answer: https://docs.typesafe.ai/api/system-one.md
"""

from __future__ import annotations

import fnmatch
import json
import os
import socket
import ssl
import time
import tomllib
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gungye_wiki.adapters.system.home_place import expanded_path
from gungye_wiki.adapters.vcs.trust import only_mine, settings_dir
from gungye_wiki.domain.keyword_choice import NONE, SAYS_NOTHING, UNSURE, Answer, Question
from gungye_wiki.domain.peers import PUBLIC

if TYPE_CHECKING:
    from urllib.request import OpenerDirector

ADDRESS = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-latest"
KEY_NAME = "TYPESAFE_API_KEY"
SETTING = "keyword-chooser.toml"
WHAT_LEAVES = ("Jev is on: words of names and names of keywords go to api.typesafe.ai; no code, path, id or text, "
               "and no word that looks like a key or personal data")

# What the service reads beside the word and the names of the keywords.
STATE = "Words out of the names in one software project, and the subjects of that project."
ASKED = 'Which subject does the word "{word}" mean? Choose a subject only if the word means the same or is a usual word for it.'
NONE_OF_THEM = "None of these subjects, or the word has several meanings"
NO_SUBJECT = "The word says nothing about any subject, such as a generic operation"

SECONDS = 10  # for one request
ALL_SECONDS = 30  # for all of them
MOST_BYTES = 1 << 20  # of one answer
MOST_OPTIONS_IN_ONE = 3000  # in one request, over all its questions


def _string_list(raw: Any) -> tuple[str, ...] | None:
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(item, str) and item.strip() for item in raw):
        return None
    return tuple(item.strip() for item in raw)


def _matches(patterns: Sequence[str], candidates: Sequence[str]) -> bool:
    for cand in candidates:
        low = cand.strip().lower()
        if not low:
            continue
        if any(fnmatch.fnmatchcase(low, pat.lower()) for pat in patterns):
            return True
    return False


def jev_of_this_user(
    visibility: Callable[[], str],
    *,
    names: Sequence[str] = (),
    places: Sequence[str] = (),
) -> tuple[JevChooser | None, str]:
    """(the chooser, "") when the user turned it on and this knowledge base may be asked about; else (None, why).
    No reason is given when it is simply off."""
    file = settings_dir() / SETTING
    cfg, why = _read_chooser_cfg()
    if cfg is None:
        return None, why
    if cfg.get("use") != "jev":
        return None, f'{file} does not say use = "jev", so nothing was sent'
    allow_private = cfg.get("allow_private", False)
    if not isinstance(allow_private, bool):
        return None, f"{file} has an invalid allow_private value, so nothing was sent"
    allow_kbs = _string_list(cfg.get("allow_kbs"))
    if allow_kbs is None:
        return None, f"{file} has an invalid allow_kbs list, so nothing was sent"
    deny_kbs = _string_list(cfg.get("deny_kbs"))
    if deny_kbs is None:
        return None, f"{file} has an invalid deny_kbs list, so nothing was sent"
    if deny_kbs and _matches(deny_kbs, (*names, *places)):
        return None, f"Jev is on, but this knowledge base is excluded by deny_kbs in {file}, so nothing was sent"
    if visibility() != PUBLIC and not (allow_private or (allow_kbs and _matches(allow_kbs, names))):
        return (
            None,
            "Jev is on, but this knowledge base does not say that it is public "
            "(set allow_private = true or allow_kbs in keyword-chooser.toml to opt in), so nothing was sent",
        )
    key = os.environ.get(KEY_NAME, "").strip()
    if not key:
        return None, f"Jev is on, but {KEY_NAME} is not set, so nothing was sent"
    if not (key.isascii() and key.isprintable() and " " not in key):
        return None, f"Jev is on, but {KEY_NAME} holds no usable key, so nothing was sent"
    ca_file, problem = _ca_file(cfg)
    return (None, problem) if problem else (JevChooser(key, ca_file), "")


def _ca_file(cfg: dict[str, Any]) -> tuple[str, str]:
    value = cfg.get("ca_file", "")
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return "", ""
        try:
            path = expanded_path(cleaned)
            if not path.is_absolute():
                path = settings_dir() / path
            if path.is_file():
                return str(path), ""
        except (OSError, RuntimeError, ValueError):
            pass
    return "", f"ca_file in {SETTING} must name a CA certificate file"


def jev_tls_settings() -> tuple[str, str] | None:
    cfg, _ = _read_chooser_cfg()
    return _ca_file(cfg) if cfg and cfg.get("use") == "jev" else None


def check_jev_tls(ca_file: str = "") -> str:
    """Verify only the TLS handshake. No HTTP request or authorization header."""
    host = "api.typesafe.ai"
    try:
        ctx = ssl.create_default_context(cafile=ca_file or None)
        with socket.create_connection((host, 443), timeout=5) as tcp:
            with ctx.wrap_socket(tcp, server_hostname=host):
                return ""
    except (OSError, ValueError) as exc:
        return _kind(exc)


def _read_chooser_cfg() -> tuple[dict[str, Any] | None, str]:
    file = settings_dir() / SETTING
    try:
        if not (only_mine(file) and only_mine(file.parent)):
            return None, f"others can write to {file} or its folder, so it does not count and nothing was sent"
        return tomllib.loads(file.read_text(encoding="utf-8")), ""
    except FileNotFoundError:
        return None, ""
    except (OSError, ValueError):
        return None, f"{file} cannot be read, so nothing was sent"


def cli_chooser_of_this_user(
    visibility: Callable[[], str],
    *,
    names: Sequence[str] = (),
    places: Sequence[str] = (),
    explicit_cli: str = "",
    explicit_model: str = "",
) -> tuple[tuple[str, str] | None, str]:
    """Gate read-only `codex`/`agy` keyword automation with opt-in, privacy, and `deny_kbs` checks."""
    file = settings_dir() / SETTING
    cfg, err = _read_chooser_cfg()
    if err:
        return None, err
    allow_private = False
    allow_kbs: tuple[str, ...] = ()
    deny_kbs: tuple[str, ...] = ()
    cfg_model = ""
    if cfg is not None:
        raw_allow_private = cfg.get("allow_private", False)
        if not isinstance(raw_allow_private, bool):
            return None, f"{file} has an invalid allow_private value, so nothing was sent"
        allow_private = raw_allow_private
        parsed_allow = _string_list(cfg.get("allow_kbs"))
        if parsed_allow is None:
            return None, f"{file} has an invalid allow_kbs list, so nothing was sent"
        allow_kbs = parsed_allow
        parsed_deny = _string_list(cfg.get("deny_kbs"))
        if parsed_deny is None:
            return None, f"{file} has an invalid deny_kbs list, so nothing was sent"
        deny_kbs = parsed_deny
        raw_model = cfg.get("auto_model", "")
        if not isinstance(raw_model, str):
            return None, f"{file} has an invalid auto_model value, so nothing was sent"
        cfg_model = raw_model.strip()
        if deny_kbs and _matches(deny_kbs, (*names, *places)):
            return None, f"automated keyword CLI excluded by deny_kbs in {file}, so nothing was sent"
    chosen = explicit_cli.strip().lower()
    model = explicit_model.strip()
    if chosen:
        if chosen not in ("codex", "agy"):
            return None, f"unsupported keyword CLI {chosen!r}"
        who = f"CLI {chosen!r} was asked for"
    else:
        if cfg is None:
            return None, ""
        raw_cli = cfg.get("auto_cli")
        if raw_cli is None:
            return None, ""
        if not isinstance(raw_cli, str) or raw_cli.strip().lower() not in ("codex", "agy"):
            return None, f"{file} has an invalid auto_cli value, so nothing was sent"
        chosen = raw_cli.strip().lower()
        model = model or cfg_model
        who = "auto_cli is set"
    if visibility() != PUBLIC and not (allow_private or (allow_kbs and _matches(allow_kbs, names))):
        return (
            None,
            f"{who}, but this knowledge base is not public "
            "(set allow_private = true or allow_kbs in keyword-chooser.toml to opt in), so nothing was sent",
        )
    return (chosen, model), ""


def jev_enabled() -> bool:
    """Only the user's own settings can enable Jev."""
    cfg, _ = _read_chooser_cfg()
    return cfg is not None and cfg.get("use") == "jev"


def word_auto_enabled() -> bool:
    """True when user-local `keyword-chooser.toml` turns on Jev or an automated keyword CLI."""
    cfg, _ = _read_chooser_cfg()
    if cfg is None:
        return False
    raw_cli = cfg.get("auto_cli")
    has_cli = isinstance(raw_cli, str) and raw_cli.strip().lower() in ("codex", "agy")
    return cfg.get("use") == "jev" or has_cli


class JevChooser:
    name = "Jev"
    most_options = 254  # and two fixed choices
    most_questions = 200

    def __init__(self, key: str, ca_file: str = "") -> None:
        self._ca_file = ca_file
        self._key = key
        self.problem = ""  # why some words got no answer; never holds the key

    def choose(self, questions: Sequence[Question]) -> list[Answer]:
        """The answers that can be used. A word without one stays open; after a failure nothing more is asked."""
        self.problem = ""
        until = time.monotonic() + ALL_SECONDS
        answers: list[Answer] = []
        for some in _requests(questions):
            try:
                answers += _answers(some, self._post(_body(some), until))
            except Exception as exc:  # noqa: BLE001 - the text of an error may hold a header, so only its kind is told
                self.problem = f"Jev gave no answer ({_kind(exc)}); the words stay open"
                break
        return answers

    def _post(self, body: dict[str, Any], until: float) -> Any:
        from urllib.request import Request

        until = min(until, time.monotonic() + SECONDS)
        request = Request(ADDRESS, json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST")
        request.add_header("Content-Type", "application/json")
        request.add_unredirected_header("Authorization", f"Bearer {self._key}")
        with _opener(self._ca_file).open(request, timeout=_left(until)) as answer:
            data = b""
            while part := answer.read1(1 << 16):
                data += part
                if len(data) > MOST_BYTES:
                    raise ValueError("too long")
                _left(until)
        return json.loads(data)


def _left(until: float) -> float:
    if (seconds := until - time.monotonic()) <= 0:
        raise TimeoutError
    return seconds


def _opener(ca_file: str = "") -> OpenerDirector:
    """Only https, and no redirect is followed: one is an error like any other answer that is not 200."""
    from urllib import request

    opener = request.OpenerDirector()
    ctx = ssl.create_default_context(cafile=ca_file or None)
    opener.add_handler(request.HTTPSHandler(context=ctx))
    for handler in (request.ProxyHandler, request.UnknownHandler,
                    request.HTTPDefaultErrorHandler, request.HTTPErrorProcessor):
        opener.add_handler(handler())
    return opener


def _kind(exc: Exception) -> str:
    if isinstance(exc, ssl.SSLCertVerificationError) or isinstance(getattr(exc, "reason", None), ssl.SSLCertVerificationError):
        return "certificate verify failed (company TLS inspection?): set ca_file in keyword-chooser.toml or SSL_CERT_FILE"
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        exc.close()  # type: ignore[attr-defined]
        return f"it answered {code}" + (f": {KEY_NAME} is wrong or expired" if code == 401 else "")
    if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
        return "not in time"
    return type(exc).__name__


def _options(question: Question) -> list[str]:
    """A keyword that is called like a fixed answer cannot be told from it."""
    return [key for key in question.options if key not in (NONE, UNSURE, SAYS_NOTHING)]


def _requests(questions: Sequence[Question]) -> Iterator[list[Question]]:
    some: list[Question] = []
    criteria_count = 0
    for question in questions:
        count = len(_options(question)) + 2
        if some and (len(some) >= JevChooser.most_questions or criteria_count + count > MOST_OPTIONS_IN_ONE):
            yield some
            some = []
            criteria_count = 0
        some.append(question)
        criteria_count += count
    if some:
        yield some


def _body(questions: Sequence[Question]) -> dict[str, Any]:
    """The word and the names of the keywords, nothing else of a question."""
    return {"model": MODEL, "state": STATE, "questions": {
        f"w{at}": {
            "type": "choice",
            "instructions": ASKED.format(word=q.word),
            "criteria": {**{key: key.replace("_", " ") for key in _options(q)}, NONE: NONE_OF_THEM, SAYS_NOTHING: NO_SUBJECT},
        }
        for at, q in enumerate(questions)
    }}


def _answers(questions: Sequence[Question], said: Any) -> list[Answer]:
    given = said["answers"]
    if not isinstance(given, dict):
        raise ValueError("no answers")
    found = []
    for at, question in enumerate(questions):
        one = given.get(f"w{at}")
        if not isinstance(one, dict):
            continue
        choice, sure = one.get("choice"), one.get("confidence")
        if isinstance(choice, str) and choice in (*_options(question), NONE, SAYS_NOTHING) and isinstance(sure, (int, float)) and not isinstance(sure, bool) and 0 <= sure <= 1:
            found.append(Answer(question.word, choice, float(sure)))
    return found
