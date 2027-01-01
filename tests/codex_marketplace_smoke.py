"""Install a release candidate in an isolated Codex and inspect its native hooks."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = "gungye-wiki@gungye-wiki-marketplace"
EVENTS = {"sessionstart", "pretooluse", "posttooluse", "userpromptsubmit"}


def list_hooks(workspace: Path, env: dict[str, str]) -> list[dict]:
    with subprocess.Popen(
        ["codex", "app-server"], cwd=workspace, env=env, text=True,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    ) as server:
        assert server.stdin is not None and server.stdout is not None

        def send(method: str, params: dict, request_id: int | None = None) -> dict:
            message = {"method": method, "params": params}
            if request_id is not None:
                message["id"] = request_id
            server.stdin.write(json.dumps(message) + "\n")
            server.stdin.flush()
            if request_id is None:
                return {}
            for line in server.stdout:
                response = json.loads(line)
                if response.get("id") == request_id:
                    if "error" in response:
                        raise RuntimeError(f"{method}: {response['error']}")
                    return response["result"]
            raise RuntimeError(f"{method}: Codex closed the response stream")

        try:
            send("initialize", {
                "clientInfo": {"name": "gungye-wiki-release-check", "version": "1"},
                "capabilities": {"experimentalApi": True},
            }, 1)
            send("initialized", {})
            result = send("hooks/list", {"cwds": [str(workspace)]}, 2)
        finally:
            server.stdin.close()
        if server.wait() != 0:
            raise RuntimeError(f"codex app-server exit {server.returncode}")
    return [hook for workspace_hooks in result["data"] for hook in workspace_hooks["hooks"]]


def verify_hooks(hooks: list[dict]) -> None:
    installed = [
        hook for hook in hooks
        if hook.get("pluginId") == PLUGIN
        or "/gungye-wiki-marketplace/gungye-wiki/" in Path(hook["sourcePath"]).as_posix()
    ]
    events = [hook["eventName"].lower() for hook in installed]
    if len(events) != len(EVENTS) or set(events) != EVENTS:
        raise AssertionError(f"Expected four Codex events, got {events}")
    for hook in installed:
        source = Path(hook["sourcePath"])
        if source.parts[-2:] != ("hooks", "codex.json"):
            raise AssertionError(f"{hook['eventName']} loaded {source}")
        plugin_root = source.parents[1]
        manifest = json.loads((plugin_root / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
        if manifest.get("hooks") != "./hooks/codex.json":
            raise AssertionError(f"Unexpected installed Codex hooks path: {manifest.get('hooks')}")
        command = hook["command"]
        if ("--plugin --agent codex" not in command or "--agent claude" in command
                or "--agent gemini" in command or str(plugin_root / "agent-src/hooks") not in command):
            raise AssertionError(f"{hook['eventName']} has an unexpected command: {command}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit", help="Git commit to install into the disposable marketplace")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="gye-codex-marketplace-") as folder:
        scratch = Path(folder).resolve()
        home, codex_home, workspace = (scratch / name for name in ("home", "codex", "outside"))
        for path in (home, codex_home, workspace):
            path.mkdir(mode=0o700)
        env = os.environ.copy()
        for name in ("CLAUDE_CONFIG_DIR", "GEMINI_CLI_HOME"):
            env.pop(name, None)
        env.update(
            HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(codex_home),
            XDG_CONFIG_HOME=str(home / "config"), XDG_DATA_HOME=str(home / "data"),
            XDG_CACHE_HOME=str(home / "cache"), XDG_STATE_HOME=str(home / "state"),
            GUNGYE_WIKI_CONFIG_DIR=str(home / "gye"),
        )
        archive = scratch / "candidate.zip"
        marketplace = scratch / "marketplace"
        subprocess.run(["git", "archive", "--format=zip", "-o", str(archive), args.commit], cwd=ROOT, check=True)
        with zipfile.ZipFile(archive) as candidate:
            candidate.extractall(marketplace)
        subprocess.run(["git", "init", "-q"], cwd=workspace, env=env, check=True)
        subprocess.run(
            ["codex", "plugin", "marketplace", "add", "--json", str(marketplace)],
            cwd=workspace, env=env, check=True,
        )
        subprocess.run(["codex", "plugin", "add", "--json", PLUGIN], cwd=workspace, env=env, check=True)
        verify_hooks(list_hooks(workspace, env))
    print(f"ok {args.commit}: {', '.join(sorted(EVENTS))} from hooks/codex.json")


if __name__ == "__main__":
    main()
