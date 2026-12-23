"""`herdr-core` (`hc` + `herdr-app`) cross-space collaboration adapter."""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any, Callable

from kagkit.adapters.on_path import on_path

Runner = Callable[[list[str], dict[str, str]], tuple[int, str, str]]


def _default_runner(argv: list[str], env: dict[str, str]) -> tuple[int, str, str]:
    exe = on_path(argv[0])
    if exe is None:
        return 127, "", f"{argv[0]} is not on PATH"
    is_wait = len(argv) >= 2 and argv[1] == "wait"
    try:
        cp = subprocess.run(
            [exe, *argv[1:]],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=None if is_wait else 30,
        )
        return cp.returncode, cp.stdout, cp.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)


class HerdrCoreCollabAdapter:
    name = "herdr-core"

    def __init__(
        self,
        *,
        hc_bin: str = "hc",
        app_bin: str = "herdr-app",
        runner: Runner | None = None,
        which_fn: Callable[[str], str | None] | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self.hc_bin = hc_bin
        self.app_bin = app_bin
        self._runner = runner or _default_runner
        self._which = which_fn or on_path
        self._env = env

    def _base_env(self) -> dict[str, str]:
        return dict(self._env) if self._env is not None else os.environ.copy()

    def is_available(self) -> bool:
        return self._which(self.hc_bin) is not None

    def list_spaces(self) -> list[dict[str, Any]]:
        env = self._base_env()
        if self._which(self.app_bin) is not None:
            rc, out, _ = self._runner([self.app_bin, "ls"], env)
            if rc == 0:
                data = json.loads(out or "{}")
                return list(data.get("spaces") or [])
        rc, out, err = self._runner([self.hc_bin, "ls", "--json"], env)
        if rc != 0:
            raise RuntimeError(f"hc ls failed (rc={rc}): {(err or out).strip()}")
        data = json.loads(out or "[]")
        terminals = data if isinstance(data, list) else list(data.get("terminals") or [])
        return [{"space": "headless-core", "terminals": terminals}]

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
        env = self._base_env()
        tab_name = f"{role}·{agent_cli}"
        argv_json = json.dumps([agent_cli])
        focus_flag = "true" if focus else "false"

        if self._which(self.app_bin) is not None:
            rc_ls, out_ls, _ = self._runner([self.app_bin, "ls"], env)
            if rc_ls == 0:
                spaces = list((json.loads(out_ls or "{}")).get("spaces") or [])
                existing = next(
                    (s for s in spaces if s.get("name") == space_name or s.get("folder") == folder),
                    None,
                )
                if existing and existing.get("id"):
                    cmd = [
                        self.app_bin, "do", "tab.new",
                        "--space", str(existing["id"]),
                        "--name", tab_name,
                        "--argv", argv_json,
                        "--focus", focus_flag,
                    ]
                else:
                    cmd = [
                        self.app_bin, "do", "space.new",
                        "--name", space_name,
                        "--folder", folder,
                        "--argv", argv_json,
                        "--focus", focus_flag,
                    ]
                if task:
                    cmd += ["--task", task]
                rc, out, err = self._runner(cmd, env)
                if rc != 0:
                    raise RuntimeError(f"herdr-app failed (rc={rc}): {(err or out).strip()}")
                return {"runtime": self.name, "mode": "window", "tab": tab_name, "output": out.strip()}

        # Headless core fallback when window is closed (rc 2) or app binary missing.
        name = f"{space_name}-{role}-{agent_cli}"
        cmd = [self.hc_bin, "run", "--bg", "--name", name, "--cwd", folder, agent_cli]
        if task:
            cmd.append(task)
        rc, out, err = self._runner(cmd, env)
        if rc != 0:
            raise RuntimeError(f"hc run failed (rc={rc}): {(err or out).strip()}")
        return {"runtime": self.name, "mode": "headless", "terminal": name, "output": out.strip()}

    def send_message(
        self, target: str, message: str, *, wait: bool = False
    ) -> dict[str, Any]:
        env = self._base_env()
        rc, out, err = self._runner([self.hc_bin, "send", target, message], env)
        if rc != 0:
            raise RuntimeError(f"hc send failed (rc={rc}): {(err or out).strip()}")
        result: dict[str, Any] = {"runtime": self.name, "target": target, "sent": True, "output": out.strip()}
        if wait:
            wrc, wout, werr = self._runner([self.hc_bin, "wait", target], env)
            result["wait_rc"] = wrc
            result["wait_output"] = (wout or werr).strip()
            if wrc != 0:
                raise RuntimeError(f"hc wait failed (rc={wrc}): {(werr or wout).strip()}")
        return result

    def read_status(self, target: str) -> dict[str, Any]:
        rc, out, err = self._runner([self.hc_bin, "get", target, "--json"], self._base_env())
        if rc != 0:
            raise RuntimeError(f"hc get failed (rc={rc}): {(err or out).strip()}")
        return json.loads(out or "{}")
