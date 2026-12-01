"""The bridge must recover when allocating a client worker fails."""
import json
import socket
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from companion_cli.hub.tool_bridge import ToolBridge


class ToolBridgeWorkerFailureTests(unittest.TestCase):
    def test_failed_worker_closes_client_restores_slot_and_accepts_next_connection(self):
        for failure in (RuntimeError("can't start new thread"), OSError('resource unavailable')):
            with self.subTest(failure=type(failure).__name__):
                bridge = ToolBridge(SimpleNamespace())
                original_start = threading.Thread.start
                failed = threading.Event()
                started = []

                def start(thread):
                    if thread.name == 'cofai-agent-tool-client' and not failed.is_set():
                        failed.set()
                        raise failure
                    started.append(thread)
                    return original_start(thread)

                host, port = bridge.address.split(':')
                try:
                    with patch('companion_cli.hub.tool_bridge.threading.Thread.start', new=start):
                        with socket.create_connection((host, int(port)), timeout=2) as client:
                            client.settimeout(2)
                            self.assertTrue(failed.wait(2), 'Bridge never attempted the first worker')
                            self.assertEqual(client.recv(1), b'', 'Unowned client was not closed')
                        self.assertTrue(bridge.thread.is_alive(), 'Client failure killed the listener')
                        with socket.create_connection((host, int(port)), timeout=2) as client:
                            client.settimeout(2)
                            client.sendall(b'{"token":"invalid","method":"list"}\n')
                            with client.makefile('rb') as stream:
                                response = json.loads(stream.readline())
                            self.assertEqual(response, {'error': 'Tool bridge authorization unavailable'})
                        for thread in started:
                            thread.join(timeout=2)
                            self.assertFalse(thread.is_alive(), 'Follow-up worker did not finish')
                        # Exercise public acquire/release rather than internal
                        # semaphore counters: every admission slot is reusable.
                        acquired = 0
                        try:
                            for _ in range(4):
                                self.assertTrue(bridge.slots.acquire(blocking=False), 'A client slot leaked')
                                acquired += 1
                            self.assertFalse(bridge.slots.acquire(blocking=False))
                        finally:
                            for _ in range(acquired):
                                bridge.slots.release()
                finally:
                    bridge.close()
