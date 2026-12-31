"""Transitions for an individual workflow step and its recorded evidence."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from gungye_wiki.domain.signs import is_hex


def one_line(value: str, name: str) -> str:
    if not value.strip() or len(value.splitlines()) != 1:
        raise ValueError(f"{name} must be one nonempty line")
    return value.strip()


@dataclass(frozen=True)
class Check:
    checked_count: int
    commit: str
    verdict: str
    how_to_verify: str = ""

    @classmethod
    def from_report(cls, report: object, *, step: str, commit: str) -> Check:
        if not isinstance(report, Mapping) or report.get("step") != step or report.get("commit") != commit:
            raise ValueError("verification report must match the step and full commit SHA")
        count, verdict = report.get("checked_count"), report.get("verdict")
        if type(count) is not int or count <= 0 or verdict != "pass":
            raise ValueError("verification report must show a pass with a positive integer checked_count")
        how = report.get("how_to_verify", "")
        if not isinstance(how, str):
            raise ValueError("verification report how_to_verify must be text")
        return cls(count, commit, verdict, how)


@dataclass(frozen=True)
class Step:
    id: str
    label: str
    state: str = "pending"
    irreversible: bool = False
    whom: str = ""
    what: str = ""
    how_to_verify: str = ""
    approval: str = ""
    reason: str = ""
    rollback: str = ""
    checked: Check | None = None

    def _open(self) -> None:
        if self.state not in ("pending", "waiting"):
            raise ValueError(f"{self.id} is already {self.state}")

    def wait(self, whom: str, what: str, how_to_verify: str, token: str) -> Step:
        self._open()
        return replace(self, state="waiting", whom=one_line(whom, "whom"), what=one_line(what, "what"),
                       how_to_verify=one_line(how_to_verify, "how to verify"), approval=one_line(token, "approval"))

    def complete(self, evidence: Check, approval: str = "") -> Step:
        self._open()
        if self.state == "waiting" or self.irreversible:
            if not self.approval or self.approval != approval:
                raise ValueError(f"{self.id} needs its own waiting approval")
        if type(evidence.checked_count) is not int or evidence.checked_count <= 0 or evidence.verdict != "pass":
            raise ValueError("a successful tool check of at least one item is required")
        if not is_hex(evidence.commit, 40, 64):
            raise ValueError("verification needs a full commit SHA")
        if self.how_to_verify and evidence.how_to_verify != self.how_to_verify:
            raise ValueError("the verification report must attest to the recorded method in how_to_verify")
        if self.how_to_verify == "false":
            raise ValueError("the recorded verifier 'false' cannot pass")
        return replace(self, state="done", approval="", checked=evidence)

    def skip(self, reason: str) -> Step:
        self._open()
        return replace(self, state="skipped", reason=one_line(reason, "skip reason"), approval="")

    def prompt(self) -> str:
        lines = [f"Step {self.id}: {one_line(self.label, 'step label')}", f"State: {self.state}"]
        if self.irreversible:
            lines.append("Irreversible step. Obtain approval for this step.")
        if self.state == "waiting":
            lines.extend((f"Whom: {self.whom}", f"What: {self.what}", f"Verify: {self.how_to_verify}", f"Step approval token: {self.approval}"))
        if self.rollback:
            lines.append(f"Rollback: {self.rollback}")
        if self.reason:
            lines.append(f"Reason: {self.reason}")
        if self.checked:
            lines.append(f"Checked: {self.checked.checked_count}, {self.checked.commit}, {self.checked.verdict}")
        return "\n".join(lines)
