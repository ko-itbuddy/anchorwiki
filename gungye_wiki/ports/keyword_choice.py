"""Who says which keyword a word belongs to. The use case does not know who answers."""

from __future__ import annotations

from typing import Protocol, Sequence

from gungye_wiki.domain.keyword_choice import Answer, Question


class KeywordChooser(Protocol):
    name: str  # stands in the evidence of what it decided
    most_options: int
    most_questions: int  # in one call

    def choose(self, questions: Sequence[Question]) -> Sequence[Answer]: ...
