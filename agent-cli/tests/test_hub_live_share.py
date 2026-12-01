"""Two local ACP processes exercise an explicit partial-response handoff."""
import sys
import tempfile
import time
import unittest
from collections import deque
from pathlib import Path

from companion_cli.hub.kiro import KiroSession
from companion_cli.hub.terminal import Hub
from companion_cli.hub.transport import JsonRpcProcess


FIXTURE = r'''import json,pathlib,sys,time
kind, gate, capture = sys.argv[1:]
def send(message):
    print(json.dumps({'jsonrpc':'2.0', **message}), flush=True)
for line in sys.stdin:
    message=json.loads(line)
    method=message.get('method')
    if method=='initialize':
        send({'id':message['id'],'result':{'protocolVersion':1,'agentCapabilities':{}}})
    elif method=='session/new':
        send({'id':message['id'],'result':{'sessionId':kind}})
    elif method=='session/prompt':
        if kind=='source':
            send({'method':'session/update','params':{'sessionId':kind,'update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'EARLY_SNAPSHOT'}}}})
            deadline=time.monotonic()+15
            while not pathlib.Path(gate).exists() and time.monotonic()<deadline:
                time.sleep(.01)
            send({'method':'session/update','params':{'sessionId':kind,'update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'_LATE_TEXT'}}}})
        else:
            pathlib.Path(capture).write_text(message['params']['prompt'][0]['text'],encoding='utf-8')
        send({'id':message['id'],'result':{'stopReason':'end_turn'}})
'''


class LiveShareIntegrationTests(unittest.TestCase):
    def test_reviewed_live_snapshot_stays_frozen_and_goes_only_to_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gate, capture = root / "gate", root / "capture"
            hub = Hub(root)
            for name in ("source", "target"):
                adapter = KiroSession(sys.executable, root)
                adapter.transport = JsonRpcProcess([sys.executable, "-u", "-c", FIXTURE,
                                                   name, str(gate), str(capture)], root)
                hub.lines[name] = deque()
                hub.responses[name] = ""
                hub.current_response[name] = ""
                hub.scroll[name] = 0
                hub.manager.add(name, lambda adapter=adapter: adapter, provider="kiro")
            def wait(predicate):
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    hub.poll()
                    if predicate():
                        return
                    time.sleep(0.01)
                self.fail(f"Timed out; notice={hub.notice}")
            try:
                wait(lambda: all(s.status == "ready" for s in hub.manager.sessions.values()))
                self.assertTrue(hub.submit("begin task"), hub.notice)
                wait(lambda: "EARLY_SNAPSHOT" in hub.current_response["source"])
                hub.selected = 1
                self.assertTrue(hub.submit("/share-live source"), hub.notice)
                self.assertFalse(capture.exists())
                gate.write_text("continue", encoding="utf-8")
                wait(lambda: hub.manager.sessions["source"].status == "ready")
                self.assertIn("_LATE_TEXT", hub.responses["source"])
                self.assertFalse(capture.exists())
                self.assertTrue(hub.submit("/send-share"), hub.notice)
                wait(capture.exists)
                sent = capture.read_text(encoding="utf-8")
                self.assertIn("Partial response snapshot", sent)
                self.assertIn("EARLY_SNAPSHOT", sent)
                self.assertNotIn("_LATE_TEXT", sent)
            finally:
                gate.write_text("continue", encoding="utf-8")
                hub.close()
