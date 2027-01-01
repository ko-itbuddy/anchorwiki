"""Keep retired names out of tracked files outside compatibility code and history."""

import subprocess
import unittest
from collections.abc import Iterator
from pathlib import Path

import tests


ROOT = Path(__file__).resolve().parents[1]
BRAND, PACKAGE, ENV, COMMAND = RETIRED = ("anchorwiki", "kagkit", "kag_", "anc")
EXAMPLES = "anchorwiki-examples"
SHIM_MARK = "anchorwiki shim, written by scripts/anc.py setup"
BLOCKED_ENV = '"ANCHORWIKI_", "KAG_"'
MIGRATION_DOC = ("Migration instructions", (
    "`anc`", "~/.local/bin/anc", "anc.cmd", "~/.config/anchorwiki/", "~/.local/share/anchorwiki/program/",
))
UPDATE_MIGRATION_DOC = ("Migration instructions", (*MIGRATION_DOC[1], "$HOME/.config/anchorwiki", "~/anchorwiki/work"))

# Each exception covers only the matched text, in the named file.
ALLOW: dict[str, tuple[str, tuple[str, ...]]] = {
    ".gitattributes": ("Separate examples repository", (EXAMPLES,)),
    "CHANGELOG.md": ("Release history", RETIRED),
    "README.md": MIGRATION_DOC,
    "docs/guide/install.md": MIGRATION_DOC,
    "docs/guide/en/install.md": MIGRATION_DOC,
    "docs/guide/update.md": UPDATE_MIGRATION_DOC,
    "docs/guide/en/update.md": UPDATE_MIGRATION_DOC,
    "docs/i18n/README.de.md": MIGRATION_DOC,
    "docs/i18n/README.en.md": MIGRATION_DOC,
    "docs/i18n/README.es.md": MIGRATION_DOC,
    "docs/i18n/README.ja.md": MIGRATION_DOC,
    "docs/i18n/README.zh-CN.md": MIGRATION_DOC,
    "gungye_wiki/adapters/plugin_sync.py": ("Legacy plugin IDs", ('"anchorwiki" if legacy', '"anchorwiki-marketplace" if legacy')),
    "gungye_wiki/adapters/program.py": ("Legacy shim and plugin detection", (
        SHIM_MARK, "retired AnchorWiki installations", "Installed AnchorWiki plugins",
        '_version_in(root, "kagkit", "anc.py")', '("anc.cmd" if windows_shells(windows) else "anc")',
    )),
    "gungye_wiki/adapters/reader/config.py": ("Reads the existing kag.yaml format", ("kag_yaml",)),
    "gungye_wiki/adapters/vcs/push_hook.py": ("Recognizes exact hooks installed by 0.9.5", (
        "anchorwiki-pre-push", 'replace("Gungye Wiki", "AnchorWiki")', "command -v anc",
        "' anc push_check", "# AnchorWiki push check 1",
    )),
    "gungye_wiki/adapters/uninstall.py": ("Legacy plugin and shim removal", (
        '("gungye-wiki", "anchorwiki")', '("anchorwiki",) if legacy_only', "anc is retired",
    )),
    "gungye_wiki/cli.py": ("Setup help for removing the old shim", ("legacy anc shim",)),
    "gungye_wiki/domain/shared_settings.py": ("Blocks retired environment prefixes", (BLOCKED_ENV,)),
    "install.ps1": ("Legacy shim backup and removal", (SHIM_MARK, "bin\\anc.cmd", '"anc.before"')),
    "install.sh": ("Legacy shim removal", (SHIM_MARK, ".local/bin/anc")),
    "npm/gungye-wiki/README.md": ("Migration instructions", ("기존 명령 `anc`는 `gye`로 바뀌었습니다.",)),
    "scripts/gye.py": ("Legacy shim and settings migration", (
        "removed legacy anc shim", "anc is retired", 'config / "anchorwiki"', "legacy settings remain in ~/.config/anchorwiki",
        "~/.local/share/anchorwiki/program",
    )),
    "scripts/log.py": ("Finds an existing work log before creating one", ('home / "anchorwiki" / "work"',)),
    "scripts/release_notes.py": ("Separate examples repository", (EXAMPLES,)),
    "tests/check_release.py": ("Separate examples repository", (EXAMPLES,)),
    "tests/examples_repo/README.en.md": ("Separate examples repository", (EXAMPLES,)),
    "tests/examples_repo/README.md": ("Separate examples repository", (EXAMPLES,)),
    "tests/publish_examples.py": ("Separate examples repository", (EXAMPLES,)),
    "tests/ready_for_pr.py": ("Detects old package layout and blocks retired environment prefixes", (
        "kagkit/__init__.py", BLOCKED_ENV,
    )),
    "tests/test_gye_speed.py": ("Checks that old launchers are absent", ('.glob("anc*")',)),
    "tests/test_install_ps1.py": ("Checks legacy shim backup", (
        "bin\\anc.cmd", '"anc.before"', r"anchorwiki shim, written by scripts/anc\.py setup",
    )),
    "tests/test_install_sh.py": ("Checks legacy shim removal", ('.with_name("anc")', "removed legacy anc shim")),
    "tests/test_log_write.py": ("Tests the previous default work log path", ('self.home / "anchorwiki" / "work"',)),
    "tests/test_packaging.py": ("Checks legacy shim and settings migration", (
        '".config" / "anchorwiki"', "removed legacy anc shim", "legacy settings remain in ~/.config/anchorwiki", 'b"foreign anc"',
    )),
    "tests/test_self_plugins.py": ("Checks legacy plugin, shim and settings cleanup", (
        '".config" / "anchorwiki"', "removed legacy anc shim", "anchorwiki@anchorwiki-marketplace",
        '"plugins" / "anchorwiki"', '(legacy / "kagkit"', '(legacy / "scripts" / "anc.py")',
        "[marketplaces.anchorwiki-marketplace]", '"anchorwiki-session"', 'assertNotIn("anchorwiki",',
    )),
    "tests/verify.py": ("Blocks retired environment prefixes", (BLOCKED_ENV,)),
}
def occurrences(text: str, word: str) -> Iterator[tuple[int, int]]:
    start = text.find(word)
    while start != -1:
        yield start, start + len(word)
        start = text.find(word, start + len(word))


