"""CLI: uv run scripts/install.py [--verify] [--init-kb DIR --pack PACK] [--print-modes]

One-command environment verification, plugin/agent projection check, optional KB
bootstrap, and integration snippet printer (context-mode, skillshare, orchestrators).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("install")  # before an import that such a Python cannot do

from scripts._output import plain_output  # noqa: E402
from kagkit.adapters.on_path import on_path  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

_SAMPLE = "# 반품\n\n## 기한\n\n산 물건은 받은 날부터 14일 안에 돌려보낼 수 있다.\n"


def _run_py(script: str, args: list[str], env: dict[str, str] | None = None) -> tuple[int, str]:
    cp = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return cp.returncode, (cp.stdout + cp.stderr).strip()


def _sample_wiki() -> tuple[dict[str, int], str]:
    """A tiny wiki in a temporary folder is made and asked, and the answer has to cite its one file. Settings and
    cache lie in that folder too: nothing of the user is read or written. Gives the exit codes and, after a
    failure, what the step said."""
    with tempfile.TemporaryDirectory(prefix="anchorwiki-verify-", ignore_cleanup_errors=True) as made:
        place = Path(made).resolve()
        (place / "notes").mkdir()
        (place / "notes" / "returns.md").write_text(_SAMPLE, encoding="utf-8", newline="\n")
        env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_") and name != "CLAUDE_PROJECT_DIR"}
        env |= {"KAG_CONFIG_DIR": str(place / "settings"), "KAG_CACHE_DIR": str(place / "cache"), "PYTHONUTF8": "1"}
        own = ["-c", "user.name=verify", "-c", "user.email=verify@localhost", "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={os.devnull}"]
        for command in (["init", "--quiet"], ["add", "notes"], ["commit", "--quiet", "-m", "sample"]):
            done = subprocess.run(["git", "-C", str(place), *own, *command], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if done.returncode:
                return {"sample_wiki_git": done.returncode}, done.stderr.strip()
        kb = str(place / "kb")
        codes: dict[str, int] = {}
        for step, script, args in (
            ("init", "init.py", ["--pack", "code-repo"]),
            ("add_source", "add_source.py", ["notes", "../notes", "--kind", "doc"]),
            ("update", "update.py", []),
            ("answer", "answer.py", ["며칠 안에 돌려보낼 수 있어?"]),
        ):
            code, said = _run_py(script, [*args, "--kb", kb], env)
            if step == "answer" and code == 0 and "returns.md" not in said:
                code = 1  # an answer without its source is no answer
            codes[f"sample_wiki_{step}"] = code
            if code:
                return codes, said[-2000:]
        return codes, ""


def _detect_tools() -> dict[str, bool]:
    return {
        "git": on_path("git") is not None,
        "uv": on_path("uv") is not None,
        "claude": on_path("claude") is not None,
        "codex": on_path("codex") is not None,
        "agy": on_path("agy") is not None,
        "gemini": on_path("gemini") is not None,
        "ollama": on_path("ollama") is not None,
        "skillshare": on_path("skillshare") is not None,
        "herdr-core": on_path("hc") is not None,
        "herdr-cli": on_path("herdr") is not None,
        "orca": on_path("orca") is not None,
    }


def _modes_payload() -> dict[str, object]:
    return {
        "plugin_mode": {
            "claude_codex_marketplace": ".claude-plugin/marketplace.json",
            # Not --strict: agy warns about files and tool names that other tools need, so the strict check cannot pass.
            "agy_plugin": "agy plugin validate .",
            "gemini_extension": "gemini-extension.json",
        },
        "orchestrator_collab_mode": "uv run scripts/collab.py detect",
        "skillshare_minimal_context": "uv run scripts/skill_share.py profile minimal",
        "context_mode_mcp_snippet": {
            "mcpServers": {
                "context-mode": {
                    "command": "npx",
                    "args": ["-y", "context-mode"],
                    "note": "Optional external MCP (ELv2 license, not bundled here).",
                }
            }
        },
        "ollama_local_reader": "KAG_READER_BACKEND=ollama uv run scripts/reader.py status",
    }


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify or bootstrap AnchorWiki in one command.")
    parser.add_argument("--verify", action="store_true", help="Verify prerequisites, projections, and a tiny wiki made for this.")
    parser.add_argument("--init-kb", default=None, help="Optional KB directory to initialize.")
    parser.add_argument("--pack", default="packs/code-repo", help="Domain pack used with --init-kb.")
    parser.add_argument("--print-modes", action="store_true", help="Print integration snippets for 5 usage modes.")
    args = parser.parse_args(argv)

    tools = _detect_tools()
    report: dict[str, object] = {
        "os": platform.system(),
        "python": platform.python_version(),
        "repo_root": str(ROOT),
        "tools": tools,
    }

    ok = sys.version_info >= (3, 11) and tools["git"]
    checks: dict[str, int] = {}

    if args.verify or (not args.init_kb and not args.print_modes):
        rc_proj, _ = _run_py("project.py", ["--check"])
        checks["project_check"] = rc_proj
        sample, said = _sample_wiki()
        checks |= sample
        ok = ok and all(v == 0 for v in checks.values())
        report["checks"] = checks
        if said:
            report["sample_wiki_said"] = said

    if args.init_kb:
        rc_init, out_init = _run_py("init.py", ["--pack", args.pack, "--kb", args.init_kb])
        report["init_kb"] = {"rc": rc_init, "output": out_init}
        ok = ok and rc_init == 0

    if args.print_modes:
        report["modes"] = _modes_payload()

    report["ok"] = ok
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
