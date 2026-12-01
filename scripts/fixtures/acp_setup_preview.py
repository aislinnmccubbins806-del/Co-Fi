"""Local setup verifier fixture: records protocol requests, runs no tools/models."""
import json
import sys


def settings(current):
    return [{'id': 'model', 'category': 'model', 'type': 'select',
             'currentValue': current, 'options': [
                 {'value': 'fixture-one', 'name': 'First fixture model'},
                 {'value': 'fixture-two', 'name': 'Second fixture model'}]}]


for line in sys.stdin:
    request = json.loads(line)
    with open(sys.argv[1], 'a', encoding='utf-8') as log:
        log.write(json.dumps(request) + '\n')
    method = request.get('method')
    if method == 'initialize':
        result = {'protocolVersion': 1, 'agentCapabilities': {
            'promptCapabilities': {'image': '--images' in sys.argv[2:]}}}
    elif method == 'session/new':
        result = {'sessionId': 'setup-fixture', 'configOptions': settings('fixture-one')}
    elif method == 'session/set_config_option':
        result = {'configOptions': settings(request['params']['value'])}
    elif method == 'session/prompt':
        if any(c.get('type') == 'text' and c.get('text', '').endswith('COFAI-REVIEW-FIXTURE')
               for c in request['params'].get('prompt', [])):
            print(json.dumps({'id': 'fixture-review', 'method': 'session/request_permission', 'params': {
                'sessionId': 'setup-fixture',
                'toolCall': {'title': 'No native action. Review scrolling fixture. ' * 12 + 'REVIEW-END'},
                'options': [{'optionId': 'allow', 'name': 'Allow once', 'kind': 'allow_once'},
                            {'optionId': 'deny', 'name': 'Deny once', 'kind': 'reject_once'}]}}), flush=True)
            decision = json.loads(sys.stdin.readline())
            with open(sys.argv[1], 'a', encoding='utf-8') as log:
                log.write(json.dumps(decision) + '\n')
            if decision.get('id') != 'fixture-review':
                raise RuntimeError('Unexpected fixture review reply')
        print(json.dumps({'method': 'session/update', 'params': {'sessionId': 'setup-fixture',
              'update': {'sessionUpdate': 'agent_message_chunk', 'content': {
                  'type': 'text', 'text': 'SETUP-FIXTURE-OK'}}}}), flush=True)
        result = {'stopReason': 'end_turn'}
    else:
        continue
    print(json.dumps({'id': request['id'], 'result': result}), flush=True)
