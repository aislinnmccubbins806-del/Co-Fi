"""Opt-in Windows tmux startup and guided setup check using a local ACP fixture."""
import json
import csv
import base64
import argparse
import os
import shutil
import subprocess
import tempfile
import time
import sys
import struct
import zlib
import wave
import math
import shlex
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--api', action='store_true', help='Also check API setup with local Rust validation; no external API requests')
parser.add_argument('--input-burst', action='store_true', help='Verify a long rapidly entered prompt arrives exactly once and intact at the local fixture')
parser.add_argument('--verification-handoff', action='store_true', help='Test Rust handoff review in a second real terminal with a fake startup probe; no provider or account')
parser.add_argument('--images', action='store_true', help='Check actual PNG submission through tmux to a local ACP fixture; no model calls')
parser.add_argument('--codex-images', action='store_true', help='Check image submission to a local Codex protocol fixture; no model calls')
parser.add_argument('--filmcraft', action='store_true', help='Open the real FilmCraft helper and inspect its catalogue; no native edits')
parser.add_argument('--pdfcraft', action='store_true', help='Authorize a disposable PDF create/save/export test through terminal review; no models')
parser.add_argument('--vectorcraft', action='store_true', help='Authorize a disposable VectorCraft drawing/save test through terminal review; no models')
parser.add_argument('--soundcraft', action='store_true', help='Authorize disposable SoundCraft audio import/save/export through terminal review; no models or playback')
parser.add_argument('--wordcraft', action='store_true', help='Authorize disposable WordCraft editing/save/export through terminal review; no models')
parser.add_argument('--gridcraft', action='store_true', help='Authorize disposable GridCraft data/formula/save/export through terminal review; no models')
parser.add_argument('--deckcraft', action='store_true', help='Authorize disposable DeckCraft slides/image/save/export through terminal review; no models')
parser.add_argument('--figcraft', action='store_true', help='Authorize disposable FigCraft vector/text/save/export through terminal review; no models')
parser.add_argument('--lightcraft', action='store_true', help='Authorize disposable LightCraft exposure editing/export through terminal review; requires Pillow, no models')
parser.add_argument('--cadcraft', action='store_true', help='Authorize disposable CADCraft geometry/save/export through terminal review; no models')
parser.add_argument('--effectcraft', action='store_true', help='Authorize disposable EffectCraft animation/save/frame rendering through terminal review; requires Pillow, no models')
parser.add_argument('--materialcraft', action='store_true', help='Authorize disposable MaterialCraft template/save/map export through terminal review; requires Pillow, no models')
parser.add_argument('--texturecraft', action='store_true', help='Authorize disposable TextureCraft painting/maps/project/GLB export through terminal review; requires Pillow, no models')
parser.add_argument('--craft-anything', action='store_true', help='Test local PNG comparison and reviewed investigation report; requires Pillow, no models')
parser.add_argument('--layout', action='store_true', help='Exercise normal, narrow and short real terminal dimensions')
parser.add_argument('--plain', action='store_true', help='Verify with COFAI_PLAIN and NO_COLOR enabled')
parser.add_argument('--rust-provider', action='store_true', help='Run fixture provider sessions through the Rust service')
parser.add_argument('--installed-python', type=Path, help='Test an existing wheel installation instead of copying CLI source')
options = parser.parse_args()
if options.installed_python:
    options.installed_python = options.installed_python.resolve(strict=True)
bash = str(Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Git/bin/bash.exe')
if os.name != 'nt' or not Path(bash).is_file():
    raise SystemExit('This check requires Windows and Git Bash.')
if not (root / '.tools/cofai-tmux/usr/bin/tmux.exe').is_file():
    raise SystemExit('Install the project-local tmux runtime first: scripts/install-tmux-local.ps1')

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def comparison_png():
    """Distinct valid two-pixel RGB image for attachment-order checks."""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 2, 1, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b'\x00\x94\xe2\xd5\xff\xc4\x5d')) + chunk(b'IEND', b''))

