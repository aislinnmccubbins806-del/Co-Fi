"""Trusted Blender 4.2+ bridge for bounded declarative scenes, never arbitrary code.

Called by the reviewed Rust command proposal:
  blender ... --python blender_bridge.py -- INPUT_JSON NEW_OUTPUT_DIR SHA256
The current directory is the selected workspace. Existing output directories
are refused, and failure leaves any partial output for explicit inspection.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import sys

MAX_SCENE_BYTES = 128 * 1024


def plain_path(value):
    """Compare Rust canonical Win32 verbatim paths with Python's cwd spelling."""
    value = str(value)
    if os.name == 'nt':
        if value.startswith('\\\\?\\UNC\\'):
            value = '\\\\' + value[8:]
        elif value.startswith('\\\\?\\'):
            value = value[4:]
    return Path(value)


def fields(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError('Invalid creative scene fields')


def number(value, low, high):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def vector(value, count, low, high):
    return isinstance(value, list) and len(value) == count and all(number(n, low, high) for n in value)


def validate_scene(scene):
    fields(scene, ('version', 'objects', 'camera', 'lights', 'render'))
    if type(scene['version']) is not int or scene['version'] != 1:
        raise ValueError('Unsupported creative scene version')
    if not isinstance(scene['objects'], list) or not 1 <= len(scene['objects']) <= 100:
        raise ValueError('Scene requires 1 to 100 objects')
    if not isinstance(scene['lights'], list) or not 1 <= len(scene['lights']) <= 16:
        raise ValueError('Scene requires 1 to 16 lights')
    names = set()

    def unique_name(name):
        if (not isinstance(name, str) or not name.strip() or len(name.encode('utf-8')) > 80
                or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in name)
                or name.startswith('__cofai_') or name in names):
            raise ValueError('Object and light names must be unique and bounded')
        names.add(name)

    for item in scene['objects']:
        fields(item, ('name', 'primitive', 'location', 'rotation', 'scale', 'color'))
        unique_name(item['name'])
        if item['primitive'] not in ('cube', 'uv_sphere', 'cylinder', 'plane'):
            raise ValueError('Unsupported creative primitive')
        if (not vector(item['location'], 3, -10000, 10000) or not vector(item['rotation'], 3, -100, 100)
                or not vector(item['scale'], 3, .001, 1000) or not vector(item['color'], 4, 0, 1)):
            raise ValueError('Object transform or color exceeds supported bounds')
    for item in scene['lights']:
        fields(item, ('name', 'kind', 'location', 'rotation', 'energy', 'color', 'size'))
        unique_name(item['name'])
        if (item['kind'] not in ('area', 'point', 'sun')
                or not vector(item['location'], 3, -10000, 10000) or not vector(item['rotation'], 3, -100, 100)
                or not vector(item['color'], 3, 0, 1) or not number(item['energy'], 0, 100000)
                or not number(item['size'], .001, 1000)):
            raise ValueError('Light exceeds supported bounds')
    camera = scene['camera']
    fields(camera, ('location', 'look_at', 'lens'))
    if (not vector(camera['location'], 3, -10000, 10000) or not vector(camera['look_at'], 3, -10000, 10000)
            or not number(camera['lens'], 1, 250)
            or sum((a-b)**2 for a, b in zip(camera['location'], camera['look_at'])) < .000001):
        raise ValueError('Camera exceeds supported bounds or points at itself')
    render = scene['render']
    fields(render, ('width', 'height', 'samples', 'transparent'))
    if (type(render['width']) is not int or not 64 <= render['width'] <= 2048
            or type(render['height']) is not int or not 64 <= render['height'] <= 2048
            or type(render['samples']) is not int or not 1 <= render['samples'] <= 128
            or type(render['transparent']) is not bool):
        raise ValueError('Render settings exceed supported bounds')
    return scene


def safe_component(value):
    if (not value or len(value.encode('utf-8')) > 120 or value.endswith(('.', ' '))
            or any(ord(c) < 32 or 127 <= ord(c) <= 159 or c in '<>:"/\\|?*' for c in value)):
        return False
    base = value.split('.')[0].lower()
    return (base not in ('con', 'prn', 'aux', 'nul')
            and not (len(base) == 4 and base[:3] in ('com', 'lpt') and base[3] in '123456789'))


def inside_without_links(root, path):
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Creative paths must be absolute without traversal')
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(root):
        raise ValueError('Creative files must remain inside the selected workspace')
    for current in (path, *path.parents):
        info = current.lstat()
        if current.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Creative paths cannot contain links or reparse points')
        if current.resolve(strict=True) == root:
            return resolved
        if not safe_component(current.name):
            raise ValueError('Creative path contains an unsupported component')
    raise ValueError('Creative path is outside the selected workspace')


