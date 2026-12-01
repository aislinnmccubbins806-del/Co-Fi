"""Opt-in FilmCraft native fixture discovery/creation. No model account or live editor."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agent-cli/src'))
from companion_cli.hub.creative_apps import detect_apps
from companion_cli.hub.transport import JsonRpcProcess


def document(result):
    return json.loads('\n'.join(c['text'] for c in result.get('content', []) if c.get('type') == 'text'))


def check_sequence(value):
    sequence = value['sequence']
    if sequence['name'] != 'Cof-Ai sequence' or sequence['durationFrames'] != 24:
        raise ValueError('Expected the named one-second sequence')
    if (sequence['settings']['width'], sequence['settings']['height']) != (64, 64):
        raise ValueError('Sequence dimensions changed')
    if sum(len(track['items']) for track in sequence['video']) != 1:
        raise ValueError('Expected exactly one timeline clip')
    return sequence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='Create only the bundled disposable sequence fixture')
    args = parser.parse_args()
    if not args.run:
        parser.error('--run is required')
    executable = detect_apps().get('filmcraft')
    if executable is None:
        raise SystemExit('FilmCraft CLI not found')
    directory = Path(tempfile.mkdtemp(prefix='filmcraft-native-', dir=ROOT / '.tools'))
    report = {'passed': False, 'scope': 'Native FilmCraft only; not the Cof-Ai adapter, approval boundary or a model test', 'calls': []}
    process = None
    print('Artifacts:', directory, flush=True)

    def start(project=None):
        argv = [str(executable), '--data-dir', str(directory / 'data')]
        if project:
            argv += ['--project', str(project)]
        process = JsonRpcProcess(argv + ['mcp'], directory, jsonrpc=True)
        process.start()
        try:
            result = process.request('initialize', {'protocolVersion': '2024-11-05', 'capabilities': {},
                                      'clientInfo': {'name': 'cofai-native-check', 'version': '1'}})
            if result.get('protocolVersion') != '2024-11-05':
                raise ValueError('Unexpected MCP protocol')
            process.notify('notifications/initialized', {})
            return process
        except BaseException:
            process.close()
            raise

    def call(name, arguments):
        result = process.request('tools/call', {'name': name, 'arguments': arguments}, timeout=60)
        # Keep binary data out of the report; save a returned PNG separately.
        record = {'tool': name, 'arguments': arguments,
                  'result': {**result, 'content': [
                      {k: v for k, v in c.items() if k != 'data'} if c.get('type') == 'image' else c
                      for c in result.get('content', [])]}}
        report['calls'].append(record)
        if result.get('isError'):
            raise ValueError('Native tool failed: ' + json.dumps(record)[:1500])
        return result

    try:
        process = start()
        catalogue = process.request('tools/list', {})
        report['tools'] = [t['name'] for t in catalogue.get('tools', [])]
        for identifier, params in [
            ('file.newProject', {'name': 'Cof-Ai native verification'}),
            ('file.newSequence', {'name': 'Cof-Ai sequence', 'width': 64, 'height': 64, 'fps': 24,
                                  'video': 1, 'audio': 0}),
            ('file.newColorMatte', {'color': '#94e2d5', 'seconds': 1}),
        ]:
            call('command_run', {'id': identifier, 'params': params})
        state = document(call('doc_inspect', {}))
        mattes = [c for c in state['project']['root']['children'] if c['name'] == 'Color Matte' and c['type'] == 'Synthetic']
        if len(mattes) != 1:
            raise ValueError('Expected exactly one generated color matte')
        call('command_run', {'id': 'source.open', 'params': {'item': mattes[0]['item']}})
        call('command_run', {'id': 'source.insert', 'params': {'matchSequence': False}})
        report['created'] = document(call('doc_inspect', {}))
        created_sequence = check_sequence(report['created'])
        project = directory / 'fixture.fcproj'
        call('command_run', {'id': 'file.saveAs', 'params': {'path': str(project)}})
        if not project.is_file() or project.stat().st_size == 0:
            raise ValueError('Native project was not saved')
        report['project'] = {'bytes': project.stat().st_size,
                             'sha256': hashlib.sha256(project.read_bytes()).hexdigest()}
        process.close()
        process = start(project)
        report['reopened'] = document(call('doc_inspect', {}))
        reopened_sequence = check_sequence(report['reopened'])
        if reopened_sequence['video'] != created_sequence['video']:
            raise ValueError('Reopened video tracks differ from the saved sequence')
        preview = call('render_frame', {'seconds': 0, 'max_side': 64})
        images = [c for c in preview.get('content', []) if c.get('type') == 'image' and c.get('mimeType') == 'image/png']
        if len(images) != 1:
            raise ValueError('Expected one native PNG preview')
        data = base64.b64decode(images[0]['data'], validate=True)
        if len(data) < 33 or data[:8] != b'\x89PNG\r\n\x1a\n' or data[12:16] != b'IHDR':
            raise ValueError('Invalid PNG header')
        dimensions = struct.unpack('>II', data[16:24])
        if dimensions != (64, 64):
            raise ValueError('Unexpected frame dimensions: ' + str(dimensions))
        (directory / 'preview.png').write_bytes(data)
        report['preview'] = {'bytes': len(data), 'dimensions': dimensions, 'sha256': hashlib.sha256(data).hexdigest()}
        report['passed'] = True
        print('Native creation, save, fresh-process reopen and PNG header checks passed.', flush=True)
    except Exception as error:
        report['error'] = str(error)
        print('Stopped without retry:', error, flush=True)
    finally:
        if process:
            process.close()
        (directory / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print('Report:', directory / 'report.json', flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
