"""Local onboarding state; all provider operations use the existing hub manager."""
from dataclasses import dataclass, field

from .providers import load_providers
from .session_store import validate_session_name


@dataclass
class AgentSetup:
    provider: str = ''
    name: str = ''
    stage: str = 'provider'
    context: str = ''
    session: object = None
    preset_template: str = ''
    caffie_tool_names: tuple = ()
    caffie_tool_bindings: dict = field(default_factory=dict)

    def show(self, hub):
        entries = {
            'provider': ['Choose a provider: ' + ', '.join(sorted(load_providers())),
                         'Type its name, or /setup provider PROVIDER [NAME].'],
            'context': ['Type custom context, or choose /setup template NAME.',
                        'Templates: ' + ', '.join(sorted(hub._role_templates())),
                        'Use /setup skip for no initial context.'],
            'review': [self.context or '(No initial context)',
                       'Review above, then /setup create. Change it with /setup context TEXT or /setup template NAME.',
                       'No provider started yet. Templates do not change permissions.'],
            'connecting': ['Connecting without sending a prompt. Model choices will appear when ready.'],
            'model': ['Choose /setup model MODEL_ID, or type the exact model ID.',
                      'Use /setup default to keep the current model; /models to inspect the provider list.'],
            'configuring': ['Waiting for the provider to confirm the model change.'],
            'work': ['Ready. Type your first task, or /setup start to send only the reviewed context.',
                     'The context and first task are sent together once, to this agent only.'],
        }[self.stage]
        if self.stage == 'provider' and self.preset_template:
            entries.insert(0, f'Template selected: {self.preset_template}. Choose a provider, then review the instructions.')
        if self.stage == 'review' and self.preset_template == 'caffie':
            entries.append('Caffie will receive registered agent tools and live native app helpers, with existing approval and call limits. API/ACP attach automatically; other CLIs need /tool bridge. Use /caffie tools to refresh later. No helper is called during setup.')
            from .caffie_tools import native_guide
            entries.append('Registered tools: ' + (', '.join(sorted(hub._tools.tools)) or '(none)'))
            entries.append('Native helper sessions: ' + (', '.join(name for name, session in hub.manager.sessions.items()
                           if native_guide(session.adapter) and session.status not in {'error', 'disconnected'}) or '(none)'))
        hub._show_list(f'New agent: {self.name or "choose provider"} / {self.stage}',
                       [*entries, '/setup cancel cancels setup; an already created session stays open.'])

    def handle(self, hub, text, command):
        from .terminal import safe_text
        if command is not None and command.name != 'setup':
            if command.name == 'workspace' and command.arguments:
                raise ValueError('Use /setup cancel before changing workspace')
            # Prevent bypassing context/model ordering in the guided session.
            if self.session is not None and hub.active() == self.name and command.name == 'image':
                raise ValueError('Finish guided setup and send its reviewed context before /image. Use /setup for the next step, or /setup cancel.')
            if self.session is not None and hub.active() == self.name and command.name in {'model', 'role', 'send-share'}:
                raise ValueError('Finish setup first: /setup model MODEL_ID, /setup default, or /setup cancel')
            return None
        args = command.arguments if command else ()
        if command:
            action = args[0].casefold() if args else 'show'
            value = ' '.join(args[1:])
            if action in {'cancel', 'show', 'skip', 'create', 'default'} and len(args) > 1:
                raise ValueError(f'/setup {action} takes no additional arguments')
        else:
            action = {'provider': 'provider', 'context': 'context', 'model': 'model', 'work': 'start'}.get(self.stage, 'show')
            value = text
        if action == 'cancel':
            hub._agent_setup = None
            hub.notice = 'Agent setup cancelled. Any created session remains open; no staged context sent.'
            return True
        if action == 'show':
            self.show(hub)
            return True
        if action == 'provider' and self.stage == 'provider':
            if command and len(args) not in (2, 3):
                raise ValueError('Use /setup provider PROVIDER [NAME]')
            provider = args[1] if command and len(args) >= 2 else value.strip()
            if provider.casefold() not in load_providers():
                raise ValueError('Provider not found. Use /providers or /provider add.')
            self.provider = provider.casefold()
            self.name = validate_session_name(args[2] if command and len(args) == 3 else (self.name or self.provider))
            if any(name.casefold() == self.name.casefold() for name in hub.names()):
                raise ValueError('Session name already exists; use /setup provider PROVIDER NAME')
            self.stage = 'context'
            if self.preset_template:
                from .commands import Command
                return self.handle(hub, '', Command('setup', ('template', self.preset_template)))
        elif action in {'context', 'template', 'skip'} and self.stage in {'context', 'review'}:
            if action == 'template':
                role = hub._role_templates().get(value.casefold())
                if not isinstance(role, dict):
                    raise ValueError('Unknown template; use /role templates')
                self.preset_template = value.casefold()
                value = '\n'.join(f'{field.title()}: {role[field]}' for field in
                                  ('title', 'mission', 'behavior', 'boundaries', 'instructions'))
            if action == 'skip':
                value = ''
            if len(value) > 16000 or safe_text(value) != value:
                raise ValueError('Context must be at most 16000 displayable characters')
            if not value.strip() and action != 'skip':
                raise ValueError('Enter context or use /setup skip')
            self.context = value
            self.stage = 'review'
        elif action == 'create' and self.stage == 'review':
            options = {}
            if self.preset_template == 'caffie':
                from .caffie_tools import available
                self.caffie_tool_names = tuple(available(hub, self.name))
                self.caffie_tool_bindings = {name: hub._tools.tools[name] for name in self.caffie_tool_names}
                if self.caffie_tool_names and load_providers()[self.provider].protocol == 'acp':
                    options['agent_tools'] = list(self.caffie_tool_names)
            hub.add(self.provider, self.name, **options)
            self.session = hub.manager.sessions[self.name]
            if self.preset_template == 'caffie':
                from .caffie_tools import remember
                remember(hub, self.name, 'ACP MCP bridge attached' if options else
                         'API function tools' if self.session.provider == 'api' else
                         'ACP session started without a Cof-Ai bridge because no helper tools were registered. '
                         'For automatic attachment, create helper sessions before creating a new Caffie session. '
                         'Adding grants later does not attach a bridge to this already-open session.'
                         if load_providers()[self.provider].protocol == 'acp' else
                         'Manual MCP connection required: /tool bridge ' + self.name)
                if options:
                    self.caffie_tool_names = ()  # Already bound; never undo a later explicit revocation.
            hub._new_agent_models[self.name] = self.session
            self.stage = 'connecting'
        elif action in {'model', 'default'} and self.stage == 'model':
            self.check_target(hub)
            if action == 'model':
                pending = hub.manager.set_model(self.name, value)
                self.stage = 'configuring' if pending else 'work'
                if not pending:
                    hub.lines[self.name].append('[Model selected locally for the next turn; provider acceptance is not yet verified]')
            else:
                if self.session.status != 'ready':
                    raise ValueError('Wait until this session is ready')
                self.stage = 'work'
        elif action == 'start' and self.stage == 'work':
            self.check_target(hub)
            if self.caffie_tool_names:
                from .caffie_tools import grant
                # Deferred grants belong to the reviewed tool registration,
                # not a replacement that reuses its name after removal.
                names = [name for name in self.caffie_tool_names
                         if name in hub._tools.tools
                         and self.caffie_tool_bindings.get(name) is hub._tools.tools[name]
                         and hub.manager.sessions.get(hub._tools.tools[name]['target']) is hub._tools.tools[name]['session']]
                grant(hub, self.name, names)
                self.caffie_tool_names = ()
                self.caffie_tool_bindings.clear()
            message = '\n\n'.join(part for part in (self.context, value) if part.strip())
            if not message:
                raise ValueError('Type your first task')
            hub._agent_setup = None
            accepted = hub.submit('/' + message if message.startswith('/') else message)
            if not accepted:
                hub._agent_setup = self
            elif self.preset_template == 'caffie':
                from .caffie_preferences import save
                try:
                    save(self.provider)
                    hub.notice += ' Caffie provider remembered for next time.'
                except Exception:
                    # The prompt was already accepted. A local preference write
                    # failure must never turn it into a failed/retryable send.
                    hub.notice += ' Task sent, but Caffie provider could not be saved.'
            return accepted
        else:
            raise ValueError(f'Not available during {self.stage}. Use /setup to see the next step.')
        self.show(hub)
        return True

    def check_target(self, hub):
        if hub.manager.sessions.get(self.name) is not self.session:
            raise ValueError('Setup session is no longer available; /setup cancel and start again')
        if hub.active() != self.name:
            raise ValueError(f'Select {self.name} before continuing setup')

    def event(self, hub, name, session, kind):
        if name != self.name or session is not self.session:
            return
        if kind in {'error', 'disconnected'}:
            hub.lines[name].append('[Setup interrupted] Provider unavailable. /setup cancel, diagnose, then create a new session.')
            return
        if kind in {'models', 'models_error'} and self.stage == 'connecting':
            self.stage = 'model'
        elif kind == 'model_changed' and self.stage == 'configuring':
            self.stage = 'work'
        elif kind == 'model_error' and self.stage == 'configuring':
            self.stage = 'model'
        else:
            return
        hub.lines[name].append(f'[Setup: {self.stage}] ' + ('Type your first task to send it with the reviewed context.'
                               if self.stage == 'work' else 'Use /setup model MODEL_ID or /setup default.'))
        if name == hub.active():
            hub.notice = f'Agent setup: {self.stage}. Use /setup for guidance.'