def load_reviewed_scene(input_file, output_dir, expected_sha256, workspace):
    root = plain_path(workspace).resolve(strict=True)
    source, output = plain_path(input_file), plain_path(output_dir)
    source = inside_without_links(root, source)
    if not source.is_file() or source.suffix.lower() != '.json':
        raise ValueError('Creative scene input must be a JSON file')
    if (not output.is_absolute() or '..' in output.parts or not safe_component(output.name)
            or len(str(output)) > 4096):
        raise ValueError('Invalid creative output directory')
    parent = inside_without_links(root, output.parent)
    if not parent.is_dir():
        raise ValueError('Creative output parent must be a directory')
    output = parent / output.name
    if os.path.lexists(output):
        raise ValueError('Creative output directory already exists; choose a new destination')
    if len(expected_sha256) != 64 or any(c not in '0123456789abcdef' for c in expected_sha256):
        raise ValueError('Invalid reviewed scene digest')
    with source.open('rb') as stream:
        raw = stream.read(MAX_SCENE_BYTES + 1)
    if len(raw) > MAX_SCENE_BYTES:
        raise ValueError('Creative scene exceeds size limit')
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError('Scene changed after review; create and review a new plan')
    def invalid_constant(_):
        raise ValueError('Nonfinite JSON number is unsupported')
    scene = validate_scene(json.loads(raw.decode('utf-8'), parse_constant=invalid_constant))
    return scene, output


def create_scene(scene_spec, output):
    # Import Blender only after validation. This bridge is executed by Blender,
    # not a system Python wrapper trying to emulate the application.
    import bpy
    from mathutils import Vector
    if bpy.app.version < (4, 2, 0):
        raise ValueError('This creative bridge requires Blender 4.2 or newer')
    output.mkdir()  # Exclusive creation: never reuse/overwrite a prior output.
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    for item in scene_spec['objects']:
        options = {'location': item['location'], 'rotation': item['rotation']}
        if item['primitive'] == 'cube':
            bpy.ops.mesh.primitive_cube_add(size=2, **options)
        elif item['primitive'] == 'uv_sphere':
            bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=1, **options)
        elif item['primitive'] == 'cylinder':
            bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=1, depth=2, **options)
        else:
            bpy.ops.mesh.primitive_plane_add(size=2, **options)
        obj = bpy.context.object
        obj.name, obj.scale = item['name'], item['scale']
        material = bpy.data.materials.new(item['name'] + ' material')
        material.diffuse_color = tuple(item['color'])
        material.use_nodes = True
        principled = material.node_tree.nodes.get('Principled BSDF')
        principled.inputs['Base Color'].default_value = tuple(item['color'])
        principled.inputs['Alpha'].default_value = item['color'][3]
        principled.inputs['Roughness'].default_value = .45
        obj.data.materials.append(material)
    camera_spec = scene_spec['camera']
    camera_data = bpy.data.cameras.new('__cofai_camera__')
    camera = bpy.data.objects.new('__cofai_camera__', camera_data)
    bpy.context.collection.objects.link(camera)
    camera.location = camera_spec['location']
    camera.rotation_euler = (Vector(camera_spec['look_at']) - camera.location).to_track_quat('-Z', 'Y').to_euler()
    camera_data.lens = camera_spec['lens']
    bpy.context.scene.camera = camera
    for item in scene_spec['lights']:
        data = bpy.data.lights.new(item['name'], type=item['kind'].upper())
        data.energy, data.color = item['energy'], item['color']
        if item['kind'] == 'area':
            data.size = item['size']
        elif item['kind'] == 'point':
            data.shadow_soft_size = item['size']
        light = bpy.data.objects.new(item['name'], data)
        bpy.context.collection.objects.link(light)
        light.location, light.rotation_euler = item['location'], item['rotation']
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = scene_spec['render']['samples']
    scene.cycles.use_denoising = False
    scene.render.threads_mode = 'FIXED'
    scene.render.threads = min(4, os.cpu_count() or 1)
    scene.render.resolution_x = scene_spec['render']['width']
    scene.render.resolution_y = scene_spec['render']['height']
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = scene_spec['render']['transparent']
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('__cofai_world__')
    scene.world.use_nodes = True
    background = scene.world.node_tree.nodes.get('Background')
    background.inputs['Color'].default_value = (.08, .08, .08, 1)
    background.inputs['Strength'].default_value = .25
    blend, render = output / 'scene.blend', output / 'render.png'
    scene.render.filepath = str(render)
    if blend.exists() or render.exists():
        raise ValueError('Output appeared after directory creation; refusing overwrite')
    result = bpy.ops.wm.save_as_mainfile(filepath=str(blend), check_existing=False, compress=False)
    if result != {'FINISHED'}:
        raise RuntimeError('Blender did not confirm scene saving')
    result = bpy.ops.render.render(write_still=True)
    if result != {'FINISHED'}:
        raise RuntimeError('Blender did not confirm rendering')
    with blend.open('rb') as stream:
        if stream.read(7) != b'BLENDER':
            raise RuntimeError('Saved Blender artifact has an unexpected header')
    with render.open('rb') as stream:
        if stream.read(8) != b'\x89PNG\r\n\x1a\n':
            raise RuntimeError('Rendered artifact is not a PNG')
    report = {'version': 1, 'app': 'blender', 'app_version': bpy.app.version_string,
              'status': 'created', 'blend': str(blend), 'render': str(render),
              'object_count': len(scene_spec['objects']), 'width': scene_spec['render']['width'],
              'height': scene_spec['render']['height']}
    with (output / 'manifest.json').open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    return report


def main(argv=None):
    if argv is None:
        argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
    if len(argv) != 3:
        raise ValueError('Expected input JSON, new output directory and reviewed SHA256')
    scene, output = load_reviewed_scene(*argv, Path.cwd())
    report = create_scene(scene, output)
    print('COFAI_CREATIVE_RESULT ' + json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('COFAI_CREATIVE_ERROR ' + str(error), file=sys.stderr, flush=True)
        raise
