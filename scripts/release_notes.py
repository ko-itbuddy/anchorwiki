"""CLI: uv run scripts/release_notes.py X.Y.Z --commit COMMIT --out FILE

Writes the CHANGELOG section of one version as the text of its GitHub release. A release page has no
files beside it, so links into the repository get the full address at the tag. Below stand the full id
of the commit and how a reader compares it. It refuses while the program calls itself anything else
than X.Y.Z, above all X.Y.Z.dev0.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("release_notes")  # before an import that such a Python cannot do

from gungye_wiki import __version__  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from gungye_wiki.adapters.projection.plugin_proj import REPO_URL  # noqa: E402

MAX_CHARS = 125_000  # GitHub refuses a longer release text
_COMPARE = """
## 받은 것이 맞는지 확인하기 (check what you got)

`v{version}` = `{commit}`

설치하는 방법은 [README]({url}/blob/v{version}/README.md)에 있습니다. `git clone --branch v{version} {url}.git`으로 받은 폴더에서 `git rev-parse HEAD`를 실행하면 위 번호가 나와야 합니다.

첨부한 `gungye-wiki-{version}.tar.gz`는 `SHA256SUMS`와 같은 폴더에 받아 비교합니다. Mac은 `shasum -a 256 -c SHA256SUMS`, Linux는 `sha256sum -c SHA256SUMS`입니다. Windows PowerShell에서는 `(Get-FileHash gungye-wiki-{version}.tar.gz).Hash`가 `SHA256SUMS`에 적힌 값과 같은지 봅니다. 대문자와 소문자는 구분하지 않습니다. 예제는 이 파일에 없고 [anchorwiki-examples](https://github.com/ko-itbuddy/anchorwiki-examples)에 있습니다.

The [README]({url}/blob/v{version}/docs/i18n/README.en.md) says how to install. In a folder from `git clone --branch v{version} {url}.git`, `git rev-parse HEAD` has to print the id above. To compare the attached archive, put it beside `SHA256SUMS` and use the command for your system above; on Windows, upper and lower case do not matter. The examples are not in the archive but in [anchorwiki-examples](https://github.com/ko-itbuddy/anchorwiki-examples).
"""


def release_notes(changelog: str, version: str, commit: str) -> str:
    if not (len(commit) == 40 and set(commit) <= set("0123456789abcdef")):
        raise ValueError(f"{commit!r} is not the full id of a commit; `git rev-parse HEAD` prints it")
    found = re.search(rf"^## {re.escape(version)}[ \t]*\n(.*?)(?=^## |\Z)", changelog, re.M | re.S)
    if not found or not found.group(1).strip():
        raise ValueError(f"CHANGELOG.md has no text under '## {version}'")

    def full(link: re.Match[str]) -> str:
        target = link.group(1)
        if re.match(r"[a-z][a-z0-9+.-]*:", target):
            return link.group(0)
        path = f"CHANGELOG.md{target}" if target.startswith("#") else target
        return f"]({REPO_URL}/blob/v{version}/{path})"

    text = re.sub(r"\]\(([^)\s]+)\)", full, found.group(1).strip()) + "\n" + _COMPARE.format(version=version, commit=commit, url=REPO_URL)
    if len(text) > MAX_CHARS:
        raise ValueError(f"the text has {len(text)} characters, GitHub takes {MAX_CHARS}")
    return text


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the release text of one version from CHANGELOG.md.")
    parser.add_argument("version", help="X.Y.Z, without v")
    parser.add_argument("--commit", required=True, help="the full id of the commit that gets the tag")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if __version__ != args.version:
            raise ValueError(f"the program calls itself {__version__}, not {args.version}: do step 1 of docs/releasing.md")
        text = release_notes((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), args.version, args.commit)
    except ValueError as exc:
        print(f"FAIL release notes: {exc}", file=sys.stderr)
        return 1
    args.out.write_text(text, encoding="utf-8", newline="\n")
    print(f"ok release notes {args.version} chars={len(text)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
