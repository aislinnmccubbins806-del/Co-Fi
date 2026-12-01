"""Opt-in Claude CLI protocol smoke test against a local model simulator.

This starts the installed executable with an isolated temporary profile and a
dummy API key. It does not establish compatibility with an external service.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent-cli" / "src"))

from companion_cli.hub.claude import ClaudeSession
from companion_cli.hub.manager import SessionManager


class ModelSimulator(BaseHTTPRequestHandler):
    """Ask twice for a temporary file write, then return a final message."""

    calls = 0
    contexts: list[tuple[bool, bool, bool]] = []
    shared_codex_context: list[bool] = []
    cancel_stream_started = threading.Event()
    finish_cancel_stream = threading.Event()

    def log_message(self, _format: str, *args: object) -> None:
        pass

    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length", "0"))
        if size <= 0 or size > 5_000_000:
            self.send_error(400)
            return
        request = json.loads(self.rfile.read(size))
        type(self).calls += 1
        number = type(self).calls
        messages = json.dumps(request.get("messages", []))
        type(self).contexts.append(("FIRST_USER_MARKER" in messages, "Finished." in messages,
                                    "SECOND_USER_MARKER" in messages))
        type(self).shared_codex_context.append("Context explicitly shared from session codex" in messages and "HELLO" in messages)
        tool = number <= 2
        message = {"id": f"msg_test_{number}", "type": "message", "role": "assistant",
                   "model": request.get("model", "fixture"), "content": [], "stop_reason": None,
                   "stop_sequence": None, "usage": {"input_tokens": 5, "output_tokens": 0}}
        if not request.get("stream"):
            response = {**message, "content": [{"type": "text", "text": "Finished."}],
                        "stop_reason": "end_turn", "usage": {"input_tokens": 5, "output_tokens": 10}}
            data = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if (not type(self).cancel_stream_started.is_set()
                and "CANCEL_USER_MARKER" in json.dumps(request.get("messages", [])[-1:])):
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            event = {"type": "message_start", "message": message}
            try:
                self.wfile.write(f"event: message_start\ndata: {json.dumps(event)}\n\n".encode())
                self.wfile.flush()
                type(self).cancel_stream_started.set()
                type(self).finish_cancel_stream.wait(15)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return
        block = ({"type": "tool_use", "id": f"toolu_test_{number}", "name": "Bash", "input": {}}
                 if tool else {"type": "text", "text": ""})
        delta = ({"type": "input_json_delta", "partial_json": json.dumps(
            {"command": "echo COFAI_TEST > marker.txt", "description": "Write a temporary test marker"})}
                 if tool else {"type": "text_delta", "text": "Finished."})
        events = [
            ("message_start", {"type": "message_start", "message": message}),
            ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": block}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": delta}),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_delta", {"type": "message_delta", "delta": {
                "stop_reason": "tool_use" if tool else "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 10}}),
            ("message_stop", {"type": "message_stop"}),
        ]
        data = "".join(f"event: {name}\ndata: {json.dumps(value)}\n\n" for name, value in events).encode()
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def wait_until(predicate, session, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if session.status in {"error", "disconnected", "closed"}:
            detail = []
            while True:
                try:
                    event = session.events.get_nowait()
                except queue.Empty:
                    break
                if event.get("type") in {"error", "disconnected"}:
                    detail.append(str(event.get("message") or event.get("reason") or ""))
            raise RuntimeError(f"Session {session.status}: {'; '.join(detail)}")
        if time.monotonic() >= deadline:
            raise RuntimeError("Timed out waiting for the Claude CLI")
        time.sleep(0.05)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default = Path(os.environ.get("USERPROFILE", "")) / ".local" / "bin" / "claude.exe"
    parser.add_argument("--claude-executable", type=Path, default=default)
    executable = parser.parse_args().claude_executable.resolve()
    if not executable.is_file():
        parser.error("Claude executable not found; use --claude-executable")
    server = ThreadingHTTPServer(("127.0.0.1", 0), ModelSimulator)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="cofai-claude-verify-") as directory:
            root = Path(directory)
            # Keep this process and its child away from real credentials and
            # provider state; the executable path was resolved before this.
            for key in list(os.environ):
                if any(word in key.upper() for word in ("ANTHROPIC", "CLAUDE_CODE", "OAUTH_TOKEN", "API_KEY", "PROXY", "AWS_", "AZURE_", "GOOGLE_")):
                    os.environ.pop(key, None)
            for key in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA"):
                os.environ[key] = str(root)
            os.environ.update({"CLAUDE_CONFIG_DIR": str(root / "config"), "ANTHROPIC_API_KEY": "local-test-key",
                               "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}",
                               "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "NO_PROXY": "127.0.0.1,localhost"})
            adapter = ClaudeSession(str(executable), root, model="sonnet")
            adapter.transport.argv.insert(1, "--bare")
            manager = SessionManager()
            try:
                session = manager.add("test", lambda: adapter, "claude")
                wait_until(lambda: session.status == "ready", session)
                while not session.events.empty():
                    session.events.get_nowait()
                manager.send("test", "FIRST_USER_MARKER: Write the test marker twice.")
                for choice in ("allow", "deny"):
                    wait_until(lambda: bool(session.approvals), session)
                    if choice == "deny":
                        marker = root / "marker.txt"
                        if not marker.is_file() or marker.read_text(encoding="utf-8").strip() != "COFAI_TEST":
                            raise RuntimeError("The allowed write did not create the expected marker")
                        marker.unlink()
                    with session.lock:
                        if len(session.approvals) != 1:
                            raise RuntimeError("Expected exactly one permission request")
                        request_id = next(iter(session.approvals))
                    manager.respond_permission("test", request_id, choice)
                wait_until(lambda: session.status == "ready", session)
                marker = root / "marker.txt"
                if marker.exists() or ModelSimulator.calls != 3:
                    raise RuntimeError("Unexpected tool outcome")
                print("Claude streamed a turn; allow-once required a second approval, which was denied.")
                if not adapter.session_confirmed:
                    raise RuntimeError("Claude did not confirm the original session")
                session_id = adapter.session_id
                manager.close_session("test")
                resumed = ClaudeSession(str(executable), root, resume_id=session_id)
                resumed.transport.argv.insert(1, "--bare")
                restored = manager.add("resumed", lambda: resumed, "claude")
                wait_until(lambda: restored.status == "ready", restored)
                history = None
                while not restored.events.empty():
                    event = restored.events.get_nowait()
                    message = event.get("message", {})
                    if event.get("type") == "provider_event" and message.get("method") == "cofai/claude_history":
                        history = message.get("params", {}).get("text")
                if not isinstance(history, str) or "FIRST_USER_MARKER" not in history or "Finished." not in history:
                    raise RuntimeError("Claude did not export the expected resumed history")
                if ModelSimulator.calls != 3:
                    raise RuntimeError("Resume unexpectedly sent a model request")
                manager.send("resumed", "SECOND_USER_MARKER")
                wait_until(lambda: restored.status == "ready", restored)
                if (not resumed.session_confirmed or ModelSimulator.calls != 4
                        or ModelSimulator.contexts[-1] != (True, True, True)):
                    raise RuntimeError("The resumed conversation did not include the expected context")
                print("Resume exported provider history, sent no prompt automatically and restored prior context.")
                while not restored.events.empty():
                    restored.events.get_nowait()
                manager.send("resumed", "CANCEL_USER_MARKER")
                if not ModelSimulator.cancel_stream_started.wait(15):
                    raise RuntimeError("The slow model stream did not start")
                manager.cancel("resumed")
                wait_until(lambda: restored.status == "ready", restored)
                events = []
                while not restored.events.empty():
                    events.append(restored.events.get_nowait().get("type"))
                if "stopped" not in events or "completed" in events:
                    raise RuntimeError("Cancellation did not produce a stopped turn")
                print("Cancellation was reported as stopped after the provider aborted the stream.")
                ModelSimulator.finish_cancel_stream.set()
                manager.send("resumed", "AFTER_CANCEL_MARKER")
                wait_until(lambda: restored.status == "ready", restored)
                events = []
                while not restored.events.empty():
                    events.append(restored.events.get_nowait().get("type"))
                if "completed" not in events:
                    raise RuntimeError("The next turn did not complete after cancellation")
                print("A subsequent explicit turn completed in the same session.")
                print("The model was simulated locally; authenticated service behavior was not tested.")
            finally:
                ModelSimulator.finish_cancel_stream.set()
                manager.close()
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
