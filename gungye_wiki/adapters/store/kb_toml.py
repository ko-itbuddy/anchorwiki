"""What a `kb.toml` says, checked by one model.

A value that cannot be meant is a ValueError in our own words. A key that nobody reads is never an error, because
an older program must open a newer wiki: it is named, with the place where it would be read.
"""

from __future__ import annotations

import difflib
from collections.abc import Mapping
from dataclasses import fields
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from gungye_wiki.domain.model import KBConfig
from gungye_wiki.domain.peers import Identity, identity_of, identity_problems
from gungye_wiki.domain.personal_data import read_settings
from gungye_wiki.domain.told import one_line


def _one_line(text: str) -> str:
    if not text.isprintable():
        raise ValueError
    return text.strip()


def _filled(text: str) -> str:
    if not text.strip():
        raise ValueError
    return text


class _Values(BaseModel):
    model_config = ConfigDict(strict=True)

    follow: list[Annotated[str, AfterValidator(_filled)]] = Field(default_factory=list)


_Folder = Annotated[str, AfterValidator(_filled)]
_Reason = Annotated[str, AfterValidator(_filled)]


class _Binding(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    server: _Folder
    prefix: str = ""


class _SourceMap(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    bindings: dict[_Folder, _Binding] = Field(default_factory=dict)


class _Dumps(BaseModel):
    model_config = ConfigDict(strict=True)

    compression: Literal["none", "gzip", "zstd"] = "none"
    store_doc_passages: bool = True


class _Check(BaseModel):
    model_config = ConfigDict(strict=True)

    defer_promotion: str = ""  # only a person writes it: the guards refuse an AI's edit


class _OpenByName(BaseModel):
    model_config = ConfigDict(strict=True)

    source: str
    reason: str = ""  # only a person writes these: the guards refuse an AI's edit


class _KbToml(BaseModel):
    """The keys above the first table, and the tables. Of several wrong values the first in this order is told."""

    model_config = ConfigDict(strict=True, validate_default=True)

    fallback_ok: dict[str, str] = Field(default_factory=dict)
    own_reader: dict[str, _Reason] = Field(default_factory=dict)
    sources: dict[_Folder, _SourceMap] = Field(default_factory=dict)
    missed: Literal["on", "off"] = "off"
    refresh: Annotated[str, AfterValidator(_one_line)] = ""
    team: bool = False
    personal_data: Annotated[Any, AfterValidator(read_settings)] = Field(default_factory=dict)
    pack: _Folder | Annotated[list[_Folder], Field(min_length=1)]
    store: Any = "sqlite"
    codec: Any = "sqldump"
    cache: Any = "sqlite-cache"
    grouper: Any = "none"
    values: _Values = Field(default_factory=_Values)
    check: _Check = Field(default_factory=_Check)
    open_by_name: list[_OpenByName] = Field(default_factory=list)
    dumps: _Dumps = Field(default_factory=_Dumps)
    kb: Any = None  # a table with a mistake states nothing and does not stop a command: see `identity_of`


# What a person is told of a wrong value; `read_settings` has words of its own.
_WRONG = {
    "sources": '[sources.<source>.bindings] takes a base key with server and optional prefix',
    "fallback_ok": '[fallback_ok] takes lines like <source> = "<why>"',
    "own_reader": '[own_reader] takes lines like <source> = "<your program that reads it, and why>"',
    "missed": 'missed is "on" or "off", not {!r}',
    "refresh": 'refresh is one line that says where the automatic refresh runs, like refresh = "office server, cron"',
    "team": "team is true or false, not {!r}",
    "open_by_name": 'each [[open_by_name]] takes source = "<name>" and reason = "<why>"',
    "check": '[check] takes defer_promotion = "<why>"',
    "values": '[values] takes follow = ["<id of a column>", ...], as map.py --follow writes it',
    "pack": 'pack is one folder, or a list of folders like pack = ["packs/code-repo", "packs/jira-tickets"]',
    "dumps": '[dumps] takes compression = "none", "gzip" or "zstd", and store_doc_passages = true or false',
}


def kb_config(data: Mapping[str, Any], path: Path) -> KBConfig:
    """The settings of the parsed `kb.toml` at `path`."""
    from gungye_wiki.domain.route_map import Binding

    try:
        said = _KbToml.model_validate(dict(data))
    except ValidationError as exc:
        first = exc.errors()[0]
        key = str(first["loc"][0])
        why = str(first["ctx"]["error"]) if key == "personal_data" else _WRONG[key].format(data.get(key))
        raise ValueError(f"{path}: {why}") from None
    packs = (said.pack,) if isinstance(said.pack, str) else tuple(said.pack)
    return KBConfig(
        pack=packs,
        store=str(said.store),
        codec=str(said.codec),
        cache=str(said.cache),
        grouper=str(said.grouper),
        fallback_ok=said.fallback_ok,
        own_reader=said.own_reader,
        identity=identity_of(said.kb),
        identity_problems=tuple(identity_problems(said.kb)),
        timezone=str(said.kb.get("timezone", "")) if isinstance(said.kb, dict) else "",
        missed=said.missed == "on",
        refresh=said.refresh,
        team=said.team,
        personal=said.personal_data,
        follow=tuple(dict.fromkeys(said.values.follow)),
        defer_promotion=said.check.defer_promotion.strip(),
        open_by_name={one.source: one.reason.strip() for one in said.open_by_name if one.reason.strip()},
        unread=_unread(data),
        dump_compression=said.dumps.compression,
        store_doc_passages=said.dumps.store_doc_passages,
        source_bindings={
            source: {key: Binding(binding.server, binding.prefix) for key, binding in entry.bindings.items()}
            for source, entry in said.sources.items()
        },
    )


_ABOVE = "above the first table"
_BELOW_KB = frozenset({*(field.name for field in fields(Identity)), "timezone"})
_TOP = frozenset(_KbToml.model_fields)
_BY_SOURCE = ("fallback_ok", "own_reader", "sources")  # tables whose keys are names of sources
_SETTINGS = _TOP - {"kb", "personal_data", "values", "check", "open_by_name", "dumps", *_BY_SOURCE}  # the keys above the first table that are no tables


_TABLES = ("kb", "personal_data", "values", "check", "open_by_name", "dumps", *_BY_SOURCE)


def _unknown_table(key: str) -> str:
    close = difflib.get_close_matches(key, _TABLES, n=1, cutoff=0.6)
    hint = f"; did you mean [{close[0]}]?" if close else ""
    return f"[{_name(key)}] is a table that this version does not read{hint}"


def _unread(data: Mapping[str, Any]) -> tuple[str, ...]:
    """One sentence for each key, of the file or of one of its tables, that is not read where it stands."""
    others = {key: value for key, value in data.items() if key not in _TOP}
    found = [_unknown_table(key) if isinstance(value, Mapping) else _stray(key, _ABOVE)
             for key, value in others.items()]
    personal = data.get("personal_data", {})
    tables = [("[kb]", data.get("kb"), _BELOW_KB), ("[personal_data]", personal, frozenset({"patterns", "allowed"}))]
    tables += [("[values]", data.get("values"), frozenset(_Values.model_fields))]
    tables += [("[dumps]", data.get("dumps"), frozenset(_Dumps.model_fields))]
    tables += [("[check]", data.get("check"), frozenset(_Check.model_fields))]
    tables += [("[[open_by_name]]", entry, frozenset(_OpenByName.model_fields)) for entry in data.get("open_by_name", [])]
    tables += [("[[personal_data.allowed]]", entry, frozenset({"source", "document", "reason"})) for entry in personal.get("allowed", [])]
    # Any name can be a source there; these three are no likely names of a repository.
    tables += [(f"[{name}]", data.get(name), frozenset(data.get(name, {})) - {"missed", "refresh", "team"}) for name in _BY_SOURCE]
    for name, table, read in tables:
        if isinstance(table, Mapping):
            found += [_stray(key, f"below {name}") for key in table if key not in read]
    # In a table that nobody reads, only a key that is read elsewhere is worth a line of its own.
    found += [_stray(key, f"below [{_name(name)}]") for name, table in others.items() if isinstance(table, Mapping)
              for key in table if _place(key)]
    return tuple(dict.fromkeys(found))


def _name(key: str) -> str:
    return one_line(key)[:60]


def _place(key: str) -> str:
    """Where a key of this name is read, or ""."""
    return _ABOVE if key in _SETTINGS else "below [kb]" if key in _BELOW_KB else ""


def _stray(key: str, here: str) -> str:
    if (place := _place(key)) and place != here:
        return f"{_name(key)} stands {here}; it is read {place}"
    return f"{_name(key)} stands {here}, and this version reads no such setting"
