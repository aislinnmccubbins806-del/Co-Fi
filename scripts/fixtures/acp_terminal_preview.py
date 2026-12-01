"""Local ACP fixture for terminal-fixture-preview; executes no user action."""
import json
import sys

pending = None

def send(value):
    print(json.dumps(value), flush=True)

for line in sys.stdin:
    message = json.loads(line)
    method = message.get('method')
    if method == 'initialize':
        result = {'protocolVersion': 1, 'agentCapabilities': {}}
    elif method == 'session/new':
        result = {'sessionId': 'local-fixture'}
    elif method == 'session/prompt':
        pending = message['id']
        send({'method': 'session/update', 'params': {'sessionId': 'local-fixture', 'update': {
            'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'Fixture is working. '}}}})
        send({'id': 'approval-1', 'method': 'session/request_permission', 'params': {
            'sessionId': 'local-fixture', 'toolCall': {'title': 'Fixture-only review; no action is executed'},
            'options': [{'optionId': 'deny', 'name': 'Deny', 'kind': 'reject_once'},
                        {'optionId': 'allow', 'name': 'Allow', 'kind': 'allow_once'}]}})
        continue
    elif message.get('id') == 'approval-1' and pending is not None:
        choice = message.get('result', {}).get('outcome', {}).get('optionId', 'cancelled')
        send({'method': 'session/update', 'params': {'sessionId': 'local-fixture', 'update': {
            'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'Decision: ' + str(choice)}}}})
        send({'id': pending, 'result': {'stopReason': 'end_turn'}})
        pending = None
        continue
    else:
        continue
    send({'id': message['id'], 'result': result})
