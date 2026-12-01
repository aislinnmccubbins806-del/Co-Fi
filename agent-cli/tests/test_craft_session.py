import json
import os
from pathlib import Path
import tempfile
import time
import unittest

from companion_cli.hub.terminal import Hub


@unittest.skipUnless(os.environ.get('COFAI_CRAFT_TEST'), 'Opt-in installed Craft integration')
class CraftHubTests(unittest.TestCase):
    def test_craft_anything_comparison_report_and_separate_investigations(self):
        import struct
        import zlib
        from jsonschema import Draft202012Validator
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='investigation-hub-') as directory:
            workspace = Path(directory)
            def png(pixels):
                def chunk(kind, data):
                    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
                return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 2, 1, 8, 2, 0, 0, 0))
                        + chunk(b'IDAT', zlib.compress(b'\0' + pixels)) + chunk(b'IEND', b''))
            before, after = workspace / 'before.png', workspace / 'after.png'
            before.write_bytes(png(b'\x94\xe2\xd5' * 2))
            after.write_bytes(png(b'\x94\xe2\xd5\xff\xc4\x5d'))
            hub = Hub(workspace)
            try:
                self.assertTrue(hub.submit('/app new craft-anything investigator'), hub.notice)
                session = hub.manager.sessions['investigator']
                self.pump(hub, lambda: session.status == 'ready')
                def call(tool, args, allow=True, actor=session):
                    self.assertTrue(hub.submit('/agent select ' + actor.name), hub.notice)
                    schema = actor.adapter.catalogue(tool)['inputSchema']
                    Draft202012Validator.check_schema(schema)
                    Draft202012Validator(schema).validate(args)
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': args})), hub.notice)
                    self.review(hub, actor, allow)
                    if allow:
                        self.assertTrue(hub.responses[actor.name].startswith('{'), hub.responses[actor.name])
                        result = json.loads(hub.responses[actor.name])['result']
                        self.assertFalse(result.get('isError'), result)
                        value = json.loads(next(item['text'] for item in result['content'] if item['type'] == 'text'))
                        return value.get('result', value) if 'operation' not in value else value
                comparison = {'before': {'path': str(before)}, 'after': {'path': str(after)}, 'tolerance': 0}
                for tool, args in [
                    ('core_action_approve', {'tool': 'anything'}), ('settings_set', {}), ('project_delete', {}),
                    ('build_file_write', {}), ('core_evidence_import', {}),
                    ('core_plan_update', {'steps': []}),
                    ('web_pixels_compare', dict(comparison, before={'base64': 'anything'})),
                    ('web_pixels_compare', dict(comparison, before={'path': str(root / 'README.md')})),
                    ('core_report_write', {'path': str(workspace / 'report.html'), 'format': 'markdown', 'include_evidence': True})]:
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': args})
                oversized = workspace / 'large.png'
                oversized.write_bytes(before.read_bytes() + bytes(409600))
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('stage', {'tool': 'web_pixels_compare', 'arguments': dict(comparison, before={'path': str(oversized)})})
                staged = session.adapter.backend.request('stage', {'tool': 'web_pixels_compare', 'arguments': comparison})
                session.adapter.backend.request('decide', {'id': staged['id'], 'allow': True})
                original_after = after.read_bytes()
                after.write_bytes(original_after + bytes(409600))
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('run', {'id': staged['id']})
                after.write_bytes(original_after)
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('run', {'id': staged['id']})
                first_state = call('core_session_show', {})
                self.assertTrue(first_state['clean_room'])
                self.assertEqual(first_state['evidence_records'], 0)
                first_project = Path(first_state['project']['path'])
                # Rust canonical paths retain Windows' extended-path prefix.
                self.assertTrue(first_project.parent.samefile(workspace))
                call('core_brief_write', {'question': 'Did the local image pixels change?', 'done_when': 'Record a measured difference without claiming visual quality.'})
                current = call('core_investigation_show', {})
                call('core_plan_update', {'based_on_revision': current['revision'], 'steps': [{'title': 'Compare exports', 'status': 'doing'}]})
                compared = call('web_pixels_compare', comparison)
                self.assertEqual(compared['result']['differing_pixels'], 1)
                self.assertEqual(compared['result']['total_pixels'], 2)
                evidence = compared['id']
                call('core_finding_record', {'statement': 'One of two pixels differs.', 'confidence': 'derived', 'evidence_ids': [evidence]})
                call('core_unknown_add', {'question': 'Does the image meet the visual brief?', 'severity': 'low', 'probes': ['Human visual review']})
                self.assertIn('visual brief', json.dumps(call('core_unknowns_show', {})))
                call('core_handoff_write', {'text': 'Measured difference recorded; visual quality remains unverified.'})
                self.assertIn(evidence, json.dumps(call('core_evidence_show', {'detail': 'summary'})))
                report = workspace / 'investigation.md'
                report_args = {'path': str(report), 'format': 'markdown', 'include_evidence': True}
                call('core_report_write', report_args, False)
                self.assertFalse(report.exists())
                call('core_report_write', report_args)
                content = report.read_text(encoding='utf-8')
                self.assertIn('One of two pixels differs.', content)
                self.assertIn(evidence, content)
                self.assertIn('visual brief', content)
                self.assertTrue(hub.submit('/app new craft-anything separate'), hub.notice)
                separate = hub.manager.sessions['separate']
                self.pump(hub, lambda: separate.status == 'ready')
                second_state = call('core_session_show', {}, actor=separate)
                self.assertNotEqual(second_state['project']['path'], str(first_project))
                self.assertIsNone(call('core_investigation_show', {}, actor=separate)['brief'])
                self.assertEqual(len(list(workspace.glob('.cofai-investigation-*.cany'))), 2)
            finally:
                hub.close()

    def test_texturecraft_reviewed_paint_fill_and_embedded_mesh_export(self):
        import struct
        from PIL import Image
        from jsonschema import Draft202012Validator
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='texturecraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace)
            try:
                self.assertTrue(hub.submit('/app new texturecraft painter'), hub.notice)
                session = hub.manager.sessions['painter']
                self.pump(hub, lambda: session.status == 'ready')
                def call(tool, args, allow=True):
                    schema = session.adapter.catalogue(tool)['inputSchema']
                    Draft202012Validator.check_schema(schema)
                    Draft202012Validator(schema).validate(args)
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': args})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        self.assertTrue(hub.responses['painter'].startswith('{'), f'{tool}: {hub.responses["painter"]}')
                        result = json.loads(hub.responses['painter'])['result']
                        self.assertFalse(result.get('isError'), result)
                        return json.loads(next(item['text'] for item in result['content'] if item['type'] == 'text'))
                stroke = {'points': [[600, 400], [640, 400], [680, 400]], 'viewport': [1280, 800], 'color': '#ffc45d', 'size': 20, 'hardness': 100}
                paint_schema = session.adapter.catalogue('paint_stroke')['inputSchema']
                self.assertFalse(Draft202012Validator(paint_schema).is_valid(dict(stroke, points=[[640, 801]])))
                for tool, args in [
                    ('project_open', {'path': 'untrusted.tcraft'}),
                    ('command_run', {'id': 'file.open', 'params': {}}),
                    ('paint_stroke', dict(stroke, viewport=[128, 128])),
                    ('paint_stroke', dict(stroke, points=[[640, 801]])),
                    ('mesh_export', {'path': '../outside.glb', 'format': 'glb'}),
                    ('project_save', {'path': str(workspace / 'absolute.tcraft')}),
                    ('textures_export', {'dir': 'maps', 'format': 'png', 'size': 8192, 'padding': 'none'})]:
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': args})
                created = call('project_new', {'name': 'PaintCheck', 'mesh': 'cube', 'resolution': 128})
                first_layer = created['selectedLayer']
                export = {'dir': 'before', 'format': 'png', 'size': 128, 'padding': 'none'}
                call('textures_export', export, False)
                self.assertFalse((workspace / 'before').exists())
                before = call('textures_export', export)['files']
                call('paint_stroke', stroke)
                call('textures_export', dict(export, dir='painted'))
                changed = False
                for filename in before:
                    path = workspace / filename
                    with Image.open(path) as a, Image.open(workspace / 'painted' / path.name) as b:
                        self.assertEqual(a.size, (128, 128))
                        changed = changed or a.convert('RGBA').tobytes() != b.convert('RGBA').tobytes()
                self.assertTrue(changed, 'Native paint stamp count did not correspond to changed pixels')
                fill = call('command_run', {'id': 'layer.add.fill', 'params': {'name': 'Cyan', 'color': '#94e2d5', 'roughness': .5, 'metallic': 0}})['layer']
                call('textures_export', dict(export, dir='cyan'))
                call('command_run', {'id': 'layer.fill.set', 'params': {'layer': fill, 'channel': 'baseColor', 'color': '#ffc45d'}})
                call('command_run', {'id': 'edit.undo', 'params': {'steps': 1}})
                call('command_run', {'id': 'edit.redo', 'params': {'steps': 1}})
                call('textures_export', dict(export, dir='amber'))
                with Image.open(workspace / 'cyan/cube_Cube_baseColor.png') as a, Image.open(workspace / 'amber/cube_Cube_baseColor.png') as b:
                    self.assertNotEqual(a.tobytes(), b.tobytes())
                call('command_run', {'id': 'layer.add.paint', 'params': {'name': 'Detail'}})
                call('command_run', {'id': 'layer.select', 'params': {'layer': first_layer, 'target': 'content'}})
                call('session_inspect', {})
                call('project_save', {'path': 'painted.tcraft'})
                self.assertGreater((workspace / 'painted.tcraft').stat().st_size, 0)
                call('mesh_export', {'path': 'painted.glb', 'format': 'glb'})
                glb = (workspace / 'painted.glb').read_bytes()
                magic, version, length = struct.unpack_from('<4sII', glb)
                self.assertEqual((magic, version, length), (b'glTF', 2, len(glb)))
                chunk_length, chunk_type = struct.unpack_from('<II', glb, 12)
                self.assertEqual(chunk_type, 0x4E4F534A)
                document = json.loads(glb[20:20 + chunk_length])
                self.assertTrue(document['meshes'])
                self.assertTrue(document['images'])
                self.assertTrue(all('bufferView' in item and 'uri' not in item for item in document['images']))
                self.assertTrue(all('uri' not in item for item in document['buffers']))
            finally:
                hub.close()

    def test_materialcraft_reviewed_nodes_edit_and_map_exports(self):
        from PIL import Image
        from jsonschema import Draft202012Validator
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='materialcraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace)
            try:
                self.assertTrue(hub.submit('/app new materialcraft material'), hub.notice)
                session = hub.manager.sessions['material']
                self.pump(hub, lambda: session.status == 'ready')
                def call(tool, args, allow=True):
                    schema = session.adapter.catalogue(tool)['inputSchema']
                    Draft202012Validator.check_schema(schema)
                    Draft202012Validator(schema).validate(args)
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': args})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        self.assertTrue(hub.responses['material'].startswith('{'), f'{tool}: {hub.responses["material"]}')
                        result = json.loads(hub.responses['material'])['result']
                        self.assertFalse(result.get('isError'), result)
                        return json.loads(next(item['text'] for item in result['content'] if item['type'] == 'text'))
                for tool, args in [
                    ('command_run', {'id': 'file.open', 'params': {}}),
                    ('package_open', {'path': 'untrusted.mcraft'}),
                    ('node_add', {'def': 'bitmap', 'params': {}}),
                    ('node_param', {'id': 1, 'param': 'identifier', 'value': '../escape'}),
                    ('package_save', {'path': '../outside.mcraft'}),
                    ('package_save', {'path': str(workspace / 'absolute.mcraft')}),
                    ('outputs_export', {'dir': 'maps', 'format': 'png', 'depth': 8, 'pattern': '../escape'}),
                    ('graph_new', {'name': 'TooBig', 'template': 'pbr', 'size': 8192})]:
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': args})
                call('library_list', {'filter': 'uniform'})
                call('graph_new', {'name': 'Template', 'template': 'pbr', 'size': 16})
                call('graph_new', {'name': 'Material', 'template': 'empty', 'size': 64})
                uniform = call('node_add', {'def': 'uniform', 'params': {'color': '#94e2d5'}})['id']
                blend = call('node_add', {'def': 'blend', 'params': {'opacity': 1, 'mode': 0}})['id']
                color = call('node_add', {'def': 'output', 'params': {'identifier': 'base_color', 'usage': 0}})['id']
                noise = call('node_add', {'def': 'perlin_noise', 'params': {'scale': 8, 'disorder': .2}})['id']
                levels = call('node_add', {'def': 'levels', 'params': {'in_mid': .5}})['id']
                normal = call('node_add', {'def': 'normal', 'params': {'intensity': 1, 'format': 0}})['id']
                normal_output = call('node_add', {'def': 'output', 'params': {'identifier': 'normal', 'usage': 1}})['id']
                for source, target, port in [(uniform, blend, 'foreground'), (blend, color, 'input'),
                                             (noise, levels, 'input'), (levels, normal, 'input'), (normal, normal_output, 'input')]:
                    call('node_connect', {'from': source, 'to': target, 'toPort': port})
                inspected = call('session_inspect', {})
                self.assertIn('base_color', json.dumps(inspected))
                export = {'dir': 'maps', 'format': 'png', 'depth': 8, 'pattern': '$(identifier)'}
                crowded = workspace / 'crowded'
                crowded.mkdir()
                for index in range(1025):
                    (crowded / str(index)).touch()
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('stage', {'tool': 'outputs_export', 'arguments': dict(export, dir='crowded')})
                call('outputs_export', export, False)
                self.assertFalse((workspace / 'maps').exists())
                call('outputs_export', export)
                # Existing generated PNG destinations are checked on subsequent exports.
                call('outputs_export', export)
                call('node_param', {'id': uniform, 'param': 'color', 'value': '#ffc45d'})
                call('outputs_export', dict(export, dir='edited'))
                for extension in ('mcraft', 'sbs'):
                    call('package_save', {'path': 'material.' + extension})
                    self.assertGreater((workspace / ('material.' + extension)).stat().st_size, 0)
                with Image.open(workspace / 'maps/base_color.png') as first, Image.open(workspace / 'edited/base_color.png') as edited:
                    self.assertEqual(first.size, (64, 64))
                    self.assertEqual(edited.size, first.size)
                    self.assertNotEqual(first.convert('RGB').tobytes(), edited.convert('RGB').tobytes())
                with Image.open(workspace / 'maps/normal.png') as normal_map:
                    self.assertEqual(normal_map.size, (64, 64))
                    self.assertGreater(len(set(normal_map.convert('RGB').getdata())), 1)
            finally:
                hub.close()

    def test_effectcraft_reviewed_animation_and_frame_exports(self):
        from PIL import Image
        from jsonschema import Draft202012Validator
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='effectcraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace)
            try:
                self.assertTrue(hub.submit('/app new effectcraft animator'), hub.notice)
                session = hub.manager.sessions['animator']
                self.pump(hub, lambda: session.status == 'ready')
                creation_schema = session.adapter.catalogue('execute_command')['inputSchema']
                self.assertFalse(Draft202012Validator(creation_schema).is_valid(
                    {'command': 'layer.newSolid', 'params': {'color': 'red'}}))
                def call(tool, args, allow=True):
                    schema = session.adapter.catalogue(tool)['inputSchema']
                    Draft202012Validator.check_schema(schema)
                    Draft202012Validator(schema).validate(args)
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': args})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        self.assertTrue(hub.responses['animator'].startswith('{'), f'{tool} {args}: {hub.responses["animator"]}')
                        result = json.loads(hub.responses['animator'])['result']
                        self.assertFalse(result.get('isError'), result)
                        return result
                for tool, args in [
                    ('run_script', {'code': 'anything'}),
                    ('open_project', {'path': str(workspace / 'untrusted.ecproj')}),
                    ('execute_command', {'command': 'file.open', 'params': {}}),
                    ('set_property', {'layer': 'Cyan', 'path': 'transform/rotation', 'value': 5, 'expression': 'time*90'}),
                    ('set_property', {'layer': 'Cyan', 'path': str(root / 'outside'), 'value': 5}),
                    ('save_project', {'path': str(workspace.parent / 'outside.ecproj')}),
                    ('render_frame', {'path': str(workspace / 'x.png'), 'max_side': 0, 'inline': False})]:
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': args})
                call('open_project', {'new': True})
                call('execute_command', {'command': 'comp.new', 'params': {'name': 'Motion check', 'width': 128, 'height': 128, 'duration': 2, 'frameRate': 24}})
                call('execute_command', {'command': 'layer.newText', 'params': {'name': 'Title', 'text': 'Cof-Ai', 'size': 16, 'fill': '#ffffff'}})
                call('execute_command', {'command': 'layer.newShape', 'params': {'name': 'Badge', 'kind': 'ellipse', 'size': [16, 16], 'fill': '#ffc45d'}})
                call('execute_command', {'command': 'layer.newSolid', 'params': {'name': 'Cyan', 'color': '#94e2d5', 'width': 128, 'height': 128}})
                call('get_project', {})
                call('get_state', {})
                call('get_comp', {})
                call('get_layer', {'layer': 'Cyan', 'flat': True, 'depth': 2})
                for path, value in [('transform/position', [64, 64]), ('transform/anchor', [64, 64]),
                                    ('transform/scale', [100, 100]), ('transform/rotation', 0)]:
                    call('set_property', {'layer': 'Cyan', 'path': path, 'value': value})
                    call('get_property', {'layer': 'Cyan', 'path': path})
                call('undo', {'steps': 1})
                call('redo', {'steps': 1})
                call('set_property', {'layer': 'Cyan', 'path': 'transform/opacity', 'value': 100, 'time': 0})
                call('set_property', {'layer': 'Cyan', 'path': 'transform/opacity', 'value': 0, 'time': 1})
                inspected = call('get_property', {'layer': 'Cyan', 'path': 'transform/opacity', 'time': 1})
                self.assertIn('key', json.dumps(inspected).lower())
                saved = workspace / 'motion.ecproj'
                call('save_project', {'path': str(saved)}, False)
                self.assertFalse(saved.exists())
                call('save_project', {'path': str(saved)})
                self.assertGreater(saved.stat().st_size, 0)
                frames = [workspace / 'start.png', workspace / 'end.png']
                for time_index, path in enumerate(frames):
                    call('render_frame', {'path': str(path), 'max_side': 128, 'time': time_index, 'inline': False})
                with Image.open(frames[0]) as start, Image.open(frames[1]) as end:
                    self.assertEqual(start.size, (128, 128))
                    self.assertEqual(end.size, start.size)
                    self.assertNotEqual(start.convert('RGB').tobytes(), end.convert('RGB').tobytes())
            finally:
                hub.close()

    def test_cadcraft_reviewed_geometry_and_exports(self):
        import xml.etree.ElementTree as ET
        from jsonschema import Draft202012Validator
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='cadcraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace)
            try:
                self.assertTrue(hub.submit('/app new cadcraft engineer'), hub.notice)
                session = hub.manager.sessions['engineer']
                self.pump(hub, lambda: session.status == 'ready')
                def call(tool, args, allow=True):
                    schema = session.adapter.catalogue(tool)['inputSchema']
                    Draft202012Validator.check_schema(schema)
                    Draft202012Validator(schema).validate(args)
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': args})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        self.assertTrue(hub.responses['engineer'].startswith('{'), hub.responses['engineer'])
                        result = json.loads(hub.responses['engineer'])['result']
                        self.assertFalse(result.get('isError'), result)
                        return result
                for tool, args in [('script', {}), ('command_line', {}), ('open', {}),
                    ('execute', {'command': 'open', 'params': {'path': str(root / 'outside.dxf')}}),
                    ('execute', {'command': 'circle', 'params': {'center': [0, 0], 'radius': -1}}),
                    ('save', {'path': str(workspace.parent / 'outside.dxf')})]:
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': args})
                call('new_drawing', {'metric': True})
                call('execute', {'command': 'line', 'params': {'points': [[0, 0], [100, 0]], 'closed': False}})
                call('execute', {'command': 'circle', 'params': {'center': [50, 30], 'radius': 12}})
                call('execute', {'command': 'rectang', 'params': {'p1': [0, 0], 'p2': [100, 60]}})
                call('execute', {'command': 'text', 'params': {'at': [5, 70], 'text': 'COFAI-CAD-CHECK', 'height': 5}})
                call('execute', {'command': 'undo', 'params': {'count': 1}})
                call('execute', {'command': 'redo', 'params': {'count': 1}})
                inspected = call('inspect_drawing', {'entities': True, 'limit': 20})
                self.assertIn('COFAI-CAD-CHECK', json.dumps(inspected))
                saved = workspace / 'drawing.dxf'
                call('save', {'path': str(saved)}, False)
                self.assertFalse(saved.exists())
                call('save', {'path': str(saved)})
                self.assertIn(b'COFAI-CAD-CHECK', saved.read_bytes())
                svg, png = workspace / 'drawing.svg', workspace / 'drawing.png'
                call('save', {'path': str(svg)})
                call('save', {'path': str(png)})
                self.assertTrue(ET.parse(svg).getroot().tag.endswith('svg'))
                self.assertEqual(png.read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
            finally:
                hub.close()

    def test_lightcraft_reviewed_exposure_preserves_source_and_changes_pixels(self):
        import struct
        import zlib
        from PIL import Image
        from jsonschema import Draft202012Validator
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='lightcraft-hub-') as directory:
            workspace = Path(directory)
            def chunk(kind, data):
                return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
            original = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 64, 64, 8, 2, 0, 0, 0))
                        + chunk(b'IDAT', zlib.compress((b'\0' + b'\x40\x60\x80' * 64) * 64)) + chunk(b'IEND', b''))
            source = workspace / 'source.png'
            source.write_bytes(original)
            hub = Hub(workspace)
            try:
                self.assertTrue(hub.submit('/app new lightcraft photo'), hub.notice)
                session = hub.manager.sessions['photo']
                self.pump(hub, lambda: session.status == 'ready')
                def call(tool, args, allow=True):
                    Draft202012Validator(session.adapter.catalogue(tool)['inputSchema']).validate(args)
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': args})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        self.assertTrue(hub.responses['photo'].startswith('{'), hub.responses['photo'])
                        result = json.loads(hub.responses['photo'])['result']
                        self.assertFalse(result.get('isError'), result)
                        return result
                for tool, args in [('command_run', {}), ('apply_preset', {}),
                    ('import', {'paths': [str(source)], 'mode': 'move'}),
                    ('import', {'paths': [str(root / 'game/cof-ai-player-select-v1.png')], 'mode': 'add'}),
                    ('set_develop', {'values': {'light.exposure': 6}}),
                    ('set_develop', {'settings': {'path': str(source)}}),
                    ('export', {'path': str(workspace / 'bad.png'), 'format': 'png', 'longEdge': 64, 'addToPhotos': True})]:
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': args})
                call('import', {'paths': [str(source)], 'mode': 'add'})
                before, after = workspace / 'before.png', workspace / 'after.png'
                call('export', {'path': str(before), 'format': 'png', 'longEdge': 64}, False)
                self.assertFalse(before.exists())
                call('export', {'path': str(before), 'format': 'png', 'longEdge': 64})
                call('set_develop', {'values': {'light.exposure': 1.0}})
                call('get_develop', {})
                call('export', {'path': str(after), 'format': 'png', 'longEdge': 64})
                with Image.open(before) as a, Image.open(after) as b:
                    self.assertEqual(a.size, (64, 64))
                    self.assertEqual(b.size, (64, 64))
                    self.assertGreater(sum(b.convert('RGB').getpixel((32, 32))), sum(a.convert('RGB').getpixel((32, 32))))
                self.assertEqual(source.read_bytes(), original)
            finally:
                hub.close()

    def test_figcraft_vector_path_save_reopen_and_export(self):
        from companion_cli.hub.transport import RemoteRpcError
        from jsonschema import Draft202012Validator
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='figcraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace)
            try:
                def connect():
                    self.assertTrue(hub.submit('/app new figcraft designer'), hub.notice)
                    session = hub.manager.sessions['designer']
                    self.pump(hub, lambda: session.status == 'ready')
                    return session
                session = connect()
                def call(tool, args, allow=True):
                    schema = session.adapter.catalogue(tool)['inputSchema']
                    Draft202012Validator(schema).validate(args)
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': args})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        self.assertTrue(hub.responses['designer'].startswith('{'), hub.responses['designer'])
                        result = json.loads(hub.responses['designer'])['result']
                        self.assertFalse(result.get('isError'), result)
                        return result
                for tool, args in [('run_command', {}), ('batch', {}), ('pointer', {}),
                                   ('open_file', {'path': str(root / 'README.md')}),
                                   ('inspect_document', {'document': str(root / 'outside.figcraft')}),
                                   ('create_node', {'type': 'vector', 'path': 'C:/outside.svg'}),
                                   ('create_node', {'type': 'rectangle', 'props': {'image': 'outside.png'}})]:
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': args})
                call('create_node', {'type': 'vector', 'name': 'COFAI-VECTOR', 'path': 'M0 0 L100 0 L50 80 Z',
                                     'props': {'fill': '#94e2d5'}})
                call('create_node', {'type': 'text', 'name': 'COFAI-TEXT', 'x': 0, 'y': 100,
                                     'text': 'Reviewed design', 'props': {'fontSize': 18}})
                saved = workspace / 'design.figcraft'
                call('save_file', {'path': str(saved)}, False)
                self.assertFalse(saved.exists())
                call('save_file', {'path': str(saved)})
                self.assertGreater(saved.stat().st_size, 0)
                self.assertTrue(hub.submit('/agent close designer'), hub.notice)
                session = connect()
                call('open_file', {'path': str(saved)})
                inspected = json.dumps(call('inspect_document', {'depth': 2, 'maxBytes': 24000}))
                self.assertIn('COFAI-VECTOR', inspected)
                self.assertIn('Reviewed design', inspected)
                preview = workspace / 'preview.png'
                call('export', {'path': str(preview), 'format': 'png', 'scale': 1})
                self.assertEqual(preview.read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
            finally:
                hub.close()

    def test_deckcraft_slides_save_reopen_and_image_export(self):
        import struct
        import zlib
        import zipfile
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='deckcraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace)
            try:
                def connect():
                    self.assertTrue(hub.submit('/app new deckcraft presenter'), hub.notice)
                    session = hub.manager.sessions['presenter']
                    self.pump(hub, lambda: session.status == 'ready')
                    return session
                session = connect()
                def call(tool, args, allow=True):
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': args})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        self.assertTrue(hub.responses['presenter'].startswith('{'), hub.responses['presenter'])
                        result = json.loads(hub.responses['presenter'])['result']
                        self.assertFalse(result.get('isError'), result)
                        return result
                for tool in ('run_command', 'batch', 'call_app', 'key', 'pointer', 'screenshot'):
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': {}})
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('stage', {'tool': 'save_presentation', 'arguments': {'path': str(workspace.parent / 'outside.pptx')}})
                call('new_presentation', {'blank': True, 'theme': 'Meadow'})
                call('add_slide', {'layout': 'titleAndContent', 'title': 'COFAI-DECK-CHECK', 'body': 'Reviewed creation\nSecond point'})
                call('add_shape', {'preset': 'rect', 'x': 30, 'y': 400, 'w': 100, 'h': 50, 'fill': '#94e2d5'})
                picture = workspace / 'source.png'
                def chunk(kind, data):
                    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
                picture_bytes = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 2, 1, 8, 2, 0, 0, 0))
                                 + chunk(b'IDAT', zlib.compress(b'\x00\x94\xe2\xd5\xff\xc4\x5d')) + chunk(b'IEND', b''))
                picture.write_bytes(picture_bytes)
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('stage', {'tool': 'insert_picture', 'arguments': {'path': str(root / 'game/cof-ai-player-select-v1.png')}})
                call('insert_picture', {'path': str(picture), 'x': 200, 'y': 400, 'w': 40, 'h': 40})
                call('add_slide', {'layout': 'blank', 'title': 'Data slide'})
                call('insert_table', {'rows': 2, 'cols': 2, 'data': [['Item', 'Count'], ['Reviewed', '10']],
                                      'x': 30, 'y': 30, 'w': 300, 'h': 120})
                call('insert_chart', {'type': 'column', 'title': 'Observed counts', 'categories': ['A', 'B'],
                                      'series': [{'name': 'Count', 'values': [4, 6]}],
                                      'x': 380, 'y': 30, 'w': 500, 'h': 350})
                saved = workspace / 'presentation.pptx'
                call('save_presentation', {'path': str(saved)}, False)
                self.assertFalse(saved.exists())
                call('save_presentation', {'path': str(saved)})
                with zipfile.ZipFile(saved) as archive:
                    self.assertIn('COFAI-DECK-CHECK', archive.read('ppt/slides/slide1.xml').decode())
                    self.assertTrue(any(name.startswith('ppt/media/') for name in archive.namelist()))
                    self.assertIn('Reviewed', archive.read('ppt/slides/slide2.xml').decode())
                self.assertTrue(hub.submit('/agent close presenter'), hub.notice)
                session = connect()
                call('open_presentation', {'path': str(saved)})
                inspected = call('inspect_slide', {'index': 0})
                self.assertIn('COFAI-DECK-CHECK', json.dumps(inspected))
                data_slide = json.dumps(call('inspect_slide', {'index': 1}))
                self.assertIn('Reviewed', data_slide)
                self.assertIn('Observed counts', data_slide)
                exported = workspace / 'preview.png'
                call('export', {'path': str(exported), 'format': 'png', 'slide': 0, 'scale': 0.5})
                self.assertEqual(exported.read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
                self.assertEqual(picture.read_bytes(), picture_bytes)
            finally:
                hub.close()

    def test_gridcraft_create_calculate_and_export_without_import_gateway(self):
        from jsonschema import Draft202012Validator
        import csv
        import zipfile
        import xml.etree.ElementTree as ET
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='gridcraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace)
            try:
                self.assertTrue(hub.submit('/app new gridcraft artist'), hub.notice)
                session = hub.manager.sessions['artist']
                self.pump(hub, lambda: session.status == 'ready')
                self.assertTrue(hub.submit('/app schema gridcraft'), hub.notice)
                schemas = {}
                for tool in ('new_workbook', 'inspect_workbook', 'write_range', 'read_range', 'set_cell', 'get_cell', 'save_workbook'):
                    schema = session.adapter.catalogue(tool)['inputSchema']
                    Draft202012Validator.check_schema(schema)
                    schemas[tool] = Draft202012Validator(schema)
                self.assertFalse(schemas['save_workbook'].is_valid({}))
                self.assertFalse(schemas['read_range'].is_valid({'range': 'A1', 'sheet': 'Other'}))
                def call(tool, args, allow=True):
                    schemas[tool].validate(args)
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': args})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        result = json.loads(hub.responses['artist'])['result']
                        self.assertFalse(result.get('isError'), result)
                        return result
                for tool in ('execute_command', 'open_workbook', 'evaluate_formula', 'screenshot'):
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': {}})
                for tool, args in (
                    ('set_cell', {'cell': 'A1', 'input': '=WEBSERVICE(A2)'}),
                    ('read_range', {'range': 'A:A'}),
                    ('save_workbook', {'path': str(workspace.parent / 'outside.xlsx')}),
                ):
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': args})
                call('new_workbook', {})
                call('write_range', {'range': 'A1', 'values': [['Item', 'Count'], ['A', 4], ['B', 6]]})
                call('set_cell', {'cell': 'B4', 'input': '=SUM(B2:B3)'})
                call('read_range', {'range': 'A1:B4'})
                saved = workspace / 'workbook.xlsx'
                call('save_workbook', {'path': str(saved)}, False)
                self.assertFalse(saved.exists())
                call('save_workbook', {'path': str(saved)})
                with zipfile.ZipFile(saved) as archive:
                    sheet = ET.fromstring(archive.read('xl/worksheets/sheet1.xml'))
                    cell = next(c for c in sheet.iter() if c.tag.endswith('}c') and c.get('r') == 'B4')
                    formula = next(c.text for c in cell if c.tag.endswith('}f'))
                    self.assertTrue(formula.endswith('SUM(B2:B3)'))
                exported = workspace / 'workbook.csv'
                call('save_workbook', {'path': str(exported)})
                with exported.open(encoding='utf-8-sig', newline='') as file:
                    rows = list(csv.reader(file))
                self.assertEqual(rows[0], ['Item', 'Count'])
                self.assertEqual(float(rows[3][1]), 10.0)
            finally:
                hub.close()

    def test_wordcraft_text_edit_save_export_and_fresh_reopen(self):
        import zipfile
        import xml.etree.ElementTree as ET
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='wordcraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace)
            try:
                def connect():
                    self.assertTrue(hub.submit('/app new wordcraft artist'), hub.notice)
                    current = hub.manager.sessions['artist']
                    self.pump(hub, lambda: current.status == 'ready')
                    return current
                session = connect()
                def call(tool, args, allow=True):
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': args})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        result = json.loads(hub.responses['artist'])['result']
                        self.assertFalse(result.get('isError'), result)
                        return result
                for tool in ('execute', 'batch', 'click', 'ui_inspect'):
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': {}})
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('stage', {'tool': 'save_document', 'arguments': {'path': str(workspace.parent / 'outside.docx')}})
                call('new_document', {'template': 'blank'})
                call('type_text', {'text': 'COFAI-WORD-ORIGINAL\nA reviewed document.', 'paragraphs': True})
                call('select_text', {'text': 'COFAI-WORD-ORIGINAL', 'occurrence': 1})
                call('type_text', {'text': 'COFAI-WORD-EDITED'})
                saved = workspace / 'document.docx'
                call('save_document', {'path': str(saved)}, False)
                self.assertFalse(saved.exists())
                call('save_document', {'path': str(saved)})
                with zipfile.ZipFile(saved) as archive:
                    document = ET.fromstring(archive.read('word/document.xml'))
                    text = ''.join(document.itertext())
                self.assertIn('COFAI-WORD-EDITED', text)
                self.assertNotIn('COFAI-WORD-ORIGINAL', text)
                self.assertTrue(hub.submit('/agent close artist'), hub.notice)
                session = connect()
                call('open_document', {'path': str(saved)})
                self.assertIn('COFAI-WORD-EDITED', json.dumps(call('get_text', {})))
                pdf, png = workspace / 'document.pdf', workspace / 'page.png'
                call('save_document', {'path': str(pdf)})
                self.assertEqual(pdf.read_bytes()[:5], b'%PDF-')
                call('save_document', {'path': str(png)})
                previews = list(workspace.glob('*.png'))
                self.assertTrue(previews)
                for preview in previews:
                    self.assertEqual(preview.read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
            finally:
                hub.close()

    def test_soundcraft_helper_review_and_scoped_commands(self):
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='soundcraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace)
            try:
                self.assertTrue(hub.submit('/app new soundcraft artist'), hub.notice)
                session = hub.manager.sessions['artist']
                self.pump(hub, lambda: session.status == 'ready')
                self.assertTrue(hub.submit('/app tools'), hub.notice)
                self.assertTrue(hub.submit('/app describe bounce_mix'), hub.notice)
                description = session.adapter.catalogue('execute')
                schema = description['inputSchema']
                self.assertEqual(set(schema['properties']['command']['enum']),
                                 {'edit.select', 'mix.volume', 'mix.pan', 'edit.undo', 'edit.redo'})
                self.assertFalse(schema['additionalProperties'])
                self.assertIn('requires review', description['description'])
                self.assertIn('allOf', schema)
                for command in ('transport.record', 'mix.instrument', 'session.open'):
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': 'execute', 'arguments': {'command': command}})
                task = json.dumps({'tool': 'new_session', 'arguments': {'name': 'Cof-Ai audio test', 'sample_rate': 48000}})
                self.assertTrue(hub.submit(task), hub.notice)
                self.review(hub, session, True)
                self.assertFalse(json.loads(hub.responses['artist'])['result'].get('isError'))
                saved = workspace / 'fixture.scraft'
                task = json.dumps({'tool': 'save_session', 'arguments': {'path': str(saved)}})
                self.assertTrue(hub.submit(task), hub.notice)
                self.review(hub, session, False)
                self.assertFalse(saved.exists())
                self.assertTrue(hub.submit(task), hub.notice)
                self.review(hub, session, True)
                self.assertGreater(saved.stat().st_size, 0)
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('stage', {'tool': 'save_session', 'arguments': {'path': str(workspace.parent / 'outside.scraft')}})
                self.assertTrue(hub.submit('/agent close artist'), hub.notice)
            finally:
                hub.close()

    def test_pdfcraft_image_pages_export_and_scope(self):
        import struct
        import zlib
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='pdfcraft-images-') as directory:
            workspace = Path(directory)
            def chunk(kind, data):
                return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
            png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 64, 48, 8, 2, 0, 0, 0))
            png += chunk(b'IDAT', zlib.compress((b'\0' + bytes([148, 226, 213]) * 64) * 48)) + chunk(b'IEND', b'')
            image = workspace / 'source image.png'
            image.write_bytes(png)
            exports = workspace / 'previews'
            exports.mkdir()
            hub = Hub(workspace)
            try:
                self.assertTrue(hub.submit('/app new pdfcraft artist'), hub.notice)
                session = hub.manager.sessions['artist']
                self.pump(hub, lambda: session.status == 'ready')
                def call(tool, arguments):
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': arguments})), hub.notice)
                    self.review(hub, session, True)
                    raw = hub.current_response['artist']
                    self.assertTrue(raw.startswith('{'), f'{tool}: no structured reply; {raw!r}; {hub.notice}')
                    result = json.loads(raw)['result']
                    self.assertFalse(result.get('isError'), result)
                    return result.get('structuredContent', result)
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('stage', {'tool': 'doc_create', 'arguments': {
                        'from': 'images', 'paths': [str(image), str(workspace.parent / 'outside.png')]}})
                created = call('doc_create', {'from': 'images', 'paths': [str(image), str(image)], 'dpi': 72})
                self.assertEqual(created['pages'], 2)
                doc = created['doc']
                saved = workspace / 'images.pdf'
                call('doc_save', {'doc': doc, 'path': str(saved)})
                self.assertTrue(hub.submit('/agent close artist'), hub.notice)
                self.assertTrue(hub.submit('/app new pdfcraft artist'), hub.notice)
                session = hub.manager.sessions['artist']
                self.pump(hub, lambda: session.status == 'ready')
                reopened = call('doc_open', {'path': str(saved)})
                self.assertEqual(reopened['pages'], 2)
                doc = reopened['doc']
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('stage', {'tool': 'doc_export_images', 'arguments': {
                        'doc': doc, 'folder': str(workspace.parent)}})
                call('doc_export_images', {'doc': doc, 'folder': str(exports), 'format': 'png', 'dpi': 72})
                previews = list(exports.glob('*.png'))
                self.assertEqual(len(previews), 2)
                for preview in previews:
                    header = preview.read_bytes()[:24]
                    self.assertEqual(header[:8], b'\x89PNG\r\n\x1a\n')
                    self.assertEqual(struct.unpack('>II', header[16:24]), (64, 48))
                self.assertEqual(image.read_bytes(), png)
            finally:
                hub.close()

    def test_pdfcraft_create_save_export_and_fresh_reopen(self):
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='pdfcraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace)
            try:
                def connect():
                    self.assertTrue(hub.submit('/app new pdfcraft artist'), hub.notice)
                    session = hub.manager.sessions['artist']
                    self.pump(hub, lambda: session.status == 'ready')
                    return session
                session = connect()
                def call(tool, arguments, allow=True):
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': arguments})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        raw = hub.current_response['artist']
                        self.assertTrue(raw.startswith('{'), f'{tool}: no structured reply; {raw!r}; {hub.notice}')
                        result = json.loads(raw)['result']
                        self.assertFalse(result.get('isError'), result)
                        return result.get('structuredContent', result)
                for tool in ('js_run', 'command_run', 'command_batch', 'sign_document', 'doc_print', 'action_run'):
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': {}})
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('stage', {'tool': 'doc_create', 'arguments': {
                        'from': 'images', 'paths': [str(workspace.parent / 'outside.png')]}})
                created = call('doc_create', {'from': 'text', 'text': 'COFAI-PDF-CHECK', 'name': 'Cof-Ai PDF'})
                doc = created['doc']
                destination = workspace / 'document.pdf'
                call('doc_save', {'doc': doc, 'path': str(destination)}, False)
                self.assertFalse(destination.exists())
                call('page_insert_blank', {'doc': doc, 'at': 2})
                call('page_add_text', {'doc': doc, 'page': 2, 'text': 'SECOND-PAGE-CHECK', 'at': [30, 40]})
                call('doc_save', {'doc': doc, 'path': str(destination)})
                self.assertEqual(destination.read_bytes()[:5], b'%PDF-')
                self.assertTrue(hub.submit('/agent close artist'), hub.notice)
                session = connect()
                reopened = call('doc_open', {'path': str(destination)})
                self.assertEqual(reopened['pages'], 2)
                exported = workspace / 'readback.txt'
                call('doc_export_text', {'doc': reopened['doc'], 'path': str(exported)})
                text = exported.read_text(encoding='utf-8')
                self.assertIn('COFAI-PDF-CHECK', text)
                self.assertIn('SECOND-PAGE-CHECK', text)
            finally:
                hub.close()

    def test_vectorcraft_reviewed_drawing_and_export(self):
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='vectorcraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace)
            try:
                self.assertTrue(hub.submit('/app new vectorcraft artist'), hub.notice)
                session = hub.manager.sessions['artist']
                self.pump(hub, lambda: session.status == 'ready')
                def call(tool, arguments, allow=True):
                    self.assertTrue(hub.submit(json.dumps({'tool': tool, 'arguments': arguments})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        self.assertFalse(json.loads(hub.responses['artist'])['result'].get('isError'))
                for tool in ('command_run', 'command_batch', 'ui_screenshot', 'pointer_gesture'):
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': tool, 'arguments': {}})
                call('draw_shape', {'shape': 'rectangle', 'x': 20, 'y': 20, 'width': 100, 'height': 80,
                                    'fill': '#94e2d5', 'stroke': 'none', 'name': 'Cof-Ai rectangle'})
                destination = workspace / 'drawing.vectorcraft'
                call('save_file', {'path': str(destination)}, False)
                self.assertFalse(destination.exists())
                call('save_file', {'path': str(destination)})
                self.assertGreater(destination.stat().st_size, 0)
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('stage', {'tool': 'export', 'arguments': {'path': str(workspace.parent / 'escape.png')}})
                call('export', {'path': str(workspace / 'preview.png'), 'format': 'png', 'scale': 1})
                self.assertEqual((workspace / 'preview.png').read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
            finally:
                hub.close()

    def test_filmcraft_reviewed_creation_export_and_scope(self):
        from jsonschema import Draft202012Validator
        from companion_cli.hub.transport import RemoteRpcError
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='filmcraft-hub-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace, command_backend_executable=root / '.tools/cofai-rust-target/release/cofai-command-core.exe')
            try:
                self.assertTrue(hub.submit('/app new filmcraft artist'), hub.notice)
                session = hub.manager.sessions['artist']
                self.pump(hub, lambda: session.status == 'ready')
                self.assertTrue(hub.submit('/app schema filmcraft'))
                schema = session.adapter.catalogue('command_run')['inputSchema']
                Draft202012Validator.check_schema(schema)
                validator = Draft202012Validator(schema)
                for invalid in (
                    {'id': 'file.open', 'params': {'path': str(workspace / 'project.fcproj')}},
                    {'id': 'file.newSequence', 'params': {'name': 'missing dimensions'}},
                    {'id': 'file.exportMedia', 'params': {'path': str(workspace / 'frame.png'), 'format': 'png', 'wait': False, 'audio': False}},
                    {'id': 'file.newColorMatte', 'params': {'color': 'red', 'seconds': 1}},
                    {'id': 'file.newProject', 'params': {'name': 'hello', 'script': 'unsupported'}},
                ):
                    self.assertFalse(validator.is_valid(invalid), invalid)
                def call(identifier, params, allow=True):
                    validator.validate({'id': identifier, 'params': params})
                    self.assertTrue(hub.submit(json.dumps({'tool': 'command_run', 'arguments': {'id': identifier, 'params': params}})), hub.notice)
                    self.review(hub, session, allow)
                    if allow:
                        result = json.loads(hub.responses['artist'])['result']
                        self.assertFalse(result.get('isError'), result)
                for arguments in [
                    {'id': 'file.open', 'params': {'path': str(workspace / 'untrusted.fcproj')}},
                    {'id': 'file.saveAs', 'params': {'path': str(workspace.parent / 'outside.fcproj')}},
                ]:
                    with self.assertRaises(RemoteRpcError):
                        session.adapter.backend.request('stage', {'tool': 'command_run', 'arguments': arguments})
                call('file.newProject', {'name': 'Cof-Ai test'})
                call('file.newSequence', {'name': 'test', 'width': 64, 'height': 64, 'fps': 24, 'video': 1, 'audio': 0})
                call('file.newColorMatte', {'color': '#94e2d5', 'seconds': 1})
                self.assertTrue(hub.submit('{"tool":"doc_inspect","arguments":{}}'))
                self.review(hub, session, True)
                content = json.loads(hub.responses['artist'])['result']['content']
                state = json.loads(next(c['text'] for c in content if c['type'] == 'text'))
                matte = next(c['item'] for c in state['project']['root']['children'] if c['type'] == 'Synthetic')
                call('source.open', {'item': matte})
                call('source.insert', {'matchSequence': False})
                project = workspace / 'fixture.fcproj'
                call('file.saveAs', {'path': str(project)}, allow=False)
                self.assertFalse(project.exists())
                call('file.saveAs', {'path': str(project)})
                self.assertGreater(project.stat().st_size, 0)
                call('file.exportMedia', {'path': str(workspace / 'frame.png'), 'format': 'png', 'wait': True, 'audio': False})
                images = list(workspace.rglob('*.png'))
                self.assertTrue(images, 'No exported PNG files')
                for image in images:
                    data = image.read_bytes()
                    self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
                    self.assertEqual(data[16:24], (64).to_bytes(4, 'big') * 2)
                audit = session.adapter.backend.request('audit', {})['events']
                self.assertTrue(any(e['status'] == 'denied' for e in audit))
                sent = next(e['id'] for e in audit if e['status'] == 'sent')
                with self.assertRaises(RemoteRpcError):
                    session.adapter.backend.request('run', {'id': sent})
            finally:
                hub.close()

    def test_live_creation_fixture_requests_with_real_review_and_artifacts(self):
        import importlib.util
        root = Path(__file__).resolve().parents[2]
        spec = importlib.util.spec_from_file_location('caffie_creation_check', root / 'scripts/caffie_creation_check.py')
        creation = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(creation)
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='live-creation-fixture-') as directory:
            workspace = Path(directory)
            hub = Hub(workspace, command_backend_executable=root / '.tools/cofai-rust-target/release/cofai-command-core.exe')
            try:
                self.assertTrue(hub.submit('/app new photocraft artist'), hub.notice)
                session = hub.manager.sessions['artist']
                self.pump(hub, lambda: session.status == 'ready')
                for tool, arguments in creation.requests(workspace).items():
                    payload = json.dumps({'tool': tool, 'arguments': arguments})
                    self.assertEqual(creation.validate(payload, workspace), tool)
                    self.assertTrue(hub.submit(payload), hub.notice)
                    self.review(hub, session, True)
                    self.assertNotIn('"isError": true', hub.responses['artist'])
                artifacts = creation.verify_artifacts(workspace)
                self.assertEqual(artifacts['image.png']['dimensions'], [64, 64])
            finally:
                hub.close()

    def pump(self, hub, predicate):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            hub.poll()
            if predicate():
                return
            time.sleep(.01)
        self.fail('Craft helper did not reach expected state: ' + hub.notice)

    def review(self, hub, session, allow):
        self.pump(hub, lambda: bool(session.approvals))
        identifier, request = next(iter(session.approvals.items()))
        handle = hub._request_handle(session.name, identifier, request)
        self.assertTrue(hub.submit('/request ' + handle), hub.notice)
        panel = hub._review_panel
        panel.key(hub, '\r')  # No default permission.
        self.assertIn(identifier, session.approvals)
        panel.key(hub, 'P', True)
        if not allow:
            panel.key(hub, 'P', True)
        panel.key(hub, '\r')
        # Worker readiness precedes UI consumption of its final event. Wait
        # until the terminal has consumed that event before inspecting text.
        self.pump(hub, lambda: session.status == 'ready' and session.name not in hub.tasks)

    def test_native_helper_delegation_review_and_recovery(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(dir=root / '.tools', prefix='craft-hub-test-') as directory:
            hub = Hub(Path(directory), command_backend_executable=root / '.tools/cofai-rust-target/release/cofai-command-core.exe')
            try:
                self.assertTrue(hub.submit('/app new photocraft artist'), hub.notice)
                session = hub.manager.sessions['artist']
                self.pump(hub, lambda: session.status == 'ready')
                self.assertTrue(hub.submit('/app tools'), hub.notice)
                self.assertTrue(hub.submit('/app describe doc_new'), hub.notice)
                self.assertTrue(hub.submit('{"tool":"@list","arguments":{}}'))
                self.pump(hub, lambda: session.status == 'ready')
                self.assertIn('doc_new', hub.responses['artist'])
                self.assertTrue(hub.submit('/tool add create artist 3 "Use exact native Craft JSON"'), hub.notice)
                task = json.dumps({'tool': 'doc_new', 'arguments': {'width': 32, 'height': 32, 'background': '#94e2d5'}})
                self.assertTrue(hub.submit('/tool call create ' + "'" + task + "'"), hub.notice)
                self.review(hub, session, True)
                self.pump(hub, lambda: not hub._tools.calls)
                target = Path(directory) / 'fixture.pcraft'
                save = json.dumps({'tool': 'doc_save', 'arguments': {'path': str(target)}})
                self.assertTrue(hub.submit(save), hub.notice)
                self.review(hub, session, False)
                self.assertFalse(target.exists())
                self.assertTrue(hub.submit('not JSON'))
                self.pump(hub, lambda: session.status == 'ready')
                self.assertFalse(target.exists())
                self.assertTrue(hub.submit('{"tool":"@describe","arguments":{"name":"not_a_tool"}}'))
                self.pump(hub, lambda: session.status == 'ready')
                # Rejected schema does not destroy the unsaved document.
                self.assertTrue(hub.submit(json.dumps({'tool': 'doc_new', 'arguments': {'width': 'invalid'}})))
                self.review(hub, session, True)
                self.assertIn('isError', hub.current_response['artist'])
                self.assertTrue(hub.submit(save), hub.notice)
                self.review(hub, session, True)
                self.assertGreater(target.stat().st_size, 0)
                self.assertTrue(hub.submit('/app audit'), hub.notice)
                self.assertFalse(hub.submit('/save-session artist'))
            finally:
                hub.close()