def word_char(char: str) -> bool:
    return char.isascii() and (char.isalnum() or char == "_")


def retired_names(text: str, allowed: tuple[str, ...]) -> Iterator[str]:
    text = text.casefold()
    exceptions = [span for phrase in allowed for span in occurrences(text, phrase.casefold())]
    for word in RETIRED:
        for start, end in occurrences(text, word):
            if word in (COMMAND, ENV) and start > 0 and word_char(text[start - 1]):
                continue
            if word == COMMAND and end < len(text) and word_char(text[end]):
                continue
            if not any(left <= start and end <= right for left, right in exceptions):
                yield word


def findings() -> list[str]:
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    hits = []
    for path in filter(None, tracked):
        _, allowed = ALLOW.get(path, ("", ()))
        if path == "tests/test_no_old_names.py":
            # The spelling and compatibility phrases in this test are fixtures.
            allowed = fixture_phrases()
        lines = (ROOT / path).read_bytes().decode("utf-8", errors="replace").splitlines()
        for line_no, line in enumerate([path, *lines]):
            for word in sorted(set(retired_names(line, allowed))):
                hits.append(f"{path}:{line_no}: {word}: {line.strip()}")
    return hits


def fixture_phrases() -> tuple[str, ...]:
    return (
        f'("{BRAND}", "{PACKAGE}", "{ENV}", "{COMMAND}")', EXAMPLES, SHIM_MARK, BLOCKED_ENV,
        *MIGRATION_DOC[1], *(phrase for path, (_, phrases) in ALLOW.items() if path != "CHANGELOG.md" for phrase in phrases),
    )


class OldNamesTest(unittest.TestCase):
    def test_tracked_files_use_current_names(self) -> None:
        hits = findings()
        if hits:
            self.fail("\n".join(hits))
