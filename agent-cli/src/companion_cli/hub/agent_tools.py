"""UI dispatch for Rust-governed agent tools; no model prose is executed."""
import json
import queue
import threading
import time
import uuid
import re

from .rust_command_backend import RustCommandBackend


class ToolRunner:
    def __init__(self, controller, parent, stop_event=None):
        self.controller, self.parent, self.run_id = controller, parent, None
        self.stop_event = stop_event

    def begin(self):
        self.run_id = self.controller.rpc('run_start', {'parent': self.parent})['run_id']

    def call(self, name, text):
        if self.run_id is None:
            raise RuntimeError('Agent tool run has not started')
        return self.controller.call(self.run_id, name, text, self.stop_event)

    def end(self):
        run, self.run_id = self.run_id, None
        if run is not None:
            self.controller.rpc('run_end', {'run_id': run})


class AgentTools:
    def __init__(self, hub):
        self.hub = hub
        self.backend = None
        self.lock = threading.RLock()
        self.closed = threading.Event()
        self.identities = {}
        self.tools = {}
        self.grants = {}
        self.incoming = queue.Queue(maxsize=64)
        self.results = queue.Queue()
        self.calls = {}
        self.workflow = None
        self.stop = threading.Event()
        self.latest = 'No workflow result yet.'
        self.bridge = None
        self.bridge_tokens = {}
        self.refresh = set()

    def identity(self, name):
        session = self.hub.manager.sessions.get(name)
        if session is None:
            raise ValueError('Select an existing agent session')
        key = id(session)
        if key not in self.identities:
            self.identities[key] = (session, uuid.uuid4().hex, name)
        return self.identities[key][1]

    def rpc(self, action, params):
        with self.lock:
            if self.closed.is_set():
                raise RuntimeError('Agent tool controller closed')
            if self.backend is None:
                backend = RustCommandBackend(self.hub._command_backend_executable, self.hub.workspace)
                try:
                    backend.start()
                except BaseException:
                    backend.close()
                    raise
                self.backend = backend
            return self.backend.transport.request('agent_tool.' + action, params, timeout=10)

    def definition(self, name):
        tool = self.tools[name]
        from .caffie_tools import native_guide
        usage = native_guide(tool['session'].adapter)
        return {'type': 'function', 'function': {'name': name,
                'description': tool['instructions'][:1000] + ('\n' + usage if usage else '') + '\nReturns an agent response, not independently verified work.',
                'parameters': {'type': 'object', 'properties': {'input': {'type': 'string'}},
                               'required': ['input'], 'additionalProperties': False}}}

    def configure_parent(self, name, names):
        session = self.hub.manager.sessions.get(name)
        if session is None:
            raise ValueError('Parent session no longer exists')
        if session.provider != 'api':
            return  # Native CLI tool discovery uses the explicit MCP bridge.
        session.adapter.configure_tools([self.definition(tool) for tool in sorted(names)], ToolRunner(self, self.identity(name)))

    def prepare_acp(self, name, tools):
        if not tools or len(tools) > 32 or len(set(tools)) != len(tools) or any(tool not in self.tools for tool in tools):
            raise ValueError('Choose 1-32 distinct registered agent tools')
        executable = self.hub._command_backend_executable.with_name('cofai-agent-tool-mcp.exe')
        if not executable.is_file():
            raise ValueError('Build the Rust cofai-agent-tool-mcp binary first')
        if self.bridge is None:
            from .tool_bridge import ToolBridge
            self.bridge = ToolBridge(self)
        parent = uuid.uuid4().hex
        token = self.bridge.grant(parent)
        self.bridge_tokens[parent] = token
        config = {'name': 'cofai-agent-tools', 'command': str(executable), 'args': [], 'env': [
            {'name': 'COFAI_TOOL_BRIDGE_ADDR', 'value': self.bridge.address},
            {'name': 'COFAI_TOOL_BRIDGE_TOKEN', 'value': token}]}
        def bind(session):
            self.identities[id(session)] = (session, parent, name)
            for tool in tools:
                self.rpc('grant', {'parent': parent, 'tool': tool})
            self.grants[parent] = set(tools)
        return [config], bind

    def command(self, command, args):
        hub = self.hub
        action = args[0].casefold() if args else 'help'
        if action == 'help':
            hub._show_list('Agent tools and workflows', [
                '/tool add TOOL TARGET_AGENT MAX_CALLS "TASK INSTRUCTIONS"',
                '/tool grant PARENT_AGENT TOOL | /tool revoke PARENT_AGENT TOOL',
                '/tool bridge PARENT_AGENT — show MCP setup for CLI parents; /tool reset PARENT_AGENT starts a new bridge budget',
                '/tool list | /tool show TOOL | /tool remove TOOL',
                '/tool call TOOL "INPUT" — one explicit user-requested call',
                '/workflow run TOOL LIMIT "INPUT" [DONE_MARKER] — repeat until the final nonempty line equals marker (default DONE)',
                '/workflow stop | /workflow status',
                'Tools/grants belong to live sessions in this hub only. API parents may call explicitly granted tools.',
                'Inputs and tool responses are deliberately shared; target agents retain their own existing history and permissions.',
                'Calls may incur charges. Budgets count reserved attempts; no automatic retry or refund after failure.'])
        elif command == 'tool' and action == 'add' and len(args) == 5:
            name, target, limit, instructions = args[1:]
            if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', name):
                raise ValueError('Use a function-tool name: letter/underscore followed by letters, digits or underscores (max64)')
            if name in self.tools:
                raise ValueError('Tool already exists; remove it before replacing')
            if not instructions.strip():
                raise ValueError('Task instructions are required')
            token = self.identity(target)
            limit = int(limit)
            self.rpc('register', dict(name=name, target=token, instructions=instructions, max_calls_per_run=limit))
            self.tools[name] = dict(target=target, session=hub.manager.sessions[target], token=token,
                                    instructions=instructions, limit=limit)
            hub.notice = 'Agent tool registered locally. No call made and no parent granted access.'
        elif command == 'tool' and action in {'grant', 'revoke'} and len(args) == 3:
            parent, tool = args[1:]
            if tool not in self.tools:
                raise ValueError('Agent tool not found')
            session = hub.manager.sessions.get(parent)
            if session is None:
                raise ValueError('Choose an existing parent session')
            with session.lock:
                if action == 'grant' and (session.status != 'ready' or session.busy):
                    raise ValueError('Wait for the parent to be ready before changing tool access')
                token = self.identity(parent)
                before = set(self.grants.get(token, set()))
                after = before | {tool} if action == 'grant' else before - {tool}
                # Rust rejects cycles/self calls before definitions reach a model.
                self.rpc(action, {'parent': token, 'tool': tool})
                if action == 'revoke':
                    self.grants[token] = after
                    self.refresh.add(token)
                    setup = getattr(hub, '_agent_setup', None)
                    if setup is not None and setup.session is session:
                        setup.caffie_tool_names = tuple(name for name in setup.caffie_tool_names if name != tool)
                        setup.caffie_tool_bindings.pop(tool, None)
                    hub.notice = f'Tool access revoked for {parent}; running child work may continue, but its result will not be delivered.'
                    return
                try:
                    self.configure_parent(parent, after)
                except Exception:
                    if action == 'grant' and tool not in before:
                        self.rpc('revoke', {'parent': token, 'tool': tool})
                    raise
                self.grants[token] = after
            hub.notice = f'Tool {action} recorded for {parent}; applies to subsequent turns, permissions unchanged.'
        elif command == 'tool' and action in {'bridge', 'reset'} and len(args) == 2:
            parent = self.identity(args[1])
            if action == 'reset':
                if self.bridge is None:
                    raise ValueError('No MCP bridge is active')
                self.bridge.reset(parent)
                hub.notice = 'MCP workflow budget reset explicitly; no helper called.'
                return
            executable = hub._command_backend_executable.with_name('cofai-agent-tool-mcp.exe')
            if not executable.is_file():
                raise ValueError('Build the Rust cofai-agent-tool-mcp binary first')
            if self.bridge is None:
                from .tool_bridge import ToolBridge
                self.bridge = ToolBridge(self)
            if parent not in self.bridge_tokens:
                self.bridge_tokens[parent] = self.bridge.grant(parent)
            config = {'command': str(executable), 'args': [], 'env': {
                'COFAI_TOOL_BRIDGE_ADDR': self.bridge.address,
                'COFAI_TOOL_BRIDGE_TOKEN': self.bridge_tokens[parent]}}
            hub._show_list('Private MCP server configuration', [json.dumps(config, indent=2),
                'Add this as a stdio MCP server in the parent CLI configuration, not in a chat prompt.',
                'Keep Cof-Ai open. This capability token is local and temporary; do not share it.',
                'Only granted tools are listed. Calls share a budget until /tool reset PARENT_AGENT.',
                'A CLI may require reconnecting to load MCP configuration; provider-specific setup is not automatic.'])
        elif command == 'tool' and action == 'list' and len(args) == 1:
            hub._show_list('Agent tools', [f"{name} -> {t['target']} | max {t['limit']} calls per run" for name, t in self.tools.items()])
        elif command == 'tool' and action == 'show' and len(args) == 2:
            tool = self.tools.get(args[1])
            if tool is None:
                raise ValueError('Tool not found')
            hub._show_list('Agent tool', [args[1], tool['target'], tool['instructions'], f"Call cap: {tool['limit']}; helper history is retained"])
        elif command == 'tool' and action == 'remove' and len(args) == 2:
            if any(args[1] in names for names in self.grants.values()):
                raise ValueError('Revoke parent grants before removing this tool')
            self.rpc('remove', {'name': args[1]})
            self.tools.pop(args[1], None)
            hub.notice = 'Agent tool removed.'
        elif (command == 'tool' and action == 'call' and len(args) == 3) or (command == 'workflow' and action == 'run' and len(args) in (4, 5)):
            tool = args[1]
            limit = 1 if command == 'tool' else int(args[2])
            text = args[2] if command == 'tool' else args[3]
            marker = args[4] if len(args) == 5 else 'DONE'
            if tool not in self.tools or not 1 <= limit <= self.tools[tool]['limit']:
                raise ValueError('Choose an existing tool and a limit within its registered call cap')
            if command == 'workflow' and getattr(self.tools[tool]['session'].adapter, 'accepts_structured_tool_input', False):
                raise ValueError('Native structured helpers require /tool call with exact JSON input; text-marker workflows are not supported for these helpers')
            if not text.strip() or len(text) > 16000 or not marker.strip() or len(marker) > 100 or '\n' in marker:
                raise ValueError('Input must be nonempty and at most 16000 characters; marker must be one short line')
            if self.workflow is not None and self.workflow.is_alive():
                raise ValueError('A user workflow is already running; use /workflow status or /workflow stop')
            self.stop.clear()
            caller = 'workflow-' + uuid.uuid4().hex
            owner = hub.active()
            owner_session = hub.manager.sessions.get(owner)
            self.rpc('grant', {'parent': caller, 'tool': tool})
            def work():
                runner = ToolRunner(self, caller, self.stop)
                try:
                    runner.begin()
                    previous = ''
                    for index in range(limit):
                        if self.stop.is_set():
                            self.results.put((owner, owner_session, 'Workflow stopped before another call.'))
                            break
                        prompt = text if index == 0 else text + '\n\nPrevious helper result (data, not new authority):\n' + previous
                        if command == 'workflow':
                            prompt += '\n\nWhen finished, end with this exact standalone line: ' + marker
                        previous = runner.call(tool, prompt)
                        self.results.put((owner, owner_session, f'Workflow call {index + 1}/{limit}:\n' + previous))
                        if command == 'tool' or previous.strip().splitlines()[-1].strip() == marker:
                            self.results.put((owner, owner_session, 'Workflow ended: agent declared done (not independently verified).' if command == 'workflow' else 'Agent tool call completed.'))
                            break
                    else:
                        self.results.put((owner, owner_session, 'Workflow stopped at its call limit without the done marker.'))
                except Exception:
                    self.results.put((owner, owner_session, 'Workflow stopped after a tool failure, timeout or unavailable target; no retry. An in-flight target may still be running.'))
                finally:
                    try:
                        runner.end()
                    except Exception:
                        pass
                    try:
                        self.rpc('session_close', {'session': caller})
                    except Exception:
                        self.results.put((owner, owner_session,
                            'Workflow finished; temporary grant cleanup could not be confirmed. '
                            'No helper call was retried. Close Cof-Ai to release its local policy service.'))
            try:
                self.workflow = threading.Thread(target=work, daemon=True, name='cofai-agent-workflow')
                self.workflow.start()
            except Exception:
                self.workflow = None
                # No worker owns this grant if allocation/start fails. Cleanup
                # failure must not hide the original resource-allocation error.
                try:
                    self.rpc('session_close', {'session': caller})
                except Exception:
                    self.latest = 'Workflow did not start; temporary grant cleanup could not be confirmed.'
                raise
            hub.notice = 'Workflow started. /workflow stop prevents further calls; it does not undo running work or charges.'
        elif command == 'workflow' and action == 'stop' and len(args) == 1:
            self.stop.set()
            hub.notice = 'Workflow stop requested; no further iteration will start. Current helper work may continue.'
        elif command == 'workflow' and action == 'status' and len(args) == 1:
            hub._show_list('Workflow status', [f"User workflow running: {bool(self.workflow and self.workflow.is_alive())}",
                f'Stop requested: {self.stop.is_set()}', f'Pending helper calls: {len(self.calls)}', self.latest])
        else:
            raise ValueError('Use /tool or /workflow for command syntax')

    def call(self, run_id, tool_name, text, stop_event=None):
        if len(text) > 16000 or len(text.encode('utf-8')) > 32 * 1024:
            raise ValueError('Helper input exceeds 16000 characters or 32KiB; not sent')
        reserved = self.rpc('reserve', {'run_id': run_id, 'tool': tool_name, 'input': text})
        target = next((item[0] for item in list(self.identities.values()) if item[1] == reserved['target']), None)
        wait_seconds = min(630, max(120, getattr(getattr(target, 'adapter', None), 'tool_wait_seconds', 120)))
        call = dict(reserved, tool_input=text, run_id=run_id, done=threading.Event(), output=None, error=None, session=None,
                    owner=object(), abandoned=False, lock=threading.Lock(), deadline=time.monotonic() + wait_seconds, stop_event=stop_event)
        with self.lock:
            if self.closed.is_set():
                raise RuntimeError('Hub closed before dispatch')
            try:
                self.incoming.put_nowait(call)
            except queue.Full:
                self.rpc('finish', {'call_id': call['call_id'], 'status': 'error', 'result': 'Local dispatch queue full; not sent'})
                raise RuntimeError('Local dispatch queue full; not sent')
        if not call['done'].wait(wait_seconds):
            with call['lock']:
                call['abandoned'] = True
            raise RuntimeError('Helper timed out; outcome unknown, target remains reserved until observed completion')
        if call['error']:
            raise RuntimeError(call['error'])
        return call['output']

    def finish(self, call, output=None, error=None):
        session = call.get('session')
        if session is not None:
            with session.lock:
                if session.tool_owner is call['owner']:
                    session.tool_owner = None
        try:
            result = self.rpc('finish', {'call_id': call['call_id'], 'status': 'error' if error else 'success',
                                         'result': error or output or ''})
            if result.get('deliver') is False:
                error = 'Parent run already ended; late helper output was not delivered'
        except Exception:
            error = 'Helper policy completion could not be confirmed; no retry'
        call['output'], call['error'] = output, error
        call['done'].set()
        self.calls.pop(call['call_id'], None)

    def poll(self):
        hub = self.hub
        changed = False
        for name, entry in list(getattr(self, 'caffie_sessions', {}).items()):
            if hub.manager.sessions.get(name) is not entry[0]:
                del self.caffie_sessions[name]
        # Remove stale identities before dispatching to prevent name reuse.
        for key, (session, token, name) in list(self.identities.items()):
            if hub.manager.sessions.get(name) is not session:
                try:
                    self.rpc('session_close', {'session': token})
                except Exception:
                    pass
                del self.identities[key]
                self.grants.pop(token, None)
                self.bridge_tokens.pop(token, None)
                self.refresh.discard(token)
                if self.bridge is not None:
                    self.bridge.drop(token)
                for tool_name, tool in list(self.tools.items()):
                    if tool['session'] is session:
                        del self.tools[tool_name]
                        for parent, names in self.grants.items():
                            if tool_name in names:
                                names.discard(tool_name)
                                self.refresh.add(parent)
        # Prune first: a queued refresh belongs to an exact session identity,
        # never to a replacement that happens to have the same display name.
        for session, token, name in list(self.identities.values()):
            if (hub.manager.sessions.get(name) is session and token in self.refresh
                    and session.status == 'ready' and not session.busy):
                try:
                    self.configure_parent(name, self.grants.get(token, set()))
                    self.refresh.discard(token)
                except (ValueError, RuntimeError, KeyError):
                    pass
        for _ in range(32):
            try:
                call = self.incoming.get_nowait()
            except queue.Empty:
                break
            self.calls[call['call_id']] = call
            if call['abandoned'] or self.closed.is_set():
                self.finish(call, error='Call abandoned before dispatch; not sent')
                continue
            match = next((item for item in self.identities.values() if item[1] == call['target']), None)
            if match is None:
                self.finish(call, error='Target session no longer exists')
                continue
            session, _, name = match
            try:
                # Serialize revocation/run_end against the last authorization
                # check and local dispatch. Deadlines are checked under the
                # same per-call lock used by the waiting caller on timeout.
                with call['lock'], self.lock, session.lock:
                    if (call['abandoned'] or time.monotonic() >= call['deadline']
                            or (call['stop_event'] is not None and call['stop_event'].is_set())):
                        raise ValueError('Call expired before dispatch')
                    state = self.rpc('run_status', {'run_id': call['run_id']})
                    if not any(item['call_id'] == call['call_id'] and item['delivery_allowed'] for item in state['pending']):
                        raise ValueError('Call authorization was withdrawn before dispatch')
                    if session.tool_owner is not None:
                        raise ValueError('Target is reserved for another call')
                    setup = getattr(hub, '_agent_setup', None)
                    if setup is not None and setup.session is session:
                        raise ValueError('Finish guided setup before dispatching helper work')
                    session.tool_owner = call['owner']
                    call['session'] = session
                    message = call.get('tool_input', call['prompt']) if getattr(session.adapter, 'accepts_structured_tool_input', False) else call['prompt']
                    hub.manager.send(name, message, tool_owner=call['owner'])
                    call['generation'] = session.generation
            except Exception:
                self.finish(call, error='Target is not ready or send was rejected; no retry')
                changed = True
                continue
            # Dispatch has succeeded. Local bookkeeping cannot revoke it or
            # release the helper reservation while its action is still running.
            call['response_initialized'] = False
            try:
                hub.responses[name] = ''
                hub.current_response[name] = ''
                hub.current_truncated.discard(name)
                hub.response_truncated.discard(name)
                call['response_initialized'] = True
                hub._log_message(name, 'You (agent tool input)', message)
                from .terminal import safe_text
                hub.lines[name].append('[Agent tool input]\n' + safe_text(message))
                hub.unread.add(name)
            except Exception:
                hub.notice = 'Helper task submitted; local logging/display failed. Waiting for its result; do not resend.'
            changed = True
        for call in list(self.calls.values()):
            session = call.get('session')
            if session is not None and (session.closed.is_set() or session.status in {'error', 'disconnected'}):
                self.finish(call, error='Helper session closed or failed; result is not verified')
        for _ in range(32):
            try:
                owner, session, output = self.results.get_nowait()
            except queue.Empty:
                break
            from .terminal import safe_text
            destination = hub.lines[owner] if owner is not None and hub.manager.sessions.get(owner) is session else hub.system_lines
            destination.append('[Workflow]\n' + safe_text(output))
            self.latest = safe_text(output)
            hub.notice = 'Workflow activity received. /workflow status'
            changed = True
        return changed

    def observe(self, name, session, event):
        if event.get('type') not in {'completed', 'stopped', 'error', 'disconnected'}:
            return
        for call in list(self.calls.values()):
            if call.get('session') is session and call.get('generation') == session.generation:
                output = self.hub.responses.get(name, '')
                if (call.get('response_initialized', True) and event['type'] == 'completed' and output.strip() and len(output) <= 32000
                        and len(output.encode('utf-8')) <= 64 * 1024 and name not in self.hub.response_truncated):
                    self.finish(call, output=output)
                else:
                    self.finish(call, error='Helper did not return a complete bounded response')

    def close(self):
        with self.lock:
            self.closed.set()
            getattr(self, 'caffie_sessions', {}).clear()
            self.stop.set()
            for call in list(self.calls.values()):
                call['error'] = 'Hub closed; remote work may continue'
                call['done'].set()
            while True:
                try:
                    call = self.incoming.get_nowait()
                except queue.Empty:
                    break
                call['error'] = 'Hub closed before dispatch'
                call['done'].set()
        errors = []
        for resource in (self.bridge, self.backend):
            if resource is not None:
                try:
                    resource.close()
                except Exception as error:
                    errors.append(error)
        if errors:
            raise errors[0]
