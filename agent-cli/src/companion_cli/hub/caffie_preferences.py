"""Remember Caffie's provider, without storing prompts or granting permissions."""
import json
from companion_cli.storage.store import app_data_root, write_json
from .session_store import _workspace_write_lock


def preferences_path():
    return app_data_root() / 'hub' / 'caffie-v1.json'


def validate(provider):
    if provider is not None and (not isinstance(provider, str) or not provider or len(provider) > 40
            or not all(c.isascii() and (c.isalnum() or c in '-_') for c in provider)):
        raise ValueError('Invalid saved Caffie provider')
    return provider.casefold() if provider else None


def load():
    path = preferences_path()
    if path.is_symlink():
        raise ValueError('Caffie preferences cannot be a symbolic link')
    try:
        with path.open('rb') as stream:
            raw = stream.read(4097)
    except FileNotFoundError:
        return None
    if len(raw) > 4096:
        raise ValueError('Caffie preferences exceed the size limit')
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {'version', 'provider'} or type(data['version']) is not int or data['version'] != 1:
        raise ValueError('Invalid Caffie preferences')
    return validate(data['provider'])


def save(provider):
    provider = validate(provider)
    path = preferences_path()
    with _workspace_write_lock(path.with_suffix('.lock'), label='Caffie preferences'):
        if path.is_symlink():
            raise ValueError('Caffie preferences cannot be a symbolic link')
        write_json(path, {'version': 1, 'provider': provider})
