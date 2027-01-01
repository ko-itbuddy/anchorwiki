"""Build the WinGet ZIP from a release commit using Go's Windows cross-compiler."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = "tools/windows-launcher/main_windows.go"


def build(commit: str, destination: Path) -> None:
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}"],
        cwd=ROOT, text=True,
    ).strip()
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        source = work / "main_windows.go"
        source.write_bytes(subprocess.check_output(["git", "show", f"{commit}:{LAUNCHER}"], cwd=ROOT))
        executable = work / "gye.exe"
        subprocess.run(
            ["go", "build", "-trimpath", "-buildvcs=false", "-ldflags=-s -w -buildid=", "-o", executable, source],
            cwd=work, check=True, env={**os.environ, "GOOS": "windows", "GOARCH": "amd64", "CGO_ENABLED": "0"},
        )
        archive = work / "release.zip"
        with archive.open("wb") as stream:
            subprocess.run(["git", "archive", "--format=zip", commit], cwd=ROOT, stdout=stream, check=True)
        with ZipFile(archive, "a") as package:
            if "gye.exe" in package.namelist() or "scripts/gye.py" not in package.namelist():
                raise ValueError("the release must contain scripts/gye.py and leave room for the launcher")
            package.writestr(ZipInfo("gye.exe"), executable.read_bytes(), compress_type=ZIP_DEFLATED)
        with archive.open("rb") as source_file, destination.open("xb") as output:
            shutil.copyfileobj(source_file, output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build(args.commit, args.destination)


if __name__ == "__main__":
    main()
