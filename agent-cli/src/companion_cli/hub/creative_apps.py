"""Discover native creative apps and expose explicit local helper sessions."""
import os
import json
import shutil
from collections import deque
from pathlib import Path

from companion_cli.runtime_paths import resource_path
from .session_store import validate_session_name
from .creative_session import CreativeSession
from .craft_session import CraftSession

CRAFT_APPS = {'designcraft', 'photocraft', 'solidcraft', 'filmcraft', 'vectorcraft', 'pdfcraft', 'soundcraft', 'wordcraft', 'gridcraft', 'deckcraft', 'figcraft', 'lightcraft', 'cadcraft', 'effectcraft', 'materialcraft', 'texturecraft', 'craft-anything'}


def detect_apps():
    apps = {}
    found = shutil.which('blender')
    base = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Blender Foundation'
    candidates = sorted(base.glob('Blender */blender.exe'), reverse=True) if base.is_dir() else []
    if found or candidates:
        apps['blender'] = Path(found) if found else candidates[0]
    capcut = Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData/Local'))) / 'CapCut/Apps/CapCut.exe'
    if capcut.is_file():
        apps['capcut'] = capcut
    program_files = Path(os.environ.get('ProgramFiles', 'C:/Program Files'))
    for name in ('DesignCraft', 'MaterialCraft', 'SolidCraft', 'TextureCraft', 'WordCraft',
                 'CADCraft', 'DeckCraft', 'EffectCraft', 'FigCraft', 'FilmCraft', 'GridCraft',
                 'LightCraft', 'PdfCraft', 'PhotoCraft', 'SoundCraft', 'VectorCraft'):
        for directory in (program_files / name, program_files / 'ArtCraft' / name):
            executable = directory / (name.lower() + '-cli.exe')
            if executable.is_file():
                apps[name.lower()] = executable
                break
    craft_anything = program_files / 'Craft Anything/craft-anything-cli.exe'
    if craft_anything.is_file():
        apps['craft-anything'] = craft_anything
    return apps


