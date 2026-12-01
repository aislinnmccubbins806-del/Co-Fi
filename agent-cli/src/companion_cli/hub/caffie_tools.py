"""Caffie's live tool inventory. Execution and authority remain in the Rust tool core."""
import hashlib
import json

from .craft_session import CraftSession
from .creative_session import CreativeSession


def native_guide(adapter):
    if isinstance(adapter, CraftSession):
        return ('Native helper ' + adapter.app + '. Pass a JSON string as input: '
                '{"tool":"@list","arguments":{}} to discover tools, then '
                '{"tool":"@describe","arguments":{"name":"TOOL"}} for the exact schema. '
                'Call {"tool":"TOOL","arguments":{...}} only using that schema. '
                'Actions require human review. YouTube uploads are private; publishing needs separate approval. '
                'A ready helper does not prove account authentication.')
    if isinstance(adapter, CreativeSession):
        return ('Blender: input is a JSON string {"scene":SCENE,"output_dir":"NEW-DIRECTORY"}. '
                'Use scripts/creative/blender-scene-example.json and scripts/creative/README.md '
                'for the declarative schema; ask the user for /app schema blender if file reading is unavailable. '
                'No arbitrary Python. Creation needs human approval and produces a .blend and PNG.')
    return ''


def available(hub, parent):
    """Register live native helpers, never detected-only apps or arbitrary model sessions."""
    controller = hub._tools
    for name, session in list(hub.manager.sessions.items()):
        if name == parent or session.status in {'disconnected', 'error'}:
            continue
        guide = native_guide(session.adapter)
        if not guide or any(t['session'] is session for t in controller.tools.values()):
            continue
        tool = 'caffie_app_' + hashlib.sha256(name.encode()).hexdigest()[:16]
        if tool in controller.tools:
            raise ValueError('Caffie helper name collision; remove the stale tool first')
        controller.command('tool', ('add', tool, name, '20', guide))
    names = sorted(name for name, tool in controller.tools.items()
                   if tool['target'] != parent and hub.manager.sessions.get(tool['target']) is tool['session']
                   and tool['session'].status not in {'disconnected', 'error'})
    if len(names) > 32:
        raise ValueError('Caffie supports at most 32 connected tools; remove unused registrations first')
    return names


def remember(hub, name, delivery):
    if not hasattr(hub._tools, 'caffie_sessions'):
        hub._tools.caffie_sessions = {}
    hub._tools.caffie_sessions[name] = (hub.manager.sessions[name], delivery)


def grant(hub, name, names):
    for tool in names:
        hub._tools.command('tool', ('grant', name, tool))


