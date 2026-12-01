"""Offline YouTube readiness check. No account, browser, upload or publication."""
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agent-cli/src'))
from companion_cli.hub.transport import JsonRpcProcess, RemoteRpcError


def main():
    artifact = Path(tempfile.mkdtemp(prefix='youtube-local-', dir=ROOT / '.tools'))
    backend = JsonRpcProcess([str(ROOT / '.tools/cofai-rust-target/release/cofai-youtube-service.exe'), str(artifact), str(artifact / 'state')], artifact, jsonrpc=False)
    report = {'version': 1, 'verification_scope': 'Local readiness only; Google OAuth, channel access and actual video uploads are NOT verified.'}
    try:
        backend.start()
        report['doctor'] = backend.request('doctor', {})
        fixture = artifact / 'synthetic-fixture.mp4'
        fixture.write_bytes(b'COFAI non-media fixture; never sent to YouTube')
        args = {'file': str(fixture), 'title': 'Offline verification', 'description': 'No upload performed', 'category_id': '22', 'made_for_kids': False, 'contains_synthetic_media': False}
        staged = backend.request('stage', {'tool': 'prepare_upload', 'arguments': args})
        try:
            backend.request('run', {'id': staged['id']})
        except RemoteRpcError:
            report['unapproved_call_rejected'] = True
        else:
            raise AssertionError('Unapproved operation was accepted')
        backend.request('decide', {'id': staged['id'], 'allow': False})
        report['denied'] = True
        staged = backend.request('stage', {'tool': 'prepare_upload', 'arguments': args})
        backend.request('decide', {'id': staged['id'], 'allow': True})
        result = backend.request('run', {'id': staged['id']})
        assert result['network_started'] is False
        assert result['prepared']['metadata']['status']['privacyStatus'] == 'private'
        report['local_preparation'] = 'passed'
        report['ready_for_user_oauth_setup'] = report['doctor']['ready_for_oauth']
        print(json.dumps(report, indent=2))
        print('Report:', artifact / 'report.json')
        return 0 if report['ready_for_user_oauth_setup'] else 1
    finally:
        backend.close()
        (artifact / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')


if __name__ == '__main__':
    raise SystemExit(main())
