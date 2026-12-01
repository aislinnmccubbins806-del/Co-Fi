"""Opt-in local ArtCraft creation fixtures. No AI account; retains bounded evidence."""
import argparse
import json
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agent-cli/src'))
from companion_cli.hub.craft_session import CraftSession
from companion_cli.hub.creative_apps import detect_apps
from companion_cli.hub.transport import RemoteRpcError


def decoded(result):
    if 'structuredContent' in result:
        return result['structuredContent']
    parts = [c['text'] for c in result.get('content', []) if c.get('type') == 'text']
    return json.loads('\n'.join(parts))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='Authorize the bundled disposable creation fixtures only')
    parser.add_argument('--app', choices=['all', 'designcraft', 'photocraft', 'solidcraft', 'vectorcraft'], default='all')
    args = parser.parse_args()
    if not args.run:
        parser.error('--run is required to authorize fixture creation')
    base = Path(tempfile.mkdtemp(prefix='craft-native-', dir=ROOT / '.tools'))
    apps = detect_apps()
    evidence = {'version': 1, 'scope': 'Installed native apps, Rust approval and workspace fixtures; no model access or visual review.', 'apps': {}}
    print('Artifacts:', base, flush=True)
    for app in (['designcraft', 'photocraft', 'solidcraft', 'vectorcraft'] if args.app == 'all' else [args.app]):
        workspace = base / app
        workspace.mkdir()
        record = evidence['apps'][app] = {'status': 'running', 'calls': []}
        session = CraftSession(ROOT / '.tools/cofai-rust-target/release/cofai-command-core.exe', workspace, apps[app], app)
        def request(method, params):
            return session.backend.request(method, params, timeout=310)
        def rejected(method, params):
            try:
                request(method, params)
            except RemoteRpcError:
                return
            raise AssertionError('Expected rejection: ' + method)
        def call(tool, arguments):
            staged = request('stage', {'tool': tool, 'arguments': arguments})
            request('decide', {'id': staged['id'], 'allow': True})
            result = request('run', {'id': staged['id']})
            record['calls'].append({'tool': tool, 'arguments': arguments, 'result': result})
            (base / 'report.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
            if result.get('isError'):
                raise AssertionError('Native tool failed: ' + json.dumps(result)[:1500])
            rejected('run', {'id': staged['id']})
            return decoded(result)
        try:
            session.start()
            record['catalogue'] = session.catalogue()
            save = {'designcraft': 'save_document', 'photocraft': 'doc_save', 'solidcraft': 'save', 'vectorcraft': 'save_file'}[app]
            denied = workspace / 'must-not-exist.json'
            staged = request('stage', {'tool': save, 'arguments': {'path': str(denied)}})
            rejected('run', {'id': staged['id']})
            request('decide', {'id': staged['id'], 'allow': False})
            rejected('run', {'id': staged['id']})
            assert not denied.exists()
            rejected('stage', {'tool': save, 'arguments': {'path': str(base / 'outside.json')}})
            rejected('stage', {'tool': 'unknown_tool', 'arguments': {}})
            record['denial_no_output'] = True
            record['outside_scope_rejected'] = True
            if app == 'designcraft':
                native, export = workspace / 'page.designcraft', workspace / 'page.png'
                call('new_document', {'width': 256, 'height': 256, 'pages': 1, 'title': 'Cof-Ai verification'})
                call('execute', {'command': 'frame.create', 'params': {'rect': [20, 20, 220, 150], 'content': 'text', 'text': 'COFAI-CRAFT-CHECK'}})
                call(save, {'path': str(native)})
                call('export_png', {'path': str(export), 'page': 0, 'scale': 1})
            elif app == 'photocraft':
                native, export = workspace / 'image.pcraft', workspace / 'image.png'
                call('doc_new', {'width': 128, 'height': 96, 'name': 'Cof-Ai verification', 'background': '#94e2d5'})
                call(save, {'path': str(native)})
                call('doc_export', {'path': str(export), 'format': 'png'})
            elif app == 'vectorcraft':
                native, export = workspace / 'drawing.vectorcraft', workspace / 'drawing.png'
                call('draw_shape', {'shape': 'rectangle', 'x': 20, 'y': 20, 'width': 100, 'height': 80, 'fill': '#94e2d5', 'stroke': 'none', 'name': 'COFAI-VECTOR-CHECK'})
                call(save, {'path': str(native)})
                call('export', {'path': str(export), 'format': 'png', 'scale': 1})
            else:
                native, export = workspace / 'part.sc', workspace / 'part.step'
                call('new_design', {'name': 'Cof-Ai verification'})
                call('execute', {'command': 'solid.box', 'params': {'length': 20, 'width': 10, 'height': 5},
                                 'expect': {'volume_mm3': 1000, 'bodies': 1}})
                call(save, {'path': str(native)})
                call('export', {'path': str(export)})
            assert native.is_file() and native.stat().st_size > 0
            assert export.is_file() and export.stat().st_size > 0
            if export.suffix == '.png':
                header = export.read_bytes()[:24]
                assert header[:8] == b'\x89PNG\r\n\x1a\n'
                record['png_dimensions'] = struct.unpack('>II', header[16:24])
                assert record['png_dimensions'] == ({'designcraft': (256, 256), 'photocraft': (128, 96), 'vectorcraft': (612, 792)}[app])
            else:
                assert 'ISO-10303-21' in export.read_text()[:100]
            record['audit_before_restart'] = request('audit', {})
            session.close()
            session = CraftSession(ROOT / '.tools/cofai-rust-target/release/cofai-command-core.exe', workspace, apps[app], app)
            session.start()
            opened = call({'designcraft': 'open_document', 'photocraft': 'doc_open', 'solidcraft': 'open', 'vectorcraft': 'open_file'}[app], {'path': str(native)})
            inspection = call({'designcraft': 'inspect_document', 'photocraft': 'doc_inspect', 'solidcraft': 'measure', 'vectorcraft': 'doc_inspect'}[app], {})
            record['reopened_inspection'] = inspection
            if app == 'designcraft':
                assert 'COFAI-CRAFT-CHECK' in json.dumps(inspection)
            elif app == 'photocraft':
                assert inspection.get('width') == 128 and inspection.get('height') == 96, str(inspection)[:1000]
            elif app == 'vectorcraft':
                assert 'COFAI-VECTOR-CHECK' in json.dumps(inspection)
            else:
                assert abs(inspection['total']['volume_mm3'] - 1000) < .01
            record['status'] = 'passed'
            print(app + ': creation, export, fresh-session reopen, denial and scope checks passed.', flush=True)
        except BaseException as error:
            record['status'] = 'failed'
            record['error'] = str(error)
            raise
        finally:
            session.close()
            (base / 'report.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    print('Report:', base / 'report.json', flush=True)


if __name__ == '__main__':
    main()