def guide(hub, name):
    entry = getattr(hub._tools, 'caffie_sessions', {}).get(name)
    if not entry or hub.manager.sessions.get(name) is not entry[0]:
        return ''
    controller = hub._tools
    token = controller.identity(name)
    rows = []
    for tool_name in sorted(controller.grants.get(token, set())):
        tool = controller.tools.get(tool_name)
        if not tool or hub.manager.sessions.get(tool['target']) is not tool['session']:
            continue
        rows.append({'tool': tool_name, 'target': tool['target'], 'status': tool['session'].status,
                     'call_limit': tool['limit'], 'instructions': tool['instructions'],
                     'native_usage': native_guide(tool['session'].adapter)})
    return ('Cof-Ai live tool guide (configuration snapshot, not proof of successful tool use).\n'
            'Delivery: ' + entry[1] + '\n'
            'Tool input and results are shared with the named helper; other session transcripts are not shared. '
            'Use only tools actually offered by your provider. Never execute Cof-Ai slash commands as shell commands. '
            'Do not invent results or bypass approval. Ask before paid model tests. '
            'A completed turn is not verified success. Revoked tools must not be called.\n'
            'This snapshot describes Cof-Ai delegated tools only, not all provider-native capabilities. '
            'A request not to use tools is an instruction, not evidence that a session is text-only.\n'
            'Configured grants: ' + json.dumps(rows, ensure_ascii=True) + '\n'
            'The following commands are verified by this installed Cof-Ai command handler. '
            'Give the relevant exact command directly; do not send users back to /help merely to rediscover it. '
            'All slash commands below belong in the Cof-Ai input prompt, not PowerShell or Git Bash.\n'
            'For visual review the user can select a Codex or image-capable ACP session and send /image "PATH.png" QUESTION. '
            'First check an exported preview locally with /image --inspect "result.png"; this checks header metadata only and sends nothing to a model. '
            'Find previews with /image --list "DIRECTORY": a bounded, nonrecursive local PNG/JPEG listing with header metadata or rejection reasons; it sends nothing. '
            'To compare reference and output, use /image --compare "reference.png" "result.png" -- QUESTION. '
            'Comparison accepts 2 to 4 images in path order, totaling at most 400 KiB. '
            'This explicitly sends a workspace PNG or JPEG to that provider; ACP requires advertised image input. '
            'Limits: 400 KiB, dimensions 1..4096. Export a smaller PNG or JPEG preview when needed. '
            'Image interpretation depends on the selected model. Native tool success or PNG header checks '
            'are not visual inspection. Images are not automatically attached after export or shared with other agents.\n'
            '/resume lists open and saved sessions; /resume Caffie selects or restores Caffie. '
            'On Windows, /verify start opens the reviewed verification host in a separate console directly; prefer this over asking the user to copy a command. '
            'It inherits the CLI permissions without elevation and does not queue, approve or retry checks. '
            '/verify host shows the manual PowerShell launch alternative. '
            '/verify request kiro-startup or /verify request codex-startup only queues a fixed startup check; /verify list finds request IDs/states and /verify status ID reads the result. '
            'The human must type RUN ID in the host before execution. This does not verify model access, grant account permissions or bypass a sandbox. '
            '/resume "AGENT NAME" handles names with spaces. /sessions also lists sessions. '
            '/save-session saves the selected provider reference and enables local logging. '
            'Completed supported provider turns remember their references automatically. '
            'For a disconnected session, /agent close "AGENT NAME" then /resume "AGENT NAME". '
            'Resume requires a saved reference and available provider history; API chat and native app helpers '
            'do not have remote conversation restoration. Resume is not verification of prior task success.\n'
            'User commands: /app list; /app new APP NAME (blender/designcraft/photocraft/solidcraft/filmcraft/vectorcraft/pdfcraft/soundcraft/wordcraft/gridcraft/deckcraft/figcraft/lightcraft/cadcraft/effectcraft/materialcraft/texturecraft/craft-anything); '
            'Craft Anything supports local bounded PNG pixel comparison, evidence-linked findings and reviewed Markdown reports in separate investigation projects. Use /app schema craft-anything. It does not grant web, code or account authority; pixel differences do not establish visual quality. '
            'GridCraft is creation-only: bounded A1 data/basic arithmetic and explicit workspace exports; no workbook imports or arbitrary commands. Use /app schema gridcraft for limits. '
            'FigCraft exposes dedicated design tools and scalar style properties; create_node path is SVG geometry, while file paths and document path selectors must stay inside the workspace. Use /app describe for the restricted schema. '
            'LightCraft supports in-memory workspace PNG/JPEG imports, bounded light controls and reviewed PNG exports; export before closing, and use /app schema lightcraft for restrictions. Native file roots are not advertised. '
            'CADCraft supports reviewed drawing creation with bounded line/circle/rectangle/text commands and DXF/SVG/PNG saves. Use /app schema cadcraft; scripts, imported drawings and live UI are not connected. '
            'EffectCraft supports compositions, text/solid/shape layers, transform animation and reviewed .ecproj/PNG output. Use /app schema effectcraft; scripts, expressions and existing project imports are not connected. '
            'TextureCraft supports built-in meshes, fixed-viewport painting, fill layers, project saves, PNG maps and embedded-texture GLB exports. Use /app schema texturecraft; stamp counts alone do not prove changed pixels. '
            'MaterialCraft supports procedural templates, six editable node types, material package saves and PNG map exports. Its paths are workspace-relative forward-slash paths; use /app schema materialcraft. Imports and UI bridges are not connected. '
            'WordCraft supports reviewed document creation, text selection/replacement, save/open and exports; use dedicated tools rather than generic commands. '
            'SoundCraft supports scoped audio import, selection, volume/pan, session save/open and mix export; no playback, recording, plugins or live UI. '
            '/app schema filmcraft documents its supported creation/PNG export commands; imports and project opening are not connected. '
            '/youtube setup; /youtube new NAME; /youtube status; /providers; /doctor; /requests; '
            '/tool list; /tool revoke PARENT TOOL; /caffie tools (refresh selected helper access). '
            'Account connection and permission changes remain user actions. '
            'Example: /app new photocraft image creates a helper session named image, not a document or workspace. '
            '/youtube new channel creates a YouTube helper named channel; /youtube setup explains account setup. '
            '/agent select Caffie selects the recipient before /caffie tools grants available helpers. '
            'For an ACP session without a bridge, create helpers before starting a new Caffie session for '
            'automatic attachment; refresh alone does not attach a missing bridge. '
            'Read shipped documentation in the Cof-Ai prompt with /manual creative-apps, /manual youtube, /manual agent-tools or /manual cli-reference; /manual lists topics. '
            'Detected-only apps are not callable. Additional helpers require explicit /caffie tools refresh.\n')


def refresh(hub, name):
    session = hub.manager.sessions.get(name)
    if session is None or session.status != 'ready' or session.busy:
        raise ValueError('Select a ready Caffie session before refreshing tools')
    names = available(hub, name)
    grant(hub, name, names)
    token = hub._tools.identity(name)
    delivery = ('API function tools' if session.provider == 'api' else
                'MCP bridge available; attachment and tool discovery must be confirmed in the provider' if token in hub._tools.bridge_tokens else
                'ACP session has no Cof-Ai bridge attached. Create helper sessions before a new Caffie session '
                'for automatic attachment; grants alone do not attach a bridge to this open session.' if session.provider == 'kiro' else
                'Manual MCP connection required: /tool bridge ' + name + '. Grants alone do not attach tools.')
    remember(hub, name, delivery)
    hub._show_list('Caffie tool access — included with your next message', [guide(hub, name)])
