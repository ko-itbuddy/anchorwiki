"""Classic `herdr` CLI cross-space collaboration adapter (scrubs `ORCA_*` env)."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from typing import Any, Callable

from kagkit.adapters.on_path import on_path

Runner = Callable[[list[str], dict[str, str]], tuple[int, str, str]]


def _default_runner(argv: list[str], env: dict[str, str], timeout_s: int = 30) -> tuple[int, str, str]:
    exe = on_path(argv[0])
    if exe is None:
        return 127, "", f"{argv[0]} is not on PATH"
    try:
        cp = subprocess.run(
            [exe, *argv[1:]],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout_s,
        )
        return cp.returncode, cp.stdout, cp.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)


class HerdrCliCollabAdapter:
    name = "herdr-cli"

    def __init__(
        self,
        *,
        executable: str = "herdr",
        runner: Runner | None = None,
        which_fn: Callable[[str], str | None] | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self.executable = executable
        self._runner = runner or _default_runner
        self._which = which_fn or on_path
        self._env = env

    def _clean_env(self) -> dict[str, str]:
        base = dict(self._env) if self._env is not None else os.environ.copy()
        return {k: v for k, v in base.items() if not k.startswith("ORCA_")}

    def _call(self, argv: list[str]) -> dict[str, Any]:
        rc, out, err = self._runner([self.executable, *argv], self._clean_env())
        if rc != 0:
            raise RuntimeError(f"{self.executable} {' '.join(argv[:2])} failed (rc={rc}): {(err or out).strip()}")
        try:
            data = json.loads(out or "{}")
        except ValueError:
            return {"raw": out.strip()}
        if isinstance(data, dict) and isinstance(data.get("result"), dict):
            return data["result"]
        return data if isinstance(data, dict) else {"items": data}

    def is_available(self) -> bool:
        return self._which(self.executable) is not None

    def list_spaces(self) -> list[dict[str, Any]]:
        res = self._call(["agent", "list"])
        return list(res.get("agents") or [])

    def open_space(
        self,
        space_name: str,
        folder: str,
        *,
        agent_cli: str = "claude",
        role: str = "kb-reader",
        task: str = "",
        focus: bool = False,
    ) -> dict[str, Any]:
        ws_argv = ["workspace", "create", "--name", space_name, "--cwd", folder]
        if not focus:
            ws_argv.append("--no-focus")
        created = self._call(ws_argv)
        tab_id = str(created.get("tab") or "")
        pane_id = str(created.get("root_pane") or "")
        tab_label = f"{role}·{agent_cli}"
        if tab_id:
            self._call(["tab", "rename", tab_id, tab_label])
        if pane_id:
            # Avoid double-quoted backtick/$(...) expansion in interactive POSIX shells.
            if task and os.name != "nt":
                launch = f"{shlex.quote(agent_cli)} {shlex.quote(task)}"
            elif task:
                launch = agent_cli
            else:
                launch = agent_cli
            self._call(["pane", "run", pane_id, launch])
            if task and os.name == "nt":
                self._call(["agent", "prompt", pane_id, task])
        return {"runtime": self.name, "workspace": created.get("workspace"), "tab": tab_id, "pane": pane_id}

    def send_message(
        self, target: str, message: str, *, wait: bool = False
    ) -> dict[str, Any]:
        argv = ["agent", "prompt", target, message]
        if wait:
            argv += ["--wait", "--until", "idle", "--until", "done", "--until", "blocked"]
        res = self._call(argv)
        return {"runtime": self.name, "target": target, "sent": True, "result": res}

    def read_status(self, target: str) -> dict[str, Any]:
        return self._call(["agent", "get", target])
