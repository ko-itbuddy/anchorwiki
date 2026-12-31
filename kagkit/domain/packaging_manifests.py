"""Release metadata shared by Homebrew, WinGet and Scoop."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

LICENSE = "Elastic-2.0"
_SHA256 = re.compile(r"[a-fA-F0-9]{64}")
_FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
_HOMEPAGE = "https://github.com/ko-itbuddy/anchorwiki"
_PACKAGE = "ko-itbuddy.AnchorWiki"


@dataclass(frozen=True)
class Asset:
    url: str
    sha256: str

    def __post_init__(self) -> None:
        url = urlsplit(self.url)
        if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
                or not re.fullmatch(r"https://[A-Za-z0-9._~:/?&=%+@-]+", self.url)
                or not _FILENAME.fullmatch(self.name)):
            raise ValueError("asset URL must be HTTPS with a safe filename")
        if not _SHA256.fullmatch(self.sha256):
            raise ValueError("asset SHA-256 must have 64 hexadecimal characters")
        object.__setattr__(self, "sha256", self.sha256.lower())

    @property
    def name(self) -> str:
        return urlsplit(self.url).path.rsplit("/", 1)[-1]


def verify_sums(asset: Asset, sums: str) -> None:
    matches = []
    for line in sums.splitlines():
        match = re.fullmatch(r"([a-fA-F0-9]{64}) [ *](.+)", line)
        if match and match[2].removeprefix("./") == asset.name:
            matches.append(match[1].lower())
    if matches != [asset.sha256]:
        raise ValueError(f"SHA256SUMS must list {asset.name} exactly once with its supplied SHA-256")


def _formula(version: str, asset: Asset) -> str:
    return f'''class Anchorwiki < Formula
  desc "Knowledge base with checked sources"
  homepage "{_HOMEPAGE}"
  url "{asset.url}"
  version "{version}"
  sha256 "{asset.sha256}"
  license "{LICENSE}"

  depends_on "uv"

  def install
    libexec.install Dir["*", ".[!.]*"]
    uv = Formula["uv"].opt_bin/"uv"
    (bin/"anc").write <<~SH
      #!/bin/sh
      exec "#{{uv}}" run --project "#{{libexec}}" "#{{libexec}}/scripts/anc.py" "$@"
    SH
  end

  test do
    assert_match version.to_s, shell_output("#{{bin}}/anc --version")
  end
end
'''


def _winget(version: str, asset: Asset, arch: str, exe: str, zipped: bool) -> str:
    nested = f"""  NestedInstallerType: portable
  NestedInstallerFiles:
  - RelativeFilePath: {exe}
    PortableCommandAlias: anc
""" if zipped else ""
    commands = "" if zipped else "Commands:\n- anc\n"
    return f"""PackageIdentifier: {_PACKAGE}
PackageVersion: "{version}"
PackageLocale: en-US
Publisher: ko-itbuddy
PackageName: AnchorWiki
PackageUrl: {_HOMEPAGE}
License: "{LICENSE}"
ShortDescription: Knowledge base with checked sources
{commands}Installers:
- Architecture: {arch}
  InstallerType: {"zip" if zipped else "portable"}
  InstallerUrl: "{asset.url}"
  InstallerSha256: {asset.sha256.upper()}
{nested}ManifestType: singleton
ManifestVersion: 1.6.0
"""


def manifests(version: str, brew: Asset, windows: Asset, sums: str, arch: str, exe: str) -> dict[str, str]:
    if not _VERSION.fullmatch(version):
        raise ValueError("version must be a stable release number (major.minor.patch)")
    if not brew.name.endswith((".tar.gz", ".tgz")):
        raise ValueError("Homebrew requires a release tarball")
    verify_sums(brew, sums)
    if arch not in ("x64", "arm64", "x86"):
        raise ValueError("Windows architecture must be x64, arm64, or x86")
    if not _FILENAME.fullmatch(exe) or not exe.lower().endswith(".exe"):
        raise ValueError("Windows executable must be a portable EXE at the archive root")
    zipped = windows.name.lower().endswith(".zip")
    if not zipped and not windows.name.lower().endswith(".exe"):
        raise ValueError("Windows requires a portable EXE or ZIP")
    if not zipped and exe != windows.name:
        raise ValueError("Windows executable name must match the asset for a standalone EXE")
    scoop_arch = {"x64": "64bit", "arm64": "arm64", "x86": "32bit"}[arch]
    scoop = {
        "version": version, "description": "Knowledge base with checked sources",
        "homepage": _HOMEPAGE, "license": LICENSE,
        "architecture": {scoop_arch: {"url": windows.url, "hash": windows.sha256}},
        "bin": [[exe, "anc"]],
    }
    return {
        "Formula/anchorwiki.rb": _formula(version, brew),
        f"manifests/k/ko-itbuddy/AnchorWiki/{version}/{_PACKAGE}.yaml": _winget(version, windows, arch, exe, zipped),
        "bucket/anchorwiki.json": json.dumps(scoop, indent=2) + "\n",
    }
