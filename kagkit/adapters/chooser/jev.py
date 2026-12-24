"""Jev, a classification service of TypeSafe, chooses among the keywords that are there. Off unless the user of
this computer turns it on in their own settings; a knowledge base has no say in it.

Request and answer: https://docs.typesafe.ai/api/system-one.md
"""

from __future__ import annotations

import json
import os
import time
import tomllib
from collections.abc import Callable, Iterator, Sequence
from typing import TYPE_CHECKING, Any

from kagkit.adapters.vcs.trust import only_mine, settings_dir
from kagkit.domain.keyword_choice import NONE, SAYS_NOTHING, UNSURE, Answer, Question
from kagkit.domain.peers import PUBLIC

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

SECONDS = 10  # for one request
ALL_SECONDS = 30  # for all of them
MOST_BYTES = 1 << 20  # of one answer
MOST_OPTIONS_IN_ONE = 3000  # in one request, over all its questions


def jev_of_this_user(visibility: Callable[[], str]) -> tuple[JevChooser | None, str]:
    """(the chooser, "") when the user turned it on and this knowledge base may be asked about; else (None, why).
    No reason is given when it is simply off."""
    file = settings_dir() / SETTING
    try:
        if not (only_mine(file) and only_mine(file.parent)):
            return None, f"others can write to {file} or its folder, so it does not count and nothing was sent"
        use = tomllib.loads(file.read_text(encoding="utf-8")).get("use")
    except FileNotFoundError:
        return None, ""
    except (OSError, ValueError):
        return None, f"{file} cannot be read, so nothing was sent"
    if use != "jev":
        return None, f'{file} does not say use = "jev", so nothing was sent'
    if visibility() != PUBLIC:
        return None, "Jev is on, but this knowledge base does not say that it is public, so nothing was sent"
    key = os.environ.get(KEY_NAME, "").strip()
    if not key:
        return None, f"Jev is on, but {KEY_NAME} is not set, so nothing was sent"
    if not (key.isascii() and key.isprintable() and " " not in key):
        return None, f"Jev is on, but {KEY_NAME} holds no usable key, so nothing was sent"
    return JevChooser(key), ""


class JevChooser:
    name = "Jev"
    most_options = 254  # and "none"
    most_questions = 200

    def __init__(self, key: str) -> None:
        self._key = key
        self.problem = ""  # why some words got no answer; never holds the key

    def choose(self, questions: Sequence[Question]) -> list[Answer]:
        """The answers that can be used. A word without one stays open; after a failure nothing more is asked."""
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
        with _opener().open(request, timeout=_left(until)) as answer:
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


def _opener() -> OpenerDirector:
    """Only https, and no redirect is followed: one is an error like any other answer that is not 200."""
    from urllib import request

    opener = request.OpenerDirector()
    for handler in (request.ProxyHandler, request.UnknownHandler, request.HTTPSHandler,
                    request.HTTPDefaultErrorHandler, request.HTTPErrorProcessor):
        opener.add_handler(handler())
    return opener


def _kind(exc: Exception) -> str:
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
    for question in questions:
        if some and sum(len(q.options) for q in (*some, question)) > MOST_OPTIONS_IN_ONE:
            yield some
            some = []
        some.append(question)
    if some:
        yield some


def _body(questions: Sequence[Question]) -> dict[str, Any]:
    """The word and the names of the keywords, nothing else of a question."""
    return {"model": MODEL, "state": STATE, "questions": {
        f"w{at}": {
            "type": "choice",
            "instructions": ASKED.format(word=q.word),
            "criteria": {**{key: key.replace("_", " ") for key in _options(q)}, NONE: NONE_OF_THEM},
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
        if isinstance(choice, str) and choice in (*_options(question), NONE) and isinstance(sure, (int, float)) and not isinstance(sure, bool) and 0 <= sure <= 1:
            found.append(Answer(question.word, choice, float(sure)))
    return found
