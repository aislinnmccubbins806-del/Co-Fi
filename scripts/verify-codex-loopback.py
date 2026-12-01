"""Opt-in installed Codex CLI smoke test against a local model simulator."""
from __future__ import annotations

import argparse
import json
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent-cli" / "src"))
from companion_cli.hub.codex import CodexSession
from companion_cli.hub.manager import SessionManager


class ModelSimulator(BaseHTTPRequestHandler):
    calls = 0
    approval_mode = False
    error_mode = False
    contexts: list[tuple[bool, bool, bool]] = []
    requested_models: list[str] = []
    cancel_stream_started = threading.Event()
    finish_cancel_stream = threading.Event()

    def log_message(self, _format: str, *args: object) -> None:
        pass

    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length", "0"))
        if not self.path.startswith("/v1/responses") or size <= 0 or size > 5_000_000:
            self.send_error(400)
            return
        body = json.loads(self.rfile.read(size))
        type(self).calls += 1
        type(self).requested_models.append(body.get("model", ""))
        inputs = json.dumps(body.get("input", []))
        type(self).contexts.append(("FIRST_USER_MARKER" in inputs, "HELLO" in inputs, "SECOND_USER_MARKER" in inputs))
        if type(self).error_mode:
            data = json.dumps({"error": {"message": "Simulated authentication failure", "type": "invalid_request_error"}}).encode()
            self.send_response(401)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        tool = type(self).approval_mode and type(self).calls == 1
        arguments = json.dumps({"cmd": "echo COFAI_TEST > marker.txt", "sandbox_permissions": "require_escalated",
                                "justification": "Test explicit denial for a temporary marker"})
        item = ({"id": "fc_fixture", "type": "function_call", "status": "completed", "name": "exec_command",
                 "call_id": "call_fixture", "arguments": arguments} if tool else
                {"id": "msg_fixture", "type": "message", "status": "completed", "role": "assistant",
                 "content": [{"type": "output_text", "text": "HELLO", "annotations": []}]})
        response = {"id": "resp_fixture", "object": "response", "created_at": 1, "status": "completed",
                    "model": body.get("model", "fixture"), "output": [item],
                    "usage": {"input_tokens": 5, "output_tokens": 1, "total_tokens": 6,
                              "input_tokens_details": {"cached_tokens": 0},
                              "output_tokens_details": {"reasoning_tokens": 0}}}
        if (not type(self).cancel_stream_started.is_set()
                and "CANCEL_USER_MARKER" in json.dumps(body.get("input", [])[-1:])):
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            event = {"type": "response.created", "response": {**response, "status": "in_progress", "output": []}}
            try:
                self.wfile.write(f"event: response.created\ndata: {json.dumps(event)}\n\n".encode())
                self.wfile.flush()
                type(self).cancel_stream_started.set()
                type(self).finish_cancel_stream.wait(15)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return
        events = [
            ("response.created", {"type": "response.created", "response": {**response, "status": "in_progress", "output": []}}),
        ]
        if tool:
            events.extend([
                ("response.output_item.added", {"type": "response.output_item.added", "output_index": 0,
                                                "item": {**item, "status": "in_progress", "arguments": ""}}),
                ("response.function_call_arguments.delta", {"type": "response.function_call_arguments.delta",
                                                             "item_id": item["id"], "output_index": 0, "delta": arguments}),
                ("response.function_call_arguments.done", {"type": "response.function_call_arguments.done",
                                                            "item_id": item["id"], "output_index": 0, "arguments": arguments}),
            ])
        else:
            events.extend([
            ("response.output_item.added", {"type": "response.output_item.added", "output_index": 0,
                                             "item": {**item, "status": "in_progress", "content": []}}),
            ("response.content_part.added", {"type": "response.content_part.added", "item_id": item["id"],
                                              "output_index": 0, "content_index": 0,
                                              "part": {"type": "output_text", "text": "", "annotations": []}}),
            ("response.output_text.delta", {"type": "response.output_text.delta", "item_id": item["id"],
                                             "output_index": 0, "content_index": 0, "delta": "HELLO"}),
            ("response.output_text.done", {"type": "response.output_text.done", "item_id": item["id"],
                                            "output_index": 0, "content_index": 0, "text": "HELLO"}),
            ("response.content_part.done", {"type": "response.content_part.done", "item_id": item["id"],
                                             "output_index": 0, "content_index": 0, "part": item["content"][0]}),
            ])
        events.extend([
            ("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": item}),
            ("response.completed", {"type": "response.completed", "response": response}),
        ])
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
            details = []
            while True:
                try:
                    event = session.events.get_nowait()
                except queue.Empty:
                    break
                if event.get("type") in {"error", "disconnected"}:
                    details.append(str(event.get("diagnostic") or event.get("message") or event.get("reason") or ""))
            raise RuntimeError(f"Session {session.status}: {'; '.join(details)}")
        if time.monotonic() >= deadline:
            raise RuntimeError("Timed out waiting for the Codex CLI")
        time.sleep(0.05)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-executable", default=shutil.which("codex"))
    parser.add_argument("--rust-provider-service", help="explicitly test the experimental Rust provider service")
    parser.add_argument("--check-permission", action="store_true", help="Request and explicitly reject or cancel a temporary tool operation")
    parser.add_argument("--check-models", action="store_true", help="Query the provider model list before sending a turn")
    parser.add_argument("--check-cancel", action="store_true", help="Interrupt a slow simulated turn and verify a subsequent turn")
    parser.add_argument("--check-error", action="store_true", help="Verify a simulated service failure is not reported as completion")
    args = parser.parse_args()
    if sum((args.check_cancel, args.check_permission, args.check_error)) > 1:
        parser.error("Run --check-cancel, --check-permission and --check-error separately")
    executable = args.codex_executable
    ModelSimulator.approval_mode = args.check_permission
    ModelSimulator.error_mode = args.check_error
    if not executable or not Path(executable).is_file() or Path(executable).suffix.lower() in {".cmd", ".bat"}:
        parser.error("Native Codex executable not found; use --codex-executable")
    executable = str(Path(executable).resolve())
    if args.rust_provider_service:
        os.environ["COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE"] = str(Path(args.rust_provider_service).resolve(strict=True))
    server = ThreadingHTTPServer(("127.0.0.1", 0), ModelSimulator)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="cofai-codex-verify-") as directory:
            root = Path(directory)
            config = root / "config"
            config.mkdir()
            (config / "config.toml").write_text(
                'model = "gpt-4.1"\nmodel_provider = "cofai_fixture"\napproval_policy = "on-request"\n'
                '[model_providers.cofai_fixture]\nname = "Cof-Ai local test"\n'
                f'base_url = "http://127.0.0.1:{server.server_port}/v1"\n'
                'env_key = "OPENAI_API_KEY"\nwire_api = "responses"\n', encoding="utf-8")
            for key in list(os.environ):
                if any(word in key.upper() for word in ("OPENAI", "CODEX", "OAUTH_TOKEN", "API_KEY", "PROXY", "AWS_", "AZURE_", "GOOGLE_")):
                    os.environ.pop(key, None)
            for key in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA"):
                os.environ[key] = str(root)
            adapter = CodexSession(executable, root, model="gpt-4.1", env_overrides={
                "CODEX_HOME": str(config), "OPENAI_API_KEY": "local-test-key", "NO_PROXY": "127.0.0.1,localhost"})
            manager = SessionManager()
            try:
                session = manager.add("test", lambda: adapter, "codex")
                wait_until(lambda: session.status == "ready", session)
                while not session.events.empty():
                    session.events.get_nowait()
                if args.check_models:
                    manager.list_models("test")
                    deadline = time.monotonic() + 30
                    model_event = None
                    while time.monotonic() < deadline:
                        try:
                            event = session.events.get(timeout=0.2)
                        except queue.Empty:
                            continue
                        if event.get("type") in {"models", "models_error", "disconnected", "error"}:
                            model_event = event
                            break
                    if model_event is None or model_event.get("type") != "models":
                        raise RuntimeError(f"Codex model list was not available: {model_event}")
                    print(f"Codex supplied {len(model_event['result'].get('models', []))} model entries without a turn.")
                    manager.set_model("test", "gpt-4.1-mini")
                manager.send("test", "FIRST_USER_MARKER: Reply with one word.")
                if args.check_permission:
                    wait_until(lambda: bool(session.approvals) or not session.busy, session)
                    with session.lock:
                        requests = list(session.approvals)
                    if len(requests) != 1:
                        raise RuntimeError("Codex did not present the expected permission request")
                    offered = session.approvals[requests[0]].get("params", {}).get("availableDecisions", [])
                    choice = "decline" if "decline" in offered else "cancel" if "cancel" in offered else None
                    if choice is None:
                        raise RuntimeError("Codex did not offer a supported rejection choice")
                    manager.respond_permission("test", requests[0], choice)
                wait_until(lambda: session.status == "ready", session)
                events = []
                while not session.events.empty():
                    events.append(session.events.get_nowait())
                text = "".join(event.get("message", {}).get("params", {}).get("delta", "") for event in events
                               if event.get("type") == "provider_event"
                               and event.get("message", {}).get("method") == "item/agentMessage/delta")
                if args.check_models and (not ModelSimulator.requested_models or ModelSimulator.requested_models[0] != "gpt-4.1-mini"):
                    raise RuntimeError("The requested Codex model was not used for the turn")
                if args.check_models:
                    print("The next turn used the explicitly selected model.")
                if args.check_error:
                    outcomes = [event for event in events if event.get("type") in {"completed", "stopped", "error"}]
                    if not outcomes or outcomes[-1].get("type") != "error" or any(event.get("type") == "completed" for event in outcomes):
                        raise RuntimeError("The simulated service failure was not reported as an error")
                    print("The simulated service failure was reported as an error, not a completed turn.")
                elif args.check_permission:
                    outcomes = [event.get("type") for event in events if event.get("type") in {"completed", "stopped", "error"}]
                    if (root / "marker.txt").exists() or not outcomes:
                        raise RuntimeError("Unexpected Codex permission outcome")
                    if choice == "cancel" and outcomes[-1] != "stopped":
                        raise RuntimeError("Codex did not report the canceled turn as stopped")
                    if choice == "decline" and (outcomes[-1] != "completed" or text != "HELLO"):
                        raise RuntimeError("Codex did not continue after the declined request")
                    print(f"Codex presented a tool request; explicit {choice} prevented the temporary write. Turn outcome: {outcomes[-1]}.")
                else:
                    if text != "HELLO" or not any(event.get("type") == "completed" for event in events) or ModelSimulator.calls != 1:
                        raise RuntimeError("Unexpected Codex turn outcome")
                    print("Codex initialized and streamed a completed turn through the hub manager.")
                    session_id = session.session_id
                    manager.close_session("test")
                    resumed = CodexSession(executable, root, resume_id=session_id, env_overrides={
                        "CODEX_HOME": str(config), "OPENAI_API_KEY": "local-test-key", "NO_PROXY": "127.0.0.1,localhost"})
                    restored = manager.add("resumed", lambda: resumed, "codex")
                    wait_until(lambda: restored.status == "ready", restored)
                    history = []
                    while not restored.events.empty():
                        event = restored.events.get_nowait()
                        message = event.get("message", {})
                        if event.get("type") == "provider_event" and message.get("method") == "cofai/resumed_history":
                            history = message.get("params", {}).get("messages", [])
                    if (ModelSimulator.calls != 1
                            or not any(item.get("role") == "user" and "FIRST_USER_MARKER" in item.get("text", "") for item in history)
                            or not any(item.get("role") == "agent" and "HELLO" in item.get("text", "") for item in history)):
                        raise RuntimeError("Resume did not restore history without a new model request")
                    manager.send("resumed", "SECOND_USER_MARKER")
                    wait_until(lambda: restored.status == "ready", restored)
                    if ModelSimulator.calls != 2 or ModelSimulator.contexts[-1] != (True, True, True):
                        raise RuntimeError("Resumed model request did not contain the expected prior context")
                    print("Resume restored history and prior context without sending a prompt automatically.")
                    if args.check_cancel:
                        while not restored.events.empty():
                            restored.events.get_nowait()
                        manager.send("resumed", "CANCEL_USER_MARKER")
                        if not ModelSimulator.cancel_stream_started.wait(15):
                            raise RuntimeError("The slow model stream did not start")
                        wait_until(lambda: bool(restored.turn_id), restored)
                        manager.cancel("resumed")
                        wait_until(lambda: restored.status == "ready" and not restored.cancel_in_flight, restored)
                        events = []
                        while not restored.events.empty():
                            events.append(restored.events.get_nowait().get("type"))
                        if "stopped" not in events or "completed" in events:
                            raise RuntimeError("Codex cancellation did not report a stopped turn")
                        ModelSimulator.finish_cancel_stream.set()
                        manager.send("resumed", "AFTER_CANCEL_MARKER")
                        wait_until(lambda: restored.status == "ready", restored)
                        events = []
                        while not restored.events.empty():
                            events.append(restored.events.get_nowait().get("type"))
                        if "completed" not in events:
                            raise RuntimeError("The next Codex turn did not complete after cancellation")
                        print("Cancellation stopped the slow turn; a subsequent explicit turn completed.")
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
