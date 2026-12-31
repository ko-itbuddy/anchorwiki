"""The lines of an answer that follow from what a search found, without the wiki or a clock."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from gungye_wiki.domain.alignment import WEAK
from gungye_wiki.domain.answer_schema import NEXT_PAGE, render_stale, why_unchecked
from gungye_wiki.domain.filters import Filtered
from gungye_wiki.domain.found_rows import NOTHING, UNDECIDED, QueryOutcome
from gungye_wiki.domain.redaction import MASK
from gungye_wiki.domain.shell_words import in_powershell, quoted


def _missing_as(only_parts: Mapping[str, Sequence[str]]) -> Callable[[str], str]:
    return lambda word: f"{word} (조각으로만 있음: {', '.join(only_parts[word])})" if word in only_parts else word


def beside_the_rows(found: QueryOutcome) -> list[str]:
    """What a reader must know of the search and does not see in the rows."""
    out = [f"한곳에 다 있지 않음: {'; '.join(', '.join(one['words']) + ' → ' + ', '.join(one['in']) for one in found.stands)}"] if found.stands else []
    out += [f"{name} 은(는) 여기서 이렇게 적음: {', '.join(ways)}" for name, ways in found.spelled.items()]
    out += [f"{name} 은(는) 여기 없음. 비슷한 다른 이름: {', '.join(ways)}. 아래의 호출과 관계는 그 이름의 것" for name, ways in found.similar.items()]
    out += [f"맞지만 자리가 없어 뺀 것: {found.no_place}건 (--limit 으로 더 보임)"] if found.no_place else []
    out += [f"물은 이름과 똑같은 행이 더 있음: {found.called_left_out}건 (--limit 으로 더 보임)"] if found.called_left_out else []
    return out + ([f"질문에 덜 맞아 뺀 행: {weaker}건"] if (weaker := found.left_out - found.no_place) else [])


def filter_lines(done: Filtered, listing: bool, passages: int) -> list[str]:
    lines = [f"거른 조건: {done.said} (기록된 행 {done.matched}건, 문서 문단 {passages}건)"]
    how = "함께 보임" if done.unknown_shown else "뺌, --include-unknown 이면 보임"
    lines += [f"{name} 값이 기록되지 않은 행: {count}건 ({how})" for name, count in done.unknown.items() if count]
    if done.short:
        more = f" 외 {len(done.short) - 3}개" if len(done.short) > 3 else ""
        lines.append(f"이 목록은 모자랄 수 있음: 읽지 못하는 라이브러리 {', '.join(done.short[:3])}{more} 를 코드가 씀")
    if done.texts:
        lines.append("조건에 맞는 행은 없음. 원문 문단은 이 목록에 없음: 찾을 말을 함께 적거나, 같은 조건에 `--in-parts --every-passage` 를 붙이면 보임")
    if done.passages:
        left = "날짜를 몰라 뺌 (--include-unknown 을 붙이거나 조건 없이 물으면 보임)" if done.undated else "이 조건으로 가릴 수 없어 뺌 (조건 없이 물으면 보임)"
        lines.append(f"원문 문단 {done.passages}개는 바뀐 날짜를 몰라 가리지 못함" if listing else f"질문에 맞는 원문 문단 {done.passages}개는 {left}")
    return lines + ([f"{NEXT_PAGE} --after {quoted(done.next)}{in_powershell(done.next)}"] if done.next else [])


LOOK = "아래 발췌에 답이 없으면 원본을 찾아봐야 함 (no excerpt states the answer: look in the originals):"


def look_there(words: Sequence[str], folders: Mapping[str, object]) -> str:
    """Where to look when no row covers the question: the words that no row holds, and the folders of the originals."""
    lacking = f"어느 행에도 없는 낱말: {', '.join(words)}" if words else "질문에 꼭 맞는 행이 없음"
    return f"{LOOK} {lacking}. 원본 폴더: {', '.join(f'{name}={place}' for name, place in folders.items())}"


def search_notes(found: QueryOutcome) -> tuple[str, ...]:
    return tuple(dict.fromkeys(note for data in found.bundle.values() for note in data.get("search_notes", ())))


DOC_FIRST = "이름이 없어 문서부터 보여 줍니다"


def about_the_search(found: QueryOutcome, passages: int, *, document_first: bool = False) -> tuple[str, ...]:
    """What the head of the answer says of the search: words that are missing, filters, other words that were searched."""
    listing = not (found.question or "").strip()
    return (
        *((f"이 지식 베이스에 없는 낱말: {', '.join(map(_missing_as(found.only_parts), found.missing))}",) if found.missing else ()),
        *((f"질문의 낱말 가운데 위키 어디에도 없는 것: {', '.join(found.nowhere)}",) if found.nowhere else ()),
        *(line for done in found.filtered for line in filter_lines(done, listing, passages)),
        *(f"넓혀 찾은 말: {w.replace(' as ', ' → ', 1)}" for w in found.widened),
        *(note for note in search_notes(found) if note != DOC_FIRST or document_first),
        *beside_the_rows(found),
    )


def result_warnings(found: QueryOutcome) -> list[str]:
    """What is said when the search did not simply find an answer."""
    if found.result == NOTHING:
        if found.filtered:
            if matched := max((f.matched for f in found.filtered), default=0):
                return [f"조건에는 {matched}건이 맞지만 질문 낱말과 맞는 기록이 없습니다."]
            return ["조건에 맞는 기록이 없습니다."]
        hint = f"비슷한 기록어: {', '.join(found.near).rstrip('.')}. 이 말로 다시 물어보세요." if found.near else "비슷한 기록어도 없습니다."
        return [f"맞는 기록이 없습니다. {hint}"]
    if found.result == WEAK:
        shown = any(d.get("items") or d.get("chunk_hits") for d in found.bundle.values())
        if not shown and any(one.passages or one.texts for one in found.filtered):
            return ["조건에 맞는 기록된 행은 없지만 원문 문단은 있습니다. 없다는 뜻이 아니니 위의 '거른 조건' 줄을 보세요."]
        return ["질문에 충분히 맞는 기록이 없습니다. 아래 행은 질문의 일부만 맞으니 다른 이야기일 수 있습니다."]
    return ["기록은 있지만 아직 정해지지 않은 내용입니다 (`undecided`)."] if found.result == UNDECIDED else []


def graded_edges(bundle: Mapping[str, Any]) -> dict[tuple[str, str, str], dict[str, Any]]:
    """(from, relation, to) -> the edge as it was read for the question, graded there. A masked name is no key: no grade from here."""
    return {
        ends: e for data in bundle.values() for e in (data.get("items", []) if data.get("kind") == "edges" else data.get("edges", []))
        for ends in ((str(e["src"]), str(e["rel"]), str(e["dst"])),) if MASK not in "".join(ends)
    }


def excerpts_of(bundle: Mapping[str, Any]) -> tuple[dict[tuple[str, int], str], dict[tuple[str, int], str]]:
    """((row key, number of its evidence) -> its text, the same -> why it could not be read)."""
    texts: dict[tuple[str, int], str] = {}
    errors: dict[tuple[str, int], str] = {}
    for data in bundle.values():
        for s in data.get("items", []) if data.get("kind") == "sources" else ():
            key, seq = str(s.get("row_key") or ""), int(s.get("seq") or 0)
            if not key or seq <= 0:
                continue
            if s.get("read_error"):
                errors[(key, seq)] = str(s["read_error"])
            elif s.get("text"):
                texts[(key, seq)] = str(s["text"])
    return texts, errors


def with_notices(
    text: str, changed: list[dict[str, str]], gone: list[dict[str, str]], unchecked: list[dict[str, str]],
) -> str:
    """The text of `query.py` with what is said of originals that changed, are gone or could not be looked at."""
    lines = text.split("\n")
    if unchecked:
        lines.insert(1, f"NOTICE: could not be checked: {len(unchecked)} evidence item(s), because {why_unchecked(unchecked, korean=False)}")
    if other := len(changed) + len(gone):
        lines.insert(1, f"NOTICE: the original has changed for {other} evidence item(s)")
    if changed:
        lines.append(f"[Changed originals] {len(changed)} item(s), not verified")
        lines.extend(render_stale(changed))
    if gone:
        lines.append(f"gone: {len({e['id'] for e in gone})} item(s) whose source no longer exists (--include-stale lists them)")
    if unchecked:
        lines.append(f"[Could not be checked] {len(unchecked)} item(s), not verified")
        lines.extend(render_stale(unchecked))
    return "\n".join(lines)
