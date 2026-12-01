"""Bounded conversation snapshots and a serialized Rust persistence worker."""
from __future__ import annotations
from collections import deque
import hashlib
import json
from pathlib import Path
import queue
import threading

from .rust_command_backend import RustCommandBackend


class Conversation:
    def __init__(self, session):
        self.session = session
        self.entries = []
        self._bytes = 0
        self.truncated = False
        self.generation = 0
        self.saved_generation = -1
        self.token = None
        self.identity = None
        self.root = None
        self.loading = False
        self.last_submit = 0.0

    def append(self, speaker, text, *, stream=False):
        if not text:
            return
        prefix = speaker + ': '
        if stream and self.entries and self.entries[-1].startswith(prefix) and len(self.entries[-1]) < 8192:
            room = 8192 - len(self.entries[-1])
            self._bytes -= self._size(self.entries[-1])
            self.entries[-1] += text[:room]
            self._bytes += self._size(self.entries[-1])
            text = text[room:]
        while text:
            self.entries.append(prefix + text[:8192-len(prefix)])
            self._bytes += self._size(self.entries[-1])
            text = text[8192-len(prefix):]
        self.trim(recount=False)
        self.generation += 1

    @staticmethod
    def _size(item):
        return len(json.dumps(item, ensure_ascii=False).encode('utf-8')) + 1

    def trim(self, *, recount=True):
        # Serialized UTF-8 may expand to six bytes per control character.
        if recount:
            self._bytes = sum(self._size(item) for item in self.entries)
        count = 0
        while len(self.entries) - count > 2000 or self._bytes > 800_000:
            self._bytes -= self._size(self.entries[count])
            count += 1
        if count:
            del self.entries[:count]
            self.truncated = True

    def snapshot(self, name):
        provider, session_id = self.identity
        return {'version': 1, 'name': name, 'provider': provider, 'session_id': session_id,
                'entries': list(self.entries), 'truncated': self.truncated}


class ConversationWriter:
    def __init__(self, executable):
        self.executable = executable
        self.results = queue.Queue()
        self._condition = threading.Condition()
        self._pending = {}
        self._order = deque()
        self._revisions = {}
        self._failed = set()
        self._stopping = False
        self._active = False
        self._active_token = None
        self._retiring = set()
        self._thread = None

    def submit(self, action, token, root, identity, snapshot=None):
        with self._condition:
            if self._stopping:
                raise RuntimeError('Conversation writer is closing')
            if token in self._retiring:
                raise RuntimeError('Conversation log is retiring')
            if token not in self._pending:
                if len(self._pending) >= 100:
                    raise RuntimeError('Conversation save queue is full')
            work = (action, Path(root), identity, snapshot)
            # Start before accepting work, under the same condition lock. If
            # allocation fails there is no queued request to execute later,
            # and close/retry must not see an unstarted worker object.
            if self._thread is None:
                worker = threading.Thread(target=self._work, daemon=True, name='cofai-conversation-log')
                worker.start()
                self._thread = worker
            if token not in self._pending:
                self._order.append(token)
            self._pending[token] = work
            self._condition.notify()

    def _work(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._order or self._stopping)
                if not self._order:
                    return
                token = self._order.popleft()
                action, root, identity, snapshot = self._pending.pop(token)
                self._active = True
                self._active_token = token
            backend = None
            try:
                if token in self._failed and action != 'remove':
                    continue
                root.mkdir(parents=True, exist_ok=True)
                backend = RustCommandBackend(self.executable, root)
                if backend.start().get('transcript_versions') != [1]:
                    raise RuntimeError('Rebuild the Rust backend for local conversation logs')
                provider, session_id = identity
                key = hashlib.sha256((provider + '\0' + session_id).encode('utf-8')).hexdigest()
                params = {'key': key, 'provider': provider, 'session_id': session_id}
                if action == 'load' or token not in self._revisions:
                    loaded = backend._call('transcript.load', params)
                    self._revisions[token] = loaded['revision']
                    if action == 'save' and loaded['snapshot'] is not None:
                        raise RuntimeError('A local log already exists; resume the saved session before continuing it')
                if action == 'load':
                    result = loaded
                elif action == 'save':
                    result = backend._call('transcript.save', {'key': key, 'snapshot': snapshot,
                                            'expected_revision': self._revisions[token]})
                    self._revisions[token] = result['revision']
                else:
                    result = backend._call('transcript.remove', {**params, 'expected_revision': self._revisions[token]})
                    self._revisions.pop(token, None)
                self.results.put((action, token, result, None))
            except Exception as exc:
                self._failed.add(token)
                self.results.put((action, token, None, str(exc)))
            finally:
                if backend is not None:
                    try:
                        backend.close()
                    except Exception:
                        self._failed.add(token)
                        self.results.put((action, token, None, 'Local log backend cleanup failed'))
                with self._condition:
                    self._active = False
                    self._active_token = None
                    if token in self._retiring and token not in self._pending:
                        self._retire(token)
                    self._condition.notify_all()

    def _retire(self, token):
        self._revisions.pop(token, None)
        self._failed.discard(token)
        self._retiring.discard(token)
        self.results.put(('retired', token, None, None))

    def release(self, token):
        """Forget token state after its already queued work has finished."""
        with self._condition:
            if self._active_token is token or token in self._pending:
                self._retiring.add(token)
            else:
                self._retire(token)

    def flush(self, timeout=5):
        with self._condition:
            return self._condition.wait_for(lambda: not self._order and not self._active, timeout)

    def close(self, timeout=5):
        with self._condition:
            self._stopping = True
            self._condition.notify()
        if self._thread is not None:
            self._thread.join(timeout)
            return not self._thread.is_alive()
        return True
