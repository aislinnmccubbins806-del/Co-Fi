"""Local app-server protocol fixture; no models, tools or network calls."""
import json
from pathlib import Path
import sys

log_path = Path(__file__).resolve().with_name('codex-protocol.jsonl')
for line in sys.stdin:
    request = json.loads(line)
    with log_path.open('a', encoding='utf-8') as log:
        log.write(json.dumps(request) + '\n')
    method = request.get('method')
    if method == 'initialize':
        result = {}
    elif method == 'thread/start':
        result = {'thread': {'id': 'image-thread'}}
    elif method == 'turn/start':
        result = {'turn': {'id': 'image-turn'}}
    else:
        continue
    print(json.dumps({'id': request['id'], 'result': result}), flush=True)
    if method == 'turn/start':
        print(json.dumps({'method': 'item/agentMessage/delta', 'params': {
            'threadId': 'image-thread', 'turnId': 'image-turn', 'delta': 'CODEX-IMAGE-FIXTURE-OK'}}), flush=True)
        print(json.dumps({'method': 'turn/completed', 'params': {
            'threadId': 'image-thread', 'turn': {'id': 'image-turn', 'status': 'completed'}}}), flush=True)
