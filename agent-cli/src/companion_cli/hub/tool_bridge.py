"""Loopback dispatch for the Rust MCP frontend; holds no provider credentials."""
import json
import secrets
import socket
import threading


class ToolBridge:
    def __init__(self, controller):
        self.controller = controller
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.socket.bind(('127.0.0.1', 0))
        self.socket.listen(4)
        self.socket.settimeout(.2)
        self.address = f'127.0.0.1:{self.socket.getsockname()[1]}'
        self.closed = threading.Event()
        self.slots = threading.BoundedSemaphore(4)
        self.entries = {}
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.serve, daemon=True, name='cofai-agent-tool-bridge')
        self.thread.start()

    def grant(self, parent):
        from .agent_tools import ToolRunner
        token = secrets.token_hex(32)
        with self.lock:
            self.entries[token] = (parent, ToolRunner(self.controller, parent), threading.Lock())
        return token

    def reset(self, parent):
        with self.lock:
            entries = [entry for entry in self.entries.values() if entry[0] == parent]
        for _, runner, lock in entries:
            if not lock.acquire(blocking=False):
                raise ValueError('Wait for the active MCP helper call before resetting its budget')
            try:
                runner.end()
            finally:
                lock.release()

    def drop(self, parent):
        with self.lock:
            self.entries = {token: entry for token, entry in self.entries.items() if entry[0] != parent}

    def serve(self):
        while not self.closed.is_set():
            try:
                client, _ = self.socket.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            if not self.slots.acquire(blocking=False):
                client.close()
                continue
            try:
                threading.Thread(target=self.handle, args=(client,), daemon=True, name='cofai-agent-tool-client').start()
            except (RuntimeError, OSError):
                # No worker owns this client yet. Resource exhaustion must not
                # kill the listener or permanently consume an admission slot.
                try:
                    client.close()
                except OSError:
                    pass
                finally:
                    self.slots.release()

    def handle(self, client):
        try:
            client.settimeout(5)  # Do not let unauthenticated local clients hold slots indefinitely.
            with client, client.makefile('rb') as stream:
                raw = stream.readline(262145)
                if len(raw) > 262144 or not raw.endswith(b'\n'):
                    return
                request = json.loads(raw)
                if not isinstance(request, dict) or not isinstance(request.get('token'), str):
                    return
                with self.lock:
                    entry = self.entries.get(request['token'])
                if entry is None:
                    response = {'error': 'Tool bridge authorization unavailable'}
                else:
                    parent, runner, call_lock = entry
                    if not any(item[1] == parent and self.controller.hub.manager.sessions.get(item[2]) is item[0]
                               for item in list(self.controller.identities.values())):
                        response = {'error': 'Parent session no longer exists'}
                    elif request.get('method') == 'list':
                        names = list(self.controller.grants.get(parent, set()))
                        response = {'tools': []}
                        for name in names:
                            if name in self.controller.tools:
                                function = self.controller.definition(name)['function']
                                response['tools'].append(dict(name=name, description=function['description'], inputSchema=function['parameters']))
                    elif request.get('method') == 'call' and set(request) == {'token', 'method', 'name', 'input'}:
                        if not isinstance(request['name'], str) or not isinstance(request['input'], str) or not call_lock.acquire(blocking=False):
                            response = {'error': 'Invalid or concurrent agent tool call'}
                        else:
                            try:
                                if runner.run_id is None:
                                    runner.begin()
                                response = {'text': runner.call(request['name'], request['input'])}
                            except Exception:
                                response = {'error': 'Agent tool failed, exhausted its budget or became unavailable; no automatic retry'}
                            finally:
                                call_lock.release()
                    else:
                        response = {'error': 'Unsupported tool bridge request'}
                client.sendall((json.dumps(response) + '\n').encode('utf-8'))
        except (OSError, ValueError, RuntimeError):
            pass
        finally:
            self.slots.release()

    def close(self):
        self.closed.set()
        self.socket.close()
        with self.lock:
            self.entries.clear()
        self.thread.join(timeout=1)
