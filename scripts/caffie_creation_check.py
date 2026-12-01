"""Bounded requests and artifact checks for the human-reviewed live exercise."""
import hashlib
import json
import struct
import time


def review_action(manager, live, identifier, request, reviews, read_answer=input):
    """Record the human decision even when its original request expires."""
    review = {'request_id': identifier, 'request': request.get('params', {}),
              'status': 'waiting', 'allowed': False}
    reviews.append(review)
    started = time.monotonic()
    try:
        answer = read_answer('Type ALLOW to run once; anything else denies and stops: ').strip()
        review['allowed'] = answer == 'ALLOW'
        review['status'] = 'sending'
        manager.respond_permission(live.name, identifier,
                                   'allow' if review['allowed'] else 'deny',
                                   expected_request=request)
        review['status'] = 'delivered'
    except Exception as error:
        review.update(status='failed', error=str(error), session_status=live.status)
        raise RuntimeError('Review response failed: ' + str(error) +
                           '. The original request may have expired or the session stopped. '
                           'No replacement was approved and no retry was sent; inspect the report.') from error
    finally:
        review['wait_seconds'] = round(time.monotonic() - started, 3)
    if not review['allowed']:
        raise RuntimeError('Human denied the action. Test stopped without retry.')
    return time.monotonic() - started


def requests(directory):
    return {
        'doc_new': {'width': 64, 'height': 64, 'name': 'Cof-Ai live check', 'background': '#94e2d5', 'mode': 'rgb', 'depth': 8},
        'doc_inspect': {},
        'doc_save': {'path': str(directory / 'image.pcraft')},
        'doc_export': {'path': str(directory / 'image.png'), 'format': 'png'},
    }


def validate(text, directory):
    value = json.loads(text)
    allowed = requests(directory)
    if value == {'tool': '@list', 'arguments': {}}:
        return '@list'
    if any(value == {'tool': '@describe', 'arguments': {'name': name}} for name in allowed):
        return '@describe'
    for name, arguments in allowed.items():
        if value == {'tool': name, 'arguments': arguments}:
            return name
    raise ValueError('Only the exact reviewed 64x64 creation/inspection/save/export fixture is allowed')


def questions(directory):
    calls = [{'tool': name, 'arguments': arguments} for name, arguments in requests(directory).items()]
    return [
        'Use only the Cof-Ai PhotoCraft helper, never shell or other native provider tools. '
        'Discover @list, then @describe doc_new, doc_inspect, doc_save and doc_export. '
        'Report the schemas briefly. Do not create anything yet.',
        'Use the PhotoCraft helper to execute these exact requests in order, one at a time. '
        'Each native action waits for my explicit review in this test console. '
        'If I deny, or a call fails or times out, stop; never retry an action. '
        'Do not change parameters, overwrite other files, or use any other tools. Requests: '
        + json.dumps(calls),
        'Without further tool calls, summarize the observed creation, inspection, save and export results. '
        'Distinguish native responses from independently verified artifact contents. Keep it short.',
    ]


def verify_artifacts(directory):
    result = {}
    for name in ('image.pcraft', 'image.png'):
        path = directory / name
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 2_000_000:
            raise ValueError('Missing, linked, empty or oversized fixture artifact: ' + name)
        data = path.read_bytes()
        result[name] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        if name.endswith('.png'):
            if (len(data) < 33 or data[:8] != b'\x89PNG\r\n\x1a\n'
                    or data[12:16] != b'IHDR' or struct.unpack('>II', data[16:24]) != (64, 64)):
                raise ValueError('Export does not have the expected 64x64 PNG header')
            result[name]['dimensions'] = [64, 64]
    return result
