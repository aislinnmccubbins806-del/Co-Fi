"""Opt-in disposable SoundCraft import/mix/save/reopen/export check; no models."""
import argparse
import json
import math
from pathlib import Path
import struct
import sys
import tempfile
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agent-cli/src'))
from companion_cli.hub.craft_session import CraftSession
from companion_cli.hub.creative_apps import detect_apps
from companion_cli.hub.transport import RemoteRpcError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='Authorize only this generated audio fixture in a new workspace')
    if not parser.parse_args().run:
        parser.error('--run is required')
    workspace = Path(tempfile.mkdtemp(prefix='soundcraft-native-', dir=ROOT / '.tools'))
    print('Artifacts:', workspace, flush=True)
    report = {'passed': False, 'calls': [], 'scope': 'Local native audio creation; no model or listening review'}
    source = workspace / 'source.wav'
    samples = [round(8000 * math.sin(2 * math.pi * 440 * i / 48000)) for i in range(12000)]
    with wave.open(str(source), 'wb') as audio:
        audio.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
        audio.writeframes(struct.pack('<' + 'h' * len(samples), *samples))
    original = source.read_bytes()
    app = detect_apps()['soundcraft']
    def connect():
        s = CraftSession(ROOT / '.tools/cofai-rust-target/release/cofai-command-core.exe', workspace, app, 'soundcraft')
        s.start()
        return s
    session = connect()
    def rejected(method, params):
        try:
            session.backend.request(method, params)
        except RemoteRpcError:
            return
        raise AssertionError('Expected rejection: ' + method)
    def call(tool, args):
        staged = session.backend.request('stage', {'tool': tool, 'arguments': args})
        session.backend.request('decide', {'id': staged['id'], 'allow': True})
        result = session.backend.request('run', {'id': staged['id']}, timeout=310)
        report['calls'].append({'tool': tool, 'arguments': args, 'result': result})
        if result.get('isError'):
            raise RuntimeError(str(result)[:2000])
        rejected('run', {'id': staged['id']})
        return result
    try:
        for tool in ('batch', 'menu_invoke', 'ui_set'):
            rejected('stage', {'tool': tool, 'arguments': {}})
        for command in ('transport.play', 'transport.record', 'mix.instrument', 'session.open'):
            rejected('stage', {'tool': 'execute', 'arguments': {'command': command, 'params': {}}})
        rejected('stage', {'tool': 'import_audio', 'arguments': {'path': str(workspace.parent / 'outside.wav')}})
        rejected('stage', {'tool': 'bounce_mix', 'arguments': {'path': str(workspace.parent / 'outside.wav')}})
        target = workspace / 'mix.wav'
        denied = session.backend.request('stage', {'tool': 'bounce_mix', 'arguments': {'path': str(target)}})
        rejected('run', {'id': denied['id']})
        session.backend.request('decide', {'id': denied['id'], 'allow': False})
        rejected('run', {'id': denied['id']})
        assert not target.exists()
        call('new_session', {'name': 'Cof-Ai audio check', 'sample_rate': 48000})
        imported = call('import_audio', {'path': str(source), 'at': 0})
        content = imported.get('structuredContent') or json.loads('\n'.join(c['text'] for c in imported['content'] if c.get('type') == 'text'))
        track = content['imported'][0]['track']
        call('execute', {'command': 'edit.select', 'params': {'tracks': [track]}})
        call('execute', {'command': 'mix.volume', 'params': {'db': -6}})
        call('inspect_session', {'detail': 'full'})
        saved = workspace / 'audio.scraft'
        call('save_session', {'path': str(saved)})
        assert saved.is_file() and saved.stat().st_size > 0
        session.close()
        session = connect()
        call('open_session', {'path': str(saved)})
        call('inspect_session', {'detail': 'full'})
        call('bounce_mix', {'path': str(target), 'format': 'wav', 'bit_depth': '16', 'start': 0, 'end': .25, 'normalize': False})
        with wave.open(str(target), 'rb') as audio:
            report['audio'] = {'channels': audio.getnchannels(), 'sample_rate': audio.getframerate(),
                               'frames': audio.getnframes(), 'sample_width': audio.getsampwidth()}
            assert audio.getframerate() == 48000 and audio.getsampwidth() == 2
            assert audio.getnframes() == 12000 and audio.getnchannels() in (1, 2)
            data = audio.readframes(audio.getnframes())
        output = struct.unpack('<' + 'h' * (len(data) // 2), data)
        peak = max(abs(v) for v in output)
        assert 100 < peak < 5000, f'Unexpected attenuated audio peak: {peak}'
        report['audio']['peak'] = peak
        assert source.read_bytes() == original
        report['passed'] = True
        print('Native denial, import, mixing, save/fresh reopen and non-silent WAV export passed.', flush=True)
    finally:
        session.close()
        (workspace / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('Report:', workspace / 'report.json', flush=True)


if __name__ == '__main__':
    main()