def command(hub, args):
    apps = detect_apps()
    action = args[0].casefold() if args else 'help'
    if action in {'help', 'list'} and len(args) <= 1:
        hub._show_list('Creative applications', [
            *[f'{name} [{"helper supported" if name in CRAFT_APPS | {"blender"} else "detected only"}]: {path}'
              for name, path in apps.items()],
            '/app new APP NAME — ' + ', '.join(sorted(CRAFT_APPS | {'blender'})) + '; explicit approval',
            '/app schema blender — show declarative scene example',
            '/app task REQUEST.json — submit a scene/output request to the selected app helper',
            'Register the helper with /tool add, then grant it to parent models.',
            'Blender creates a new .blend and PNG. Existing projects are not modified.',
            '/app tools | /app describe TOOL | /app audit — selected Craft helper catalogue and decisions',
            'Other Craft CLIs are discovery-only; only the listed scoped helpers are connected.',
            'CapCut native project and UI automation support is under verification; detection alone is not control.'])
    elif action == 'schema' and args == ('schema', 'blender'):
        example = resource_path('scripts/creative/blender-scene-example.json')
        hub._show_list('Blender scene schema example', [example.read_text(encoding='utf-8'),
            'Tool input: {"scene": <the scene object above>, "output_dir": "NEW-DIRECTORY"}. No arbitrary Python is executed.'])
    elif action in ('tools', 'describe', 'audit') and len(args) == (2 if action == 'describe' else 1):
        session = hub.manager.sessions.get(hub.active())
        if session is None or not isinstance(session.adapter, CraftSession):
            raise ValueError('Select a connected Craft helper first')
        if session.busy or session.status != 'ready':
            raise ValueError('Wait until the Craft helper is ready before querying its catalogue or audit')
        result = (session.adapter.backend.request('audit', {}) if action == 'audit' else
                  session.adapter.catalogue(args[1] if action == 'describe' else None))
        hub._show_list('Craft ' + action, [json.dumps(result, ensure_ascii=False, indent=2)])
    elif action == 'schema' and len(args) == 2 and args[1].casefold() in CRAFT_APPS:
        if args[1].casefold() == 'craft-anything':
            hub._show_list('Craft Anything local image evidence', [
                'Each helper creates a separate .cofai-investigation-*.cany project inside the workspace.',
                'web_pixels_compare: before:{path:ABSOLUTE_PNG}, after:{path:ABSOLUTE_PNG}, tolerance:0..255.',
                'PNG files must be inside the workspace, at most 400 KiB each and 1..2048 pixels per side.',
                'Optional common_area compares the overlap; pixel differences do not measure visual quality.',
                'core_session_show/core_investigation_show/core_unknowns_show inspect the investigation.',
                'core_brief_write, core_plan_update, core_unknown_add and core_handoff_write organize it.',
                'Plans require based_on_revision from the current investigation. Use actual returned evidence IDs for findings.',
                'core_finding_record/core_evidence_show link findings to evidence; /app describe TOOL shows exact schemas.',
                'core_report_write requires absolute workspace .md path, format:"markdown", include_evidence:true.',
                'Every native call requires review. Files persist after closing; helper state is not resumable.',
                'No model image submission, web access, code execution, account or native approval tools are exposed.',
                'Restricted native mode and wrapper path checks are not an OS sandbox.'])
            return
        if args[1].casefold() == 'texturecraft':
            hub._show_list('TextureCraft painting and textured assets', [
                'project_new: built-in mesh, name (letters/digits/_/-), power-of-two resolution 128..1024.',
                'paint_stroke: 1..128 XY points in fixed viewport:[1280,800], color:#rrggbb and size:0.1..100.',
                'Optional hardness 0..100, roughness/metallic 0..1, height -1..1. Stroke counts do not prove changed pixels.',
                'command_run: layer.add.fill, layer.fill.set (baseColor), layer.add.paint, layer.select, edit.undo/redo.',
                'Use real returned layer IDs; every command has closed params. /app describe command_run shows them.',
                'project_save: relative .tcraft path. mesh_export: relative .glb path and format:"glb" (embedded textures).',
                'textures_export: relative dir, format:"png", size 128..1024 and explicit padding mode.',
                'Workspace-relative forward slashes only. Existing PNG destinations are checked; folders limited to 1024 entries.',
                'No imports, arbitrary commands, custom viewport or UI bridge. Every native call requires review.',
                'Native read/write roots are not an OS sandbox. Save/export before closing; compare actual map images.'])
            return
        if args[1].casefold() == 'materialcraft':
            hub._show_list('MaterialCraft procedural materials', [
                'graph_new requires name (letters/digits/_/-), template and power-of-two size 16..1024.',
                'node_add requires def and params; supports uniform, perlin_noise, blend, levels, normal, output.',
                'node_connect uses from/to IDs and optional port names; node_param uses id, param and value.',
                'library_list and session_inspect show native definitions and current state; native node semantics apply.',
                'package_save requires an explicit workspace-relative forward-slash .sbs/.mcraft path.',
                'outputs_export requires dir, format:"png", depth:8, pattern:"$(identifier)"; no custom filename pattern.',
                'Names/identifiers use letters, digits, underscore or hyphen; colors use #rrggbb.',
                'No arbitrary commands, project/bitmap imports or UI bridge. Every call requires review.',
                'Native read/write roots are configured, not an OS sandbox. Save/export before closing.',
                '/app describe TOOL gives the exact bounded schema. /image --list maps browses exported maps.'])
            return
        if args[1].casefold() == 'effectcraft':
            hub._show_list('EffectCraft motion creation', [
                'execute_command: comp.new, layer.newText, layer.newSolid, layer.newShape with restricted params.',
                'Compositions require width/height 1..4096 and duration 0.01..600 seconds; colors use #rrggbb.',
                'set_property/get_property: transform position, anchor, scale, rotation or opacity; layer required.',
                'set_property requires value; optional time 0..600 creates an animation key. No expressions.',
                'get_project/get_state/get_comp/get_layer inspect actual state; undo/redo accept steps 1..100.',
                'save_project: absolute workspace .ecproj path. render_frame: absolute .png path, max_side 1..4096, inline:false.',
                'open_project currently accepts only {"new":true}. Existing project imports remain unconnected.',
                'Every call requires review. Native read/write roots are configured; they are not an OS sandbox.',
                '/app describe TOOL shows exact schemas. Export two times and use /image --compare for visual review.'])
            return
        if args[1].casefold() == 'cadcraft':
            hub._show_list('CADCraft drawing creation', [
                'new_drawing: optional metric boolean. inspect_drawing: limit 1..1000, optional entities boolean.',
                'execute requires command and params; exact alternatives are in /app describe execute.',
                'line: points (2..256 XY pairs), optional closed; circle: center and positive radius.',
                'rectang: p1 and p2; text: at, text (1..4096 characters), positive height, optional rotation.',
                'Coordinates/rotation bounded to +/-1000000; radius/height at most 1000000.',
                'undo/redo: count 1..100. save: explicit absolute workspace .dxf/.svg/.png path.',
                'No scripts, command-line input, imported drawings or live UI. Every call requires review.',
                'Settings folder is disabled. Native file roots are not advertised; this is not an OS sandbox.'])
            return
        if args[1].casefold() == 'lightcraft':
            hub._show_list('LightCraft image editing', [
                'import: paths (1..8 absolute workspace PNG/JPEG files, <=32 MiB each), mode:"add".',
                'Up to 64 imported file references per helper; no folders, copy or move mode.',
                'set_develop: values object; light.exposure -5..5; light.contrast/highlights/shadows/whites/blacks -100..100.',
                'export: explicit absolute workspace path ending .png, format:"png", longEdge:1..4096.',
                'doc_inspect, list_controls, select_photos and get_develop are also available.',
                'Every native call requires review. No arbitrary commands, presets or external-library actions.',
                'Edits are in memory; export before closing. Native file roots are not advertised; this is not an OS sandbox.',
                'Recorded source paths are checked again before later calls. /app describe TOOL gives the restricted schema.'])
            return
        if args[1].casefold() == 'gridcraft':
            hub._show_list('GridCraft creation tools', [
                'new_workbook, inspect_workbook, write_range, read_range, set_cell, get_cell, save_workbook.',
                'A1 cells only, columns A..IV, rows 1..10000; at most 10000 cells per call.',
                'write_range requires one top-left cell and a 2-D values array; read_range requires a bounded range.',
                'Formula subset: arithmetic, cell references, SUM/AVERAGE/MIN/MAX/COUNT/ROUND/ABS and TRUE/FALSE.',
                'No quoted strings, sheet/external references, imported workbooks, arbitrary commands or live UI.',
                'save_workbook requires an absolute workspace path: xlsx/csv/tsv/json/pdf/html.',
                'Rust checks explicit paths; this native app does not advertise automation file roots.',
                'Every native call requires review. /app describe TOOL shows its native schema.'])
            return
        if args[1].casefold() == 'filmcraft':
            hub._show_list('FilmCraft creation commands', [
                'Input: {"tool":"command_run","arguments":{"id":"COMMAND","params":{...}}}',
                'Every command needs explicit review. Exact supported parameters:',
                'file.newProject: name',
                'file.newSequence: name, width (1..1920), height (1..1920), fps (1..60), video (1..8), audio (0..8)',
                'file.newColorMatte: color (#rrggbb), seconds (0.1..60)',
                'source.open: item (positive ID from doc_inspect); source.insert: matchSequence=false',
                'file.saveAs: path (absolute workspace .fcproj)',
                'file.exportMedia: path (absolute workspace .png), format="png", wait=true, audio=false',
                'doc_inspect, project_inspect, sequence_inspect: empty arguments. command_list: optional filter.',
                'Project opening, media import, arbitrary commands/batches and live UI are not connected yet.',
                'Use a disposable workspace. Existing output files can be overwritten after approval.'])
            return
        hub._show_list('Craft tool input', ([
            'SoundCraft execute allows only edit.select, mix.volume, mix.pan, edit.undo and edit.redo.',
            'Import returns a track ID; use edit.select with tracks:[ID] before volume/pan.',
            'No playback, recording, external plugins, batches or live UI are connected.'
        ] if args[1].casefold() == 'soundcraft' else []) + ['{"tool":"@list","arguments":{}} lists tool names.',
            '{"tool":"@describe","arguments":{"name":"TOOL"}} returns its native schema.',
            '{"tool":"TOOL","arguments":{...}} requests one native call with explicit review.',
            'Use native schemas; no shell commands. Files are scoped to the selected workspace.',
            'Tools can edit/overwrite files inside that workspace. Review paths and parameters.'])
    elif action == 'new' and len(args) == 3 and args[1].casefold() in {'blender'} | CRAFT_APPS:
        if hub._agent_setup is not None:
            raise ValueError('Finish or cancel guided model setup before creating an app helper')
        app = args[1].casefold()
        executable = apps.get(app)
        if executable is None:
            raise ValueError('Application executable not found')
        name = validate_session_name(args[2])
        if any(existing.casefold() == name.casefold() for existing in hub.names()):
            raise ValueError('Session name already exists')
        script = resource_path('scripts/creative/blender_bridge.py')
        if app == 'blender' and not script.is_file():
            raise ValueError('Blender bridge script is missing')
        previous = hub.active()
        factory = (lambda: CreativeSession(hub._command_backend_executable, hub.workspace, executable, script)) if app == 'blender' else (
            lambda: CraftSession(hub._command_backend_executable, hub.workspace, executable, app))
        hub.manager.add(name, factory, provider='kiro')
        hub.lines[name] = deque([f'[{app} application helper: native calls require explicit review. No model account used.]'], maxlen=2000)
        hub.responses[name] = ''
        hub.current_response[name] = ''
        hub.scroll[name] = 0
        hub.session_providers[name] = app + '-app'
        hub.session_transports[name] = 'rust command runner' if app == 'blender' else 'rust native MCP'
        hub._drafts[previous] = hub.draft
        hub.selected = hub.names().index(name)
        hub.draft = ''
        hub.notice = f'{app} helper created. /app schema {app} shows inputs; /app task submits a request.'
    elif action == 'task' and len(args) == 2:
        name = hub.active()
        if name is None or not isinstance(hub.manager.sessions[name].adapter, (CreativeSession, CraftSession)):
            raise ValueError('Select an application helper first')
        path = Path(args[1]).expanduser()
        if not path.is_absolute():
            path = hub.workspace / path
        with path.open('rb') as file:
            raw = file.read(16001)
        if len(raw) > 16000:
            raise ValueError('Application task exceeds 16000 bytes')
        request = json.loads(raw.decode('utf-8-sig'))
        fields = {'tool', 'arguments'} if isinstance(hub.manager.sessions[name].adapter, CraftSession) else {'scene', 'output_dir'}
        if not isinstance(request, dict) or set(request) != fields:
            raise ValueError('Application task has incorrect fields; use /app schema APP')
        if not hub.submit(json.dumps(request, ensure_ascii=False)):
            raise ValueError(hub.notice)
    else:
        raise ValueError('Use /app for supported application commands')
