"""User-owned API workflow settings; network execution belongs to Rust."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from companion_cli.storage.store import app_data_root, write_json
from .session_store import _workspace_write_lock


def registry_path():
    return app_data_root() / 'hub' / 'api-workflows.json'


def validate(config):
    if not isinstance(config, dict) or set(config) != {'name', 'endpoint', 'key_env', 'kind', 'model'}:
        raise ValueError('API workflow requires name, endpoint, key_env, kind and model')
    if not all(isinstance(value, str) for value in config.values()):
        raise ValueError('API workflow fields must be strings')
    if not re.fullmatch(r'[a-z0-9_-]{1,40}', config['name']):
        raise ValueError('API name must use 1-40 lowercase letters, numbers, underscores or hyphens')
    if not re.fullmatch(r'[A-Z_][A-Z0-9_]{0,79}', config['key_env']):
        raise ValueError('Use an environment variable NAME, never the actual key')
    endpoint = urlsplit(config['endpoint'])
    port = endpoint.port
    if (endpoint.scheme != 'https' or not endpoint.hostname or endpoint.username or endpoint.password
            or endpoint.query or endpoint.fragment or len(config['endpoint']) > 2048
            or not config['endpoint'].isascii() or '\\' in config['endpoint']
            or (port is not None and not 1 <= port <= 65535)
            or any(ord(c) < 33 for c in config['endpoint'])):
        raise ValueError('Use an HTTPS endpoint without credentials, query or fragment')
    if config['kind'] not in {'chat', 'json'}:
        raise ValueError('Workflow kind must be chat or json')
    if len(config['model']) > 256 or any(not c.isprintable() for c in config['model']):
        raise ValueError('Invalid model ID')
    if config['kind'] == 'chat' and not config['model']:
        raise ValueError('A chat workflow requires an explicit default model')
    return dict(config)


def load_workflows():
    path = registry_path()
    if path.is_symlink():
        raise ValueError('Refusing symbolic-link API settings')
    if not path.exists():
        return {}
    with path.open('rb') as file:
        raw = file.read(128001)
    if len(raw) > 128000:
        raise ValueError('API settings exceed size limit')
    doc = json.loads(raw)
    if not isinstance(doc, dict) or doc.get('version') != 1 or not isinstance(doc.get('workflows'), list) or len(doc['workflows']) > 64:
        raise ValueError('Unsupported API settings')
    result = {}
    for item in doc['workflows']:
        item = validate(item)
        if item['name'] in result:
            raise ValueError('Duplicate API workflow names')
        result[item['name']] = item
    return result


def save_workflows(configs):
    configs = [validate(config) for config in configs]
    path = registry_path()
    with _workspace_write_lock(path.with_suffix('.lock'), label='API settings'):
        existing = load_workflows()
        for config in configs:
            if config['name'] in existing:
                raise ValueError('API name already exists; remove it explicitly before replacing')
            existing[config['name']] = config
        if len(existing) > 64:
            raise ValueError('API workflow limit reached')
        doc = {'version': 1, 'workflows': list(existing.values())}
        if len(json.dumps(doc).encode()) > 128000:
            raise ValueError('API settings exceed size limit')
        write_json(path, doc)


def remove_workflow(name):
    path = registry_path()
    with _workspace_write_lock(path.with_suffix('.lock'), label='API settings'):
        existing = load_workflows()
        if name not in existing:
            raise ValueError('API workflow not found')
        del existing[name]
        write_json(path, {'version': 1, 'workflows': list(existing.values())})


def freeai_presets(key_env='FREE_AI_API_KEY'):
    return [dict(name=name, endpoint='https://api.free.ai/v1/' + route,
                 key_env=key_env, kind=kind, model=model) for name, route, kind, model in (
        ('freeai', 'chat/', 'chat', 'qwen7b'),
        ('freeai-image', 'image/generate/', 'json', 'sdxl'),
        ('freeai-video', 'video/generate/', 'json', ''),
        ('freeai-tts', 'tts/', 'json', 'kokoro'),
        ('freeai-translate', 'translate/', 'json', ''),
    )]
