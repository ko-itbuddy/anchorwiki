"""A small LSP client over a server's stdin and stdout. Standard library only.

It starts one server process, answers what the server asks of an editor, and stops the
process together with its children. Every request has a time limit.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from kagkit.ports.lsp import ServerFailed

_NOT_FOUND = -32601


class LspClient:
    def __init__(
        self,
        command: Sequence[str],
        cwd: str,
        *,
        env: Mapping[str, str] | None = None,
        settings: Mapping[str, Any] | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.timeout = timeout
        self.requests = 0
        self.relay: Callable[[str, Any], Any] | None = None  # answers what this client cannot
        self.notes: list[tuple[str, Any]] = []  # notifications the server sent
        self._settings = dict(settings or {})
        self._ids = 0
        self._answers: dict[int, queue.Queue[dict[str, Any]]] = {}
        self._changed = threading.Condition()
        self._writing = threading.Lock()
        self._dead = ""
        own_group: dict[str, Any] = (
            {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
            if os.name == "nt"
            else {"start_new_session": True}
        )
        try:
            self._process = subprocess.Popen(
                list(command), cwd=cwd, env=dict(env) if env is not None else None,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **own_group,
            )
        except OSError as error:
            raise ServerFailed(f"cannot start: {type(error).__name__}") from error
        self._readers = [
            threading.Thread(target=self._read, daemon=True),
            threading.Thread(target=self._drain, daemon=True),
        ]
        for reader in self._readers:
            reader.start()

    @property
    def pid(self) -> int:
        return self._process.pid

    # ---- messages ----------------------------------------------------------

    def request(self, method: str, params: Any, timeout: float | None = None) -> Any:
        return self.wait(self.send(method, params), method, timeout)

    def send(self, method: str, params: Any) -> int:
        """Send a request without waiting, so that many can be on their way at once."""
        self._ids += 1
        number = self._ids
        self._answers[number] = queue.Queue(1)
        if self._dead:
            raise ServerFailed(self._dead)
        self.requests += 1
        self._write({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        return number

    def wait(self, number: int, method: str, timeout: float | None = None) -> Any:
        limit = self.timeout if timeout is None else timeout
        try:
            answer = self._answers[number].get(timeout=limit)
        except queue.Empty:
            self._write({"jsonrpc": "2.0", "method": "$/cancelRequest", "params": {"id": number}})
            raise ServerFailed(f"no answer to {method} in {limit:g} s") from None
        finally:
            self._answers.pop(number, None)
        if "dead" in answer:
            raise ServerFailed(answer["dead"])
        if (error := answer.get("error")) is not None:
            raise ServerFailed(f"{method} refused with code {error.get('code')}")
        return answer.get("result")

    def notify(self, method: str, params: Any) -> None:
        self._write({"jsonrpc": "2.0", "method": method, "params": params})

    def wait_note(self, wanted: Callable[[str, Any], bool], timeout: float) -> bool:
        """Wait until the server has sent a notification that `wanted` accepts."""
        end = time.monotonic() + timeout
        with self._changed:
            while not any(wanted(method, params) for method, params in self.notes):
                left = end - time.monotonic()
                if left <= 0 or self._dead:
                    return False
                self._changed.wait(left)
            return True

    def _write(self, message: dict[str, Any]) -> None:
        body = json.dumps(message).encode("utf-8")
        try:
            with self._writing:
                assert self._process.stdin is not None
                self._process.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
                self._process.stdin.flush()
        except (OSError, ValueError) as error:
            raise ServerFailed(self._dead or f"stopped: {type(error).__name__}") from error

    # ---- reading -----------------------------------------------------------

    def _read(self) -> None:
        stream = self._process.stdout
        assert stream is not None
        reason = "stopped by itself"
        try:
            while True:
                length = 0
                while (header := stream.readline()) not in (b"\r\n", b"\n"):
                    if not header:
                        return
                    name, _, value = header.partition(b":")
                    if name.strip().lower() == b"content-length":
                        length = int(value)
                body = stream.read(length)
                if len(body) < length:
                    return
                self._handle(json.loads(body))
        except (OSError, ValueError, ServerFailed) as error:
            reason = f"unreadable answer: {type(error).__name__}"
        finally:
            with self._changed:
                self._dead = reason
                self._changed.notify_all()
            for waiting in list(self._answers.values()):
                try:
                    waiting.put_nowait({"dead": reason})
                except queue.Full:
                    pass

    def _handle(self, message: dict[str, Any]) -> None:
        if "method" not in message:
            waiting = self._answers.get(message.get("id", -1))
            if waiting is not None:
                waiting.put(message)
        elif "id" in message:
            answer = self._reply(message)
            if answer is None:  # on a thread of its own: the answer may need this reader
                threading.Thread(target=self._pass_on, args=(message,), daemon=True).start()
            else:
                self._write({"jsonrpc": "2.0", "id": message["id"], **answer})
        else:
            with self._changed:
                if message["method"] not in ("textDocument/publishDiagnostics", "window/logMessage"):
                    self.notes.append((message["method"], message.get("params")))
                self._changed.notify_all()

    def _pass_on(self, message: dict[str, Any]) -> None:
        answer: dict[str, Any]
        try:
            assert self.relay is not None
            answer = {"result": self.relay(message["method"], message.get("params"))}
        except ServerFailed as error:
            answer = {"error": {"code": _NOT_FOUND, "message": str(error)}}
        try:
            self._write({"jsonrpc": "2.0", "id": message["id"], **answer})
        except ServerFailed:
            pass  # it stopped meanwhile; whoever waits for it hears that

    def _reply(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method, params = message["method"], message.get("params") or {}
        if method == "workspace/configuration":
            return {"result": [self._setting(item.get("section")) for item in params.get("items", [])]}
        if method == "workspace/applyEdit":
            return {"result": {"applied": False}}
        if method in ("client/registerCapability", "client/unregisterCapability",
                      "window/workDoneProgress/create", "window/showMessageRequest"):
            return {"result": None}
        if self.relay is not None:
            return None
        return {"error": {"code": _NOT_FOUND, "message": "not supported"}}

    def _setting(self, section: str | None) -> Any:
        found: Any = self._settings
        for part in section.split(".") if section else []:
            found = found.get(part) if isinstance(found, dict) else None
        return found

    def _drain(self) -> None:
        """Keep stderr from filling up; nothing of it is shown, it may quote source code."""
        assert self._process.stderr is not None
        try:
            while self._process.stderr.read(65536):
                pass
        except (OSError, ValueError):
            pass

    # ---- stopping ----------------------------------------------------------

    def close(self) -> None:
        if self._process.poll() is None:
            try:
                self.request("shutdown", None, timeout=5)
                self.notify("exit", None)
                self._process.wait(timeout=5)
            except (ServerFailed, subprocess.TimeoutExpired):
                pass
        self._kill()
        for reader in self._readers:
            reader.join(timeout=2)
        for stream in (self._process.stdin, self._process.stdout, self._process.stderr):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass

    def _kill(self) -> None:
        """Stop the server and the processes it started; a wrapper script leaves a child behind."""
        if os.name == "nt":
            if self._process.poll() is None:
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(self._process.pid)],
                    capture_output=True, check=False,
                )
        else:
            try:
                os.killpg(self._process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        try:
            self._process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._process.kill()