with tempfile.TemporaryDirectory(prefix='cofai fresh tmux ', dir=root / '.tools') as directory:
    fresh = Path(directory)
    (fresh / 'scripts').mkdir()
    shutil.copy2(root / 'scripts/cof-ai-tmux.sh', fresh / 'scripts/cof-ai-tmux.sh')
    if not options.installed_python:
        shutil.copytree(root / 'agent-cli/src', fresh / 'agent-cli/src', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(root / 'shared', fresh / 'shared')
        shutil.copytree(root / 'docs/manual', fresh / 'docs/manual')
    if options.api and not options.installed_python:
        backend = fresh / '.tools/cofai-rust-target/release/cofai-command-core.exe'
        backend.parent.mkdir(parents=True)
        shutil.copy2(root / '.tools/cofai-rust-target/release/cofai-command-core.exe', backend)
    if options.verification_handoff:
        if options.installed_python:
            found = subprocess.run([str(options.installed_python), '-I', '-c',
                'from companion_cli.runtime_paths import native_binary; print(native_binary("cofai-verification-host"))'],
                capture_output=True, text=True, check=True, timeout=10)
            verification_host = Path(found.stdout.strip())
        else:
            verification_host = fresh / '.tools/cofai-rust-target/release/cofai-verification-host.exe'
            verification_host.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / '.tools/cofai-rust-target/release/cofai-verification-host.exe', verification_host)
        fixture_probe_root = fresh / 'verification-probe-fixtures'
        (fixture_probe_root / 'scripts').mkdir(parents=True)
        probe = '''import json,sys
from pathlib import Path
report = Path(sys.argv[sys.argv.index('--report')+1])
report.write_text(json.dumps({'version':1,'check':'acp_startup','provider':'kiro','scope':'local_process','profile_lookup':'available','model_prompt_sent':False,'steps':[{'name':name,'status':'passed'} for name in ('process_start','initialize','session_new','cleanup')]}))
Path('fixture-probe-executed').write_text('local fixture only')
'''
        for provider in ('kiro', 'codex'):
            (fixture_probe_root / f'scripts/probe-{provider}-startup.py').write_text(probe, encoding='utf-8')
    if (options.images or options.codex_images or options.deckcraft or options.figcraft or options.lightcraft or options.cadcraft or options.effectcraft or options.materialcraft or options.texturecraft) and not options.installed_python:
        image_backend = fresh / '.tools/cofai-rust-target/release/cofai-image.exe'
        image_backend.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / '.tools/cofai-rust-target/release/cofai-image.exe', image_backend)
    if options.rust_provider and not options.installed_python:
        provider_service = fresh / '.tools/cofai-rust-target/release/cofai-provider-service.exe'
        provider_service.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / '.tools/cofai-rust-target/release/cofai-provider-service.exe', provider_service)
    if (options.filmcraft or options.vectorcraft or options.pdfcraft or options.soundcraft or options.wordcraft or options.gridcraft or options.deckcraft or options.figcraft or options.lightcraft or options.cadcraft or options.effectcraft or options.materialcraft or options.texturecraft or options.craft_anything) and not options.installed_python:
        craft_backend = fresh / '.tools/cofai-rust-target/release/cofai-craft-service.exe'
        craft_backend.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / '.tools/cofai-rust-target/release/cofai-craft-service.exe', craft_backend)
    fixture = fresh / 'fixture.py'
    shutil.copy2(root / 'scripts/fixtures/acp_setup_preview.py', fixture)
    protocol_log = fresh / 'protocol.jsonl'
    environment = dict(os.environ, LOCALAPPDATA=str(fresh / 'appdata'))
    environment.pop('COFAI_TMUX_INSTALLED_PYTHON', None)
    environment.pop('COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE', None)
    if options.installed_python:
        environment['COFAI_TMUX_INSTALLED_PYTHON'] = str(options.installed_python)
        preflight = subprocess.run([str(options.installed_python), '-I', '-c',
            'import sys; from pathlib import Path; import companion_cli; '
            'from companion_cli.runtime_paths import checkout_root, native_binary; '
            'assert checkout_root() is None; '
            'assert Path(companion_cli.__file__).is_relative_to(Path(sys.prefix)); '
            'assert native_binary("cofai-provider-service").is_file(); '
            'assert native_binary("cofai-provider-service").is_relative_to(Path(sys.prefix))'],
            cwd=fresh, env=environment, capture_output=True, text=True, timeout=15)
        require(preflight.returncode == 0, 'Installed package preflight failed: ' + preflight.stderr)
        print('Installed wheel preflight passed; no source or native binaries copied into tmux workspace.', flush=True)
    elif options.rust_provider:
        environment['COFAI_EXPERIMENTAL_RUST_PROVIDER_SERVICE'] = str(provider_service)
    if options.plain:
        environment.update(COFAI_PLAIN='1', NO_COLOR='1')
    registry = fresh / 'appdata/CofAi/hub/providers.json'
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({'version': 1, 'providers': [{
        'name': 'setup-fixture', 'executable': sys.executable, 'protocol': 'acp',
        'args': ['-u', str(fixture), str(protocol_log)] + (['--images'] if options.images else [])}]}), encoding='utf-8')
    if options.codex_images:
        # CodexSession invokes EXECUTABLE app-server --listen stdio://. Python
        # executes this workspace-local file as the isolated protocol fixture.
        shutil.copy2(root / 'scripts/fixtures/codex_image_preview.py', fresh / 'app-server')
        config = json.loads(registry.read_text(encoding='utf-8'))
        config['providers'].append({'name': 'codex-fixture', 'executable': sys.executable,
                                    'protocol': 'codex', 'args': []})
        registry.write_text(json.dumps(config), encoding='utf-8')
    shutil.copytree(root / '.tools/cofai-tmux/usr/bin', fresh / '.tools/cofai-tmux/usr/bin')
    control = fresh / 'control.sh'
    control.write_text('export PATH="$PWD/.tools/cofai-tmux/usr/bin:$PATH"\n'
                       'cd "$PWD/.tools/cofai-tmux/sockets" || exit 1\n'
                       'exec tmux -S ./cofai.sock "$@"\n', encoding='utf-8')
    def tmux(*args):
        return subprocess.run([bash, 'control.sh', *args], cwd=fresh, capture_output=True,
                              text=True, timeout=10)
    def enter(text):
        require(tmux('send-keys', '-t', 'fresh', 'C-u').returncode == 0, 'Could not clear retained input')
        require(tmux('send-keys', '-t', 'fresh', '-l', text).returncode == 0, 'Could not type command')
        require(tmux('send-keys', '-t', 'fresh', 'Enter').returncode == 0, 'Could not submit command')
    def wait_for(text, *alternatives):
        deadline = time.monotonic() + 15
        screen = ''
        while time.monotonic() < deadline:
            screen = tmux('capture-pane', '-p', '-t', 'fresh').stdout
            if any(candidate in screen for candidate in (text, *alternatives)):
                return screen
            time.sleep(.1)
        raise RuntimeError('Missing terminal text: ' + text + '\n' + screen)
    def requests():
        return [json.loads(line) for line in protocol_log.read_text(encoding='utf-8').splitlines()] if protocol_log.exists() else []
    try:
        require(not (fresh / '.tools/cofai-tmux/sockets').exists(), 'Socket directory already exists')
        with (fresh / 'launch.log').open('w') as log:
            result = subprocess.run([bash, 'scripts/cof-ai-tmux.sh', 'fresh'], cwd=fresh,
                                    stdout=log, stderr=log, timeout=15, env=environment)
        require(result.returncode == 0, (fresh / 'launch.log').read_text())
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            screen = tmux('capture-pane', '-p', '-t', 'fresh').stdout
            if 'No sessions' in screen:
                break
            time.sleep(.1)
        require('No sessions' in screen, 'Hub did not become ready: ' + screen)
        require((fresh / '.tools/cofai-tmux/sockets').is_dir(), 'Socket directory was not created')
        print('Fresh socket creation and real hub startup passed.', flush=True)
        if options.verification_handoff:
            enter('/verify host')
            wait_for('Start reviewed verification host')
            require(not (fresh / 'fixture-probe-executed').exists(), 'Displaying host instructions executed a probe')
            host_script = fresh / 'verification-host-test.sh'
            host_script.write_text('exec winpty ' + ' '.join(shlex.quote(str(part)) for part in
                (verification_host, 'host', fresh, options.installed_python or sys.executable,
                 '--probes', fixture_probe_root, '--once')) + '\n', encoding='utf-8')
            for allow in (False, True):
                existing = set((fresh / '.tools/verification-handoff').glob('*'))
                enter('/verify request kiro-startup')
                wait_for('Verification request:')
                created = set((fresh / '.tools/verification-handoff').glob('*')) - existing
                require(len(created) == 1, 'Expected one queued request')
                request_id = created.pop().name
                enter('/verify list')
                wait_for(request_id + ' | kiro-startup | pending')
                require(not (fresh / 'fixture-probe-executed').exists(), 'Queueing a request executed a probe')
                require(tmux('new-window', '-d', '-t', 'fresh', '-n', 'verifyhost',
                             'bash ' + shlex.quote(str(host_script))).returncode == 0, 'Could not launch reviewed fixture host')
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    panel = tmux('capture-pane', '-p', '-t', 'fresh:verifyhost').stdout
                    if 'RUN ' + request_id in panel:
                        break
                    time.sleep(.1)
                require('RUN ' + request_id in panel, 'Host did not display request-specific review: ' + panel)
                require(not (fresh / 'fixture-probe-executed').exists(), 'Probe ran before approval')
                tmux('send-keys', '-t', 'fresh:verifyhost', '-l', ('RUN ' if allow else 'DENY ') + request_id)
                tmux('send-keys', '-t', 'fresh:verifyhost', 'Enter')
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    result = subprocess.run([str(verification_host), 'status', str(fresh), request_id],
                                            capture_output=True, text=True, timeout=5)
                    status = json.loads(result.stdout)
                    if status['state'] in ('denied', 'completed', 'failed', 'unknown'):
                        break
                    time.sleep(.1)
                require(status['state'] == ('completed' if allow else 'denied'), 'Unexpected handoff result: ' + repr(status))
                require((fresh / 'fixture-probe-executed').exists() == allow, 'Probe execution did not match reviewed decision')
                enter('/verify status ' + request_id)
                wait_for('Verification status')
                tmux('kill-window', '-t', 'fresh:verifyhost')
            enter('/verify list')
            inventory = wait_for('Verification requests:')
            require('kiro-startup | denied' in inventory and 'kiro-startup | completed' in inventory,
                    'Request inventory lost reviewed states')
            print('Real tmux verification handoff queued without execution, denied once, then approved a local fake probe and collected its report.', flush=True)
        enter('/manual getting-started')
        wait_for('Manual: getting-started')
        require(not requests(), 'Reading the installed manual started a provider')
        enter('/caffie setup-fixture')
        wait_for('Caffie / review')
        require(not requests(), 'Provider started before context review')
        enter('/setup create')
        wait_for('fixture-two')
        require(not any(item.get('method') == 'session/prompt' for item in requests()), 'Prompt sent before model selection')
        if options.images:
            enter('/image "not-yet-created.png" Premature image task')
            wait_for('Finish guided setup')
            require(not any(item.get('method') == 'session/prompt' for item in requests()),
                    'Image command bypassed guided model/context ordering')
        enter('/setup model fixture-two')
        wait_for('first task')
        enter('Teach me the CLI.')
        wait_for('SETUP-FIXTURE-OK')
        recorded = requests()
        prompts = [item for item in recorded if item.get('method') == 'session/prompt']
        require(len(prompts) == 1, 'Expected exactly one initial prompt')
        payload = json.dumps(prompts[0]['params'])
        require('Caffie' in payload and 'Teach me the CLI.' in payload, 'Missing template or first task')
        methods = [item.get('method') for item in recorded]
        require(methods.index('session/set_config_option') < methods.index('session/prompt'), 'Prompt preceded model selection')
        print('Real tmux Caffie review, model selection and first-task delivery passed (local fixture only).', flush=True)
        def native_call(recipient, tool, arguments, allow):
            (fresh / 'native-task.json').write_text(json.dumps({'tool': tool, 'arguments': arguments}), encoding='utf-8')
            enter('/app task native-task.json')
            wait_for('NEEDS REVIEW')
            require(tmux('send-keys', '-t', 'fresh', 'Tab').returncode == 0, 'Could not open native review')
            wait_for('REVIEW @')
            keys = ('Down', 'Enter') if allow else ('Down', 'Down', 'Enter')
            require(tmux('send-keys', '-t', 'fresh', *keys).returncode == 0, 'Could not select native decision')
            wait_for('>' + recipient + ' [ready]')
        if options.vectorcraft:
            enter('/app new vectorcraft illustrator')
            wait_for('>illustrator [ready]')
            drawing = fresh / 'tmux-drawing.vectorcraft'
            native_call('illustrator', 'save_file', {'path': str(drawing)}, False)
            require(not drawing.exists(), 'Denied native save wrote output')
            native_call('illustrator', 'draw_shape', {'shape': 'rectangle', 'x': 20, 'y': 20, 'width': 100, 'height': 80,
                                      'fill': '#94e2d5', 'stroke': 'none', 'name': 'Tmux illustration'}, True)
            native_call('illustrator', 'save_file', {'path': str(drawing)}, True)
            require(drawing.is_file() and drawing.stat().st_size > 0, 'Approved native save produced no document')
            enter('/agent close illustrator')
            wait_for('Closed illustrator')
            enter('/agent select Caffie')
            print('Real tmux VectorCraft denial, reviewed drawing/save and close passed (native app, no model).', flush=True)
        if options.pdfcraft:
            enter('/app new pdfcraft publisher')
            wait_for('>publisher [ready]')
            native_call('publisher', 'doc_create', {'from': 'text', 'text': 'TMUX-PDF-CHECK', 'name': 'Terminal PDF'}, True)
            import re
            screen = tmux('capture-pane', '-p', '-t', 'fresh').stdout
            match = re.search(r'"doc":\s*(\d+)', screen)
            require(match is not None, 'Created PDF document ID was not visible')
            document_id = int(match.group(1))
            document = fresh / 'tmux-document.pdf'
            native_call('publisher', 'doc_save', {'doc': document_id, 'path': str(document)}, False)
            require(not document.exists(), 'Denied PDF save wrote output')
            native_call('publisher', 'doc_save', {'doc': document_id, 'path': str(document)}, True)
            require(document.read_bytes()[:5] == b'%PDF-', 'Native PDF save header mismatch')
            exported = fresh / 'tmux-document.txt'
            native_call('publisher', 'doc_export_text', {'doc': document_id, 'path': str(exported)}, True)
            require('TMUX-PDF-CHECK' in exported.read_text(encoding='utf-8'), 'PDF text export lost content')
            enter('/agent close publisher')
            wait_for('Closed publisher')
            enter('/agent select Caffie')
            print('Real tmux PdfCraft creation, denied/approved save and text export passed (native app, no model).', flush=True)
        if options.craft_anything:
            from PIL import Image
            before, after = fresh / 'before.png', fresh / 'after.png'
            with Image.new('RGB', (2, 1), '#94e2d5') as picture:
                picture.save(before)
                picture.putpixel((1, 0), (255, 196, 93))
                picture.save(after)
            enter('/app new craft-anything investigator')
            wait_for('>investigator [ready]')
            native_call('investigator', 'core_brief_write', {'question': 'TMUX-PIXEL-CHECK'}, True)
            native_call('investigator', 'web_pixels_compare', {'before': {'path': str(before)}, 'after': {'path': str(after)}, 'tolerance': 0}, True)
            report = fresh / 'comparison.md'
            arguments = {'path': str(report), 'format': 'markdown', 'include_evidence': True}
            native_call('investigator', 'core_report_write', arguments, False)
            require(not report.exists(), 'Denied investigation report wrote output')
            native_call('investigator', 'core_report_write', arguments, True)
            content = report.read_text(encoding='utf-8')
            require('TMUX-PIXEL-CHECK' in content and 'web_pixels_compare' in content, 'Report lost brief or comparison evidence')
            require('1 of 2 pixel(s) differ' in content, 'Report pixel measurements mismatch')
            enter('/agent close investigator')
            wait_for('Closed investigator')
            enter('/agent select Caffie')
            print('Real tmux local PNG comparison, report denial/approval and evidence checks passed (no model).', flush=True)
        if options.texturecraft:
            from PIL import Image
            enter('/app new texturecraft painter')
            wait_for('>painter [ready]')
            native_call('painter', 'project_new', {'name': 'PaintCheck', 'mesh': 'cube', 'resolution': 128}, True)
            export = {'dir': 'unpainted', 'format': 'png', 'size': 128, 'padding': 'none'}
            native_call('painter', 'textures_export', export, False)
            require(not (fresh / 'unpainted').exists(), 'Denied texture export created a directory')
            native_call('painter', 'textures_export', export, True)
            native_call('painter', 'paint_stroke', {'points': [[600, 400], [640, 400], [680, 400]], 'viewport': [1280, 800], 'color': '#ffc45d', 'size': 20, 'hardness': 100}, True)
            native_call('painter', 'textures_export', dict(export, dir='painted'), True)
            maps = list((fresh / 'unpainted').glob('*.png'))
            require(bool(maps), 'Texture export produced no maps')
            changed = False
            for path in maps:
                with Image.open(path) as first, Image.open(fresh / 'painted' / path.name) as last:
                    require(first.size == last.size == (128, 128), 'Texture dimensions changed')
                    changed = changed or first.convert('RGBA').tobytes() != last.convert('RGBA').tobytes()
            require(changed, 'Paint stamps did not change decoded texture pixels')
            native_call('painter', 'project_save', {'path': 'painted.tcraft'}, True)
            require((fresh / 'painted.tcraft').stat().st_size > 0, 'Texture project was not saved')
            native_call('painter', 'mesh_export', {'path': 'painted.glb', 'format': 'glb'}, True)
            mesh = (fresh / 'painted.glb').read_bytes()
            require(struct.unpack_from('<4sII', mesh) == (b'glTF', 2, len(mesh)), 'GLB header mismatch')
            chunk_length, chunk_type = struct.unpack_from('<II', mesh, 12)
            require(chunk_type == 0x4E4F534A, 'GLB JSON chunk missing')
            model = json.loads(mesh[20:20 + chunk_length])
            require(bool(model['images']) and all('bufferView' in item and 'uri' not in item for item in model['images']), 'GLB images are not embedded')
            enter('/image --list painted')
            wait_for('No images sent.')
            enter('/agent close painter')
            wait_for('Closed painter')
            enter('/agent select Caffie')
            print('Real tmux TextureCraft review/denial, decoded paint changes, project and embedded GLB export passed (no model).', flush=True)
        if options.materialcraft:
            from PIL import Image
            enter('/app new materialcraft material')
            wait_for('>material [ready]')
            native_call('material', 'graph_new', {'name': 'Wood', 'template': 'wood', 'size': 64}, True)
            export = {'dir': 'material-maps', 'format': 'png', 'depth': 8, 'pattern': '$(identifier)'}
            native_call('material', 'outputs_export', export, False)
            require(not (fresh / 'material-maps').exists(), 'Denied material export created a directory')
            native_call('material', 'outputs_export', export, True)
            maps = list((fresh / 'material-maps').glob('*.png'))
            require(len(maps) >= 3, 'Material template did not export its maps')
            varied = False
            for path in maps:
                with Image.open(path) as material_map:
                    require(material_map.size == (64, 64), 'Material map dimensions changed')
                    varied = varied or len(set(material_map.convert('RGB').getdata())) > 1
            require(varied, 'Material template exported only flat maps')
            native_call('material', 'package_save', {'path': 'material.mcraft'}, True)
            require((fresh / 'material.mcraft').stat().st_size > 0, 'Material package was not saved')
            enter('/image --list material-maps')
            wait_for('No images sent.')
            enter('/agent close material')
            wait_for('Closed material')
            enter('/agent select Caffie')
            print('Real tmux MaterialCraft template, denied/approved PNG maps, decoded texture variation and save passed (no model).', flush=True)
        if options.effectcraft:
            from PIL import Image
            enter('/app new effectcraft animator')
            wait_for('>animator [ready]')
            native_call('animator', 'execute_command', {'command': 'comp.new', 'params': {'name': 'Terminal motion', 'width': 64, 'height': 64, 'duration': 2}}, True)
            native_call('animator', 'execute_command', {'command': 'layer.newSolid', 'params': {'name': 'Cyan', 'color': '#94e2d5'}}, True)
            native_call('animator', 'set_property', {'layer': 'Cyan', 'path': 'transform/opacity', 'value': 100, 'time': 0}, True)
            native_call('animator', 'set_property', {'layer': 'Cyan', 'path': 'transform/opacity', 'value': 0, 'time': 1}, True)
            saved = fresh / 'motion.ecproj'
            native_call('animator', 'save_project', {'path': str(saved)}, False)
            require(not saved.exists(), 'Denied EffectCraft save wrote output')
            native_call('animator', 'save_project', {'path': str(saved)}, True)
            require(saved.is_file() and saved.stat().st_size > 0, 'EffectCraft project save produced no file')
            frames = [fresh / 'motion-start.png', fresh / 'motion-end.png']
            for moment, path in enumerate(frames):
                native_call('animator', 'render_frame', {'path': str(path), 'time': moment, 'max_side': 64, 'inline': False}, True)
            with Image.open(frames[0]) as first, Image.open(frames[1]) as last:
                require(first.size == last.size == (64, 64), 'EffectCraft frame dimensions changed')
                require(first.convert('RGB').tobytes() != last.convert('RGB').tobytes(), 'EffectCraft animation frames did not change')
            enter('/image --inspect motion-start.png')
            wait_for('No image sent. image/png')
            enter('/agent close animator')
            wait_for('Closed animator')
            enter('/agent select Caffie')
            print('Real tmux EffectCraft animation, denied/approved save and decoded frame changes passed (no model).', flush=True)
        if options.cadcraft:
            enter('/app new cadcraft engineer')
            wait_for('>engineer [ready]')
            native_call('engineer', 'new_drawing', {'metric': True}, True)
            native_call('engineer', 'execute', {'command': 'rectang', 'params': {'p1': [0, 0], 'p2': [100, 60]}}, True)
            native_call('engineer', 'execute', {'command': 'circle', 'params': {'center': [50, 30], 'radius': 12}}, True)
            native_call('engineer', 'execute', {'command': 'text', 'params': {'at': [5, 70], 'text': 'TMUX-CAD-CHECK', 'height': 5}}, True)
            saved = fresh / 'tmux-drawing.dxf'
            native_call('engineer', 'save', {'path': str(saved)}, False)
            require(not saved.exists(), 'Denied CADCraft save wrote output')
            native_call('engineer', 'save', {'path': str(saved)}, True)
            require(b'TMUX-CAD-CHECK' in saved.read_bytes(), 'CADCraft DXF lost its label')
            svg, preview = fresh / 'cad-preview.svg', fresh / 'cad-preview.png'
            native_call('engineer', 'save', {'path': str(svg)}, True)
            require(ET.parse(svg).getroot().tag.endswith('svg'), 'CADCraft SVG export was invalid')
            native_call('engineer', 'save', {'path': str(preview)}, True)
            require(preview.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n', 'CADCraft PNG export was invalid')
            enter('/image --inspect cad-preview.png')
            wait_for('No image sent. image/png')
            enter('/agent close engineer')
            wait_for('Closed engineer')
            enter('/agent select Caffie')
            print('Real tmux CADCraft geometry/text, denied/approved DXF save, SVG/PNG export and inspection passed (no model).', flush=True)
        if options.lightcraft:
            from PIL import Image
            source = fresh / 'light-source.png'
            original = comparison_png()
            source.write_bytes(original)
            enter('/app new lightcraft photo')
            wait_for('>photo [ready]')
            native_call('photo', 'import', {'paths': [str(source)], 'mode': 'add'}, True)
            before, after = fresh / 'light-before.png', fresh / 'light-after.png'
            native_call('photo', 'export', {'path': str(before), 'format': 'png', 'longEdge': 64}, False)
            require(not before.exists(), 'Denied LightCraft export wrote output')
            native_call('photo', 'export', {'path': str(before), 'format': 'png', 'longEdge': 64}, True)
            native_call('photo', 'set_develop', {'values': {'light.exposure': 1}}, True)
            native_call('photo', 'export', {'path': str(after), 'format': 'png', 'longEdge': 64}, True)
            with Image.open(before) as a, Image.open(after) as b:
                require(a.size == b.size == (2, 1), 'LightCraft changed fixture dimensions')
                require(sum(b.convert('RGB').getpixel((0, 0))) > sum(a.convert('RGB').getpixel((0, 0))),
                        'LightCraft exposure did not increase decoded pixel brightness')
            require(source.read_bytes() == original, 'LightCraft changed the source image')
            enter('/image --inspect light-after.png')
            wait_for('No image sent. image/png')
            enter('/agent close photo')
            wait_for('Closed photo')
            enter('/agent select Caffie')
            print('Real tmux LightCraft import, denied/approved export, decoded exposure change and local inspection passed (no model).', flush=True)
        if options.figcraft:
            enter('/app new figcraft designer')
            wait_for('>designer [ready]')
            native_call('designer', 'create_node', {'type': 'vector', 'name': 'TMUX-VECTOR',
                        'path': 'M0 0 L100 0 L50 80 Z', 'props': {'fill': '#94e2d5'}}, True)
            native_call('designer', 'create_node', {'type': 'text', 'name': 'TMUX-TEXT', 'x': 0, 'y': 100,
                        'text': 'Reviewed design', 'props': {'fontSize': 18}}, True)
            saved = fresh / 'tmux-design.figcraft'
            native_call('designer', 'save_file', {'path': str(saved)}, False)
            require(not saved.exists(), 'Denied FigCraft save wrote output')
            native_call('designer', 'save_file', {'path': str(saved)}, True)
            require(saved.is_file() and saved.stat().st_size > 0, 'FigCraft save produced no file')
            preview = fresh / 'fig-preview.png'
            native_call('designer', 'export', {'path': str(preview), 'format': 'png', 'scale': 1}, True)
            require(preview.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n', 'FigCraft export did not produce a PNG')
            enter('/image --inspect fig-preview.png')
            wait_for('No image sent. image/png')
            enter('/agent close designer')
            wait_for('Closed designer')
            enter('/agent select Caffie')
            print('Real tmux FigCraft SVG/text creation, denied/approved save, PNG export and local inspection passed (no model).', flush=True)
        if options.deckcraft:
            enter('/app new deckcraft presenter')
            wait_for('>presenter [ready]')
            native_call('presenter', 'new_presentation', {'blank': True, 'theme': 'Meadow'}, True)
            native_call('presenter', 'add_slide', {'layout': 'titleAndContent', 'title': 'TMUX-DECK-CHECK', 'body': 'Reviewed slide creation'}, True)
            source = fresh / 'source picture.png'
            picture = comparison_png()
            source.write_bytes(picture)
            native_call('presenter', 'insert_picture', {'path': str(source), 'x': 40, 'y': 400, 'w': 80, 'h': 40}, True)
            saved = fresh / 'tmux-presentation.pptx'
            native_call('presenter', 'save_presentation', {'path': str(saved)}, False)
            require(not saved.exists(), 'Denied DeckCraft save wrote output')
            native_call('presenter', 'save_presentation', {'path': str(saved)}, True)
            with zipfile.ZipFile(saved) as archive:
                require('TMUX-DECK-CHECK' in archive.read('ppt/slides/slide1.xml').decode(), 'Saved slide lost its title')
                require(any(n.startswith('ppt/media/') for n in archive.namelist()), 'Saved slide lost its picture')
            preview = fresh / 'deck-preview.png'
            native_call('presenter', 'export', {'path': str(preview), 'format': 'png', 'slide': 0, 'scale': 0.5}, True)
            require(preview.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n', 'DeckCraft export did not produce a PNG')
            require(source.read_bytes() == picture, 'DeckCraft changed the source picture')
            enter('/image --inspect deck-preview.png')
            wait_for('No image sent. image/png')
            enter('/agent close presenter')
            wait_for('Closed presenter')
            enter('/agent select Caffie')
            print('Real tmux DeckCraft slide/image, denied/approved PPTX save, PNG export and local inspection passed (no model).', flush=True)
        if options.gridcraft:
            enter('/app new gridcraft analyst')
            wait_for('>analyst [ready]')
            native_call('analyst', 'new_workbook', {}, True)
            native_call('analyst', 'write_range', {'range': 'A1', 'values': [['Item', 'Count'], ['A', 4], ['B', 6]]}, True)
            native_call('analyst', 'set_cell', {'cell': 'B4', 'input': '=SUM(B2:B3)'}, True)
            saved = fresh / 'tmux-workbook.xlsx'
            native_call('analyst', 'save_workbook', {'path': str(saved)}, False)
            require(not saved.exists(), 'Denied GridCraft save wrote output')
            native_call('analyst', 'save_workbook', {'path': str(saved)}, True)
            with zipfile.ZipFile(saved) as archive:
                sheet = ET.fromstring(archive.read('xl/worksheets/sheet1.xml'))
                cell = next(c for c in sheet.iter() if c.tag.endswith('}c') and c.get('r') == 'B4')
                formula = next(c.text for c in cell if c.tag.endswith('}f'))
            require(formula.endswith('SUM(B2:B3)'), 'Saved workbook lost its formula')
            exported = fresh / 'tmux-workbook.csv'
            native_call('analyst', 'save_workbook', {'path': str(exported)}, True)
            with exported.open(encoding='utf-8-sig', newline='') as file:
                rows = list(csv.reader(file))
            require(rows[0] == ['Item', 'Count'] and float(rows[3][1]) == 10.0,
                    'GridCraft export lost data or calculated total')
            enter('/agent close analyst')
            wait_for('Closed analyst')
            enter('/agent select Caffie')
            print('Real tmux GridCraft data/formula, denied/approved XLSX save and CSV total passed (no model).', flush=True)
        if options.wordcraft:
            enter('/app new wordcraft writer')
            wait_for('>writer [ready]')
            native_call('writer', 'new_document', {'template': 'blank'}, True)
            native_call('writer', 'type_text', {'text': 'TMUX-WORD-ORIGINAL'}, True)
            native_call('writer', 'select_text', {'text': 'TMUX-WORD-ORIGINAL', 'occurrence': 1}, True)
            native_call('writer', 'type_text', {'text': 'TMUX-WORD-EDITED'}, True)
            saved = fresh / 'tmux-document.docx'
            native_call('writer', 'save_document', {'path': str(saved)}, False)
            require(not saved.exists(), 'Denied WordCraft save wrote output')
            native_call('writer', 'save_document', {'path': str(saved)}, True)
            with zipfile.ZipFile(saved) as archive:
                text = ''.join(ET.fromstring(archive.read('word/document.xml')).itertext())
            require('TMUX-WORD-EDITED' in text and 'TMUX-WORD-ORIGINAL' not in text,
                    'Saved DOCX does not contain the edited text')
            exported = fresh / 'tmux-word.pdf'
            native_call('writer', 'save_document', {'path': str(exported)}, True)
            require(exported.read_bytes()[:5] == b'%PDF-', 'WordCraft PDF export failed')
            enter('/agent close writer')
            wait_for('Closed writer')
            enter('/agent select Caffie')
            print('Real tmux WordCraft text replacement, denied/approved DOCX save and PDF export passed (no model).', flush=True)
        if options.soundcraft:
            source = fresh / 'tone.wav'
            samples = [round(4000 * math.sin(2 * math.pi * 440 * i / 48000)) for i in range(4800)]
            with wave.open(str(source), 'wb') as audio:
                audio.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
                audio.writeframes(struct.pack('<' + 'h' * len(samples), *samples))
            original = source.read_bytes()
            enter('/app new soundcraft musician')
            wait_for('>musician [ready]')
            native_call('musician', 'new_session', {'name': 'Tmux audio check', 'sample_rate': 48000}, True)
            native_call('musician', 'import_audio', {'path': str(source), 'at': 0}, True)
            saved = fresh / 'tmux-audio.scraft'
            native_call('musician', 'save_session', {'path': str(saved)}, False)
            require(not saved.exists(), 'Denied SoundCraft save wrote output')
            native_call('musician', 'save_session', {'path': str(saved)}, True)
            require(saved.is_file() and saved.stat().st_size > 0, 'Approved SoundCraft save produced no session')
            output = fresh / 'tmux-mix.wav'
            native_call('musician', 'bounce_mix', {'path': str(output), 'format': 'wav', 'bit_depth': '16',
                                                 'start': 0, 'end': .1, 'normalize': False}, True)
            with wave.open(str(output), 'rb') as audio:
                require(audio.getframerate() == 48000 and audio.getsampwidth() == 2 and audio.getnframes() == 4800,
                        'SoundCraft export audio format or duration mismatch')
                data = audio.readframes(4800)
            require(max(abs(v) for v in struct.unpack('<' + 'h' * (len(data) // 2), data)) > 100,
                    'SoundCraft exported silence')
            require(source.read_bytes() == original, 'SoundCraft changed the imported source')
            enter('/agent close musician')
            wait_for('Closed musician')
            enter('/agent select Caffie')
            print('Real tmux SoundCraft import, denied/approved save and non-silent WAV export passed (no playback or model).', flush=True)
        if options.layout:
            for width, height in ((80, 24), (40, 24), (40, 12), (110, 30)):
                require(tmux('resize-window', '-t', 'fresh', '-x', str(width), '-y', str(height)).returncode == 0,
                        'Could not resize tmux window')
                enter('/workspace')
                screen = wait_for('TO Caffie >')
                require('Caffie' in screen, 'Selected recipient disappeared')
                require(len(screen.splitlines()) <= height, 'Capture exceeds terminal height')
                enter('/inbox')
                wait_for('ACTIVITY TRAIL')
                enter('/back')
                wait_for('TO Caffie >')
                if options.plain:
                    styled = tmux('capture-pane', '-e', '-p', '-t', 'fresh').stdout
                    import re
                    require(not re.search(r'\x1b\[[0-9;]*m', styled), 'Plain terminal retained SGR color/style codes')
                print(f'Real tmux layout {width}x{height}: recipient, composer and inbox navigation passed.', flush=True)
            require(tmux('resize-window', '-t', 'fresh', '-x', '80', '-y', '24').returncode == 0, 'Could not restore window')
        if options.api:
            enter('/api setup freeai')
            wait_for('Free.ai presets saved')
            enter('/new agent freeai api-check')
            wait_for('api-check / context')
            enter('/setup skip')
            wait_for('api-check / review')
            enter('/setup create')
            wait_for('Configured model IDs')
            enter('/setup default')
            wait_for('api-check / work')
            enter('/setup cancel')
            wait_for('Agent setup cancelled')
            enter('/agent close')
            wait_for('Closed api-check')
            (fresh / 'image-request.json').write_text('{"prompt":"fixture preview only"}', encoding='utf-8')
            enter('/api run freeai-image image-request.json')
            wait_for('Review API request')
            enter('/api discard')
            wait_for('API draft discarded')
            require(len([r for r in requests() if r.get('method') == 'session/prompt']) == 1,
                    'API setup unexpectedly sent context to the existing fixture')
            print('Real tmux API preset, guided Rust configuration and request preview passed; no external API request sent.', flush=True)
            enter('/tool add fixture_helper Caffie 1 "Return the fixture marker"')
            wait_for('Agent tool registered')
            enter('/workflow run fixture_helper 1 "Exercise helper" SETUP-FIXTURE-OK')
            wait_for('agent declared done')
            require(len([r for r in requests() if r.get('method') == 'session/prompt']) == 2,
                    'Agent-tool workflow did not dispatch exactly one additional helper prompt')
            print('Real tmux bounded helper workflow stopped at the explicit done marker after one call.', flush=True)
        if options.images:
            image_bytes = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
            (fresh / 'image preview.png').write_bytes(image_bytes)
            before_image = len([r for r in requests() if r.get('method') == 'session/prompt'])
            enter('/image --list')
            wait_for('Local images:')
            wait_for('No images sent.')
            wait_for('image preview.png | image/png | 1x1')
            require(len([r for r in requests() if r.get('method') == 'session/prompt']) == before_image,
                    'Local image browser unexpectedly sent an ACP prompt')
            enter('/image --inspect "image preview.png"')
            wait_for('No image sent. image/png | 1x1')
            require(len([r for r in requests() if r.get('method') == 'session/prompt']) == before_image,
                    'Local inspection unexpectedly sent an ACP prompt')
            enter('/image --inspect "missing.png"')
            wait_for('Image unavailable')
            require(len([r for r in requests() if r.get('method') == 'session/prompt']) == before_image,
                    'Invalid local inspection unexpectedly sent an ACP prompt')
            print('Real tmux local image inspection displayed metadata and sent no provider prompt.', flush=True)
            enter('/image "image preview.png" Describe the fixture image')
            wait_for('[Image: image preview.png')
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                prompts = [r for r in requests() if r.get('method') == 'session/prompt']
                if len(prompts) > before_image:
                    break
                time.sleep(.1)
            require(len(prompts) == before_image + 1, 'Image command did not send exactly one prompt')
            blocks = prompts[-1]['params']['prompt']
            require(blocks[0] == {'type': 'text', 'text': 'Describe the fixture image'}, 'Image question changed')
            require(len(blocks) == 2 and blocks[1].get('type') == 'image'
                    and blocks[1].get('mimeType') == 'image/png'
                    and base64.b64decode(blocks[1]['data'], validate=True) == image_bytes,
                    'Provider did not receive the exact PNG content block')
            enter('/image "missing.png" This must not reach the provider')
            wait_for('Image unavailable')
            require(len([r for r in requests() if r.get('method') == 'session/prompt']) == before_image + 1,
                    'Invalid image unexpectedly sent a provider prompt')
            print('Real tmux PNG submission preserved exact image bytes; missing image sent no prompt (local fixture only).', flush=True)
            second = comparison_png()
            (fresh / 'result preview.png').write_bytes(second)
            wait_for('>Caffie [ready]', '>Caffie* [ready]')
            enter('/image --compare "image preview.png" "result preview.png" -- Compare image 2 to image 1')
            wait_for('[Image 2:')
            wait_for('>Caffie [ready]', '>Caffie* [ready]')
            prompts = [r for r in requests() if r.get('method') == 'session/prompt']
            require(len(prompts) == before_image + 2, 'Comparison did not send exactly one ACP prompt')
            require(prompts[-1]['params']['prompt'] == [
                {'type': 'text', 'text': 'Compare image 2 to image 1'},
                *[{'type': 'image', 'mimeType': 'image/png', 'data': base64.b64encode(data).decode()}
                  for data in (image_bytes, second)]], 'ACP comparison changed image order or bytes')
            enter('/image --compare "image preview.png" "missing.png" -- Do not send a partial comparison')
            wait_for('Image unavailable')
            require(len([r for r in requests() if r.get('method') == 'session/prompt']) == before_image + 2,
                    'Invalid comparison sent a partial ACP prompt')
            print('Real tmux ACP comparison preserved both images in order; invalid second image sent nothing.', flush=True)
        if options.codex_images:
            png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
            (fresh / 'codex preview.png').write_bytes(png)
            enter('/agent new codex-fixture image-reviewer')
            wait_for('>image-reviewer [ready]')
            enter('/image "codex preview.png" Inspect this preview')
            wait_for('CODEX-IMAGE-FIXTURE-OK')
            entries = [json.loads(line) for line in (fresh / 'codex-protocol.jsonl').read_text(encoding='utf-8').splitlines()]
            turns = [r for r in entries if r.get('method') == 'turn/start']
            require(len(turns) == 1, 'Expected one Codex image turn')
            require(turns[0]['params'] == {'threadId': 'image-thread', 'input': [
                {'type': 'text', 'text': 'Inspect this preview'},
                {'type': 'image', 'url': 'data:image/png;base64,' + base64.b64encode(png).decode()}]},
                'Codex image snapshot or recipient changed')
            wait_for('>image-reviewer [ready]')
            second = comparison_png()
            (fresh / 'codex result.png').write_bytes(second)
            enter('/image --compare "codex preview.png" "codex result.png" -- Compare image 2 to image 1')
            wait_for('[Image 2:')
            wait_for('>image-reviewer [ready]')
            entries = [json.loads(line) for line in (fresh / 'codex-protocol.jsonl').read_text(encoding='utf-8').splitlines()]
            turns = [r for r in entries if r.get('method') == 'turn/start']
            require(len(turns) == 2, 'Comparison did not send exactly one Codex turn')
            require(turns[-1]['params'] == {'threadId': 'image-thread', 'input': [
                {'type': 'text', 'text': 'Compare image 2 to image 1'},
                *[{'type': 'image', 'url': 'data:image/png;base64,' + base64.b64encode(data).decode()}
                  for data in (png, second)]]}, 'Codex comparison changed image order or bytes')
            enter('/image --compare "codex preview.png" "missing.png" -- Do not send a partial comparison')
            wait_for('Image unavailable')
            entries = [json.loads(line) for line in (fresh / 'codex-protocol.jsonl').read_text(encoding='utf-8').splitlines()]
            require(len([r for r in entries if r.get('method') == 'turn/start']) == 2,
                    'Invalid comparison sent a partial Codex turn')
            enter('/agent close image-reviewer')
            wait_for('Closed image-reviewer')
            enter('/agent select Caffie')
            print('Real tmux Codex single-image and comparison routes preserved exact bytes; invalid comparison sent nothing (local fixture only).', flush=True)
        if options.filmcraft:
            enter('/app new filmcraft movie')
            wait_for('>movie [ready]')
            enter('/app tools')
            wait_for('sequence_inspect')
            enter('/app schema filmcraft')
            wait_for('file.newSequence')
            enter('/agent close movie')
            wait_for('Closed movie')
            enter('/agent select Caffie')
            print('Real tmux FilmCraft helper startup, catalogue, schema and close passed; no edits.', flush=True)
        if options.layout:
            require(tmux('resize-window', '-t', 'fresh', '-x', '40', '-y', '12').returncode == 0, 'Could not narrow review window')
            enter('COFAI-REVIEW-FIXTURE')
            wait_for('NEEDS REVIEW')
            require(tmux('send-keys', '-t', 'fresh', 'Tab').returncode == 0, 'Could not open review')
            wait_for('REVIEW @1')
            require(tmux('send-keys', '-t', 'fresh', 'Enter').returncode == 0, 'Could not test unselected Enter')
            require(not any(r.get('id') == 'fixture-review' for r in requests()), 'Enter answered without an explicit choice')
            found_end = False
            for _ in range(20):
                screen = tmux('capture-pane', '-p', '-t', 'fresh').stdout
                if 'REVIEW-END' in screen:
                    found_end = True
                    break
                require(tmux('send-keys', '-t', 'fresh', 'NPage').returncode == 0, 'Could not scroll review')
                time.sleep(.1)
            require(found_end, 'Long review details were not reachable at 40x12')
            require(tmux('send-keys', '-t', 'fresh', 'Down', 'Down', 'Enter').returncode == 0, 'Could not select denial')
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                replies = [r for r in requests() if r.get('id') == 'fixture-review']
                if replies:
                    break
                time.sleep(.1)
            require(len(replies) == 1 and replies[0].get('result', {}).get('outcome', {}).get('optionId') == 'deny',
                    'Expected exactly one explicit denial')
            require(tmux('resize-window', '-t', 'fresh', '-x', '80', '-y', '24').returncode == 0, 'Could not restore review window')
            print('Real tmux 40x12 review: full details reachable, no default answer, explicit denial passed.', flush=True)
        if options.input_burst:
            enter('/agent select Caffie')
            wait_for('>Caffie [ready]', '>Caffie* [ready]')
            baseline = len([r for r in requests() if r.get('method') == 'session/prompt'])
            burst = 'Input burst: ' + ''.join(f'{i:03d}:quoted="value"; ' for i in range(32)) + 'END-OF-BURST'
            started = time.monotonic()
            enter(burst)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                sent = [r for r in requests() if r.get('method') == 'session/prompt'][baseline:]
                if sent:
                    break
                time.sleep(.1)
            require(len(sent) == 1, 'Rapid input did not produce exactly one provider prompt')
            blocks = sent[0]['params']['prompt']
            require(len(blocks) == 1 and blocks[0].get('type') == 'text', 'Rapid input changed content block structure')
            # Caffie intentionally prefixes her current tool guide on each turn.
            guide, separator, message = blocks[0]['text'].rpartition('\n\nUser message:\n')
            require(guide.startswith('Cof-Ai live tool guide') and separator and message == burst,
                    'Rapid input user message was changed or truncated')
            wait_for('>Caffie [ready]', '>Caffie* [ready]')
            require(len([r for r in requests() if r.get('method') == 'session/prompt']) == baseline + 1,
                    'Rapid input was submitted more than once')
            print(f'Real tmux input burst preserved all {len(burst)} characters exactly once ({time.monotonic() - started:.2f}s including harness calls).', flush=True)
        before_close_test = len([r for r in requests() if r.get('method') == 'session/prompt'])
        enter('/new agent setup-fixture close-check')
        wait_for('close-check / context')
        enter('/setup skip')
        wait_for('close-check / review')
        enter('/setup create')
        wait_for('fixture-two')
        enter('/agent close close-check')
        if not options.input_burst:
            wait_for('Closed close-check')
        # Burst mode deliberately queues the next command without waiting for
        # close acknowledgement, covering input during synchronous cleanup.
        enter('/new agent setup-fixture after-close')
        wait_for('after-close / context')
        enter('/setup cancel')
        wait_for('Agent setup cancelled')
        require(len([r for r in requests() if r.get('method') == 'session/prompt']) == before_close_test,
                'Closing guided setup unexpectedly sent a model prompt')
        print('Closing an agent during setup allowed fresh setup without sending a prompt.', flush=True)
        if options.input_burst:
            print('Immediately queued command after agent close reached guided setup intact.', flush=True)
        require(tmux('send-keys', '-t', 'fresh', '-l', '/quit').returncode == 0, 'Could not send /quit')
        require(tmux('send-keys', '-t', 'fresh', 'Enter').returncode == 0, 'Could not submit /quit')
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and tmux('has-session', '-t', '=fresh').returncode == 0:
            time.sleep(.1)
        require(tmux('has-session', '-t', '=fresh').returncode != 0, 'Session did not exit')
        print('Hub quit and session removal passed.', flush=True)
    finally:
        # Give the hub a chance to close its native subprocesses even after a
        # failed assertion. Killing tmux first can leave Windows executables open.
        if tmux('has-session', '-t', '=fresh').returncode == 0:
            tmux('send-keys', '-t', 'fresh', 'C-u')
            tmux('send-keys', '-t', 'fresh', '-l', '/quit')
            tmux('send-keys', '-t', 'fresh', 'Enter')
            shutdown_deadline = time.monotonic() + 10
            while time.monotonic() < shutdown_deadline and tmux('has-session', '-t', '=fresh').returncode == 0:
                time.sleep(.1)
        tmux('kill-server')
print('Temporary project removed.', flush=True)
