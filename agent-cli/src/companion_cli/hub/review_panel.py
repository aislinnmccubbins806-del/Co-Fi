"""Explicit keyboard review bound to one session and one request object."""
import json


class ReviewPanel:
    def __init__(self, hub, name, identifier, request):
        self.name, self.identifier, self.request = name, identifier, request
        self.handle = hub._request_handle(name, identifier, request)
        self.index = -1  # Enter never accepts an unselected default.
        self.offset = 0
        self.page_step = 1
        self.answer = ''
        self.answers = {}
        self.question = 0
        self.typing = False

    def valid(self, hub):
        session = hub.manager.sessions.get(self.name)
        return (hub.active() == self.name and session is not None and
                session.approvals.get(self.identifier) is self.request)

    def questions(self):
        if self.request.get('method') == 'item/tool/requestUserInput':
            return self.request.get('params', {}).get('questions', [])
        return []

    def choices(self, hub):
        questions = self.questions()
        if questions:
            if self.question >= len(questions):
                return [('Send these answers', 'send')]
            return [(str(o.get('label', '')), str(o.get('label', '')))
                    for o in questions[self.question].get('options', [])] + [('Other: type an answer', None)]
        if self.request.get('method') == 'session/request_permission':
            ids = hub._acp_option_ids(self.request)
            return [(str(o.get('name', i)) + ' [' + str(o.get('kind', '')) + ']', i)
                    for o, i in zip(self.request.get('params', {}).get('options', []), ids)]
        labels = {'allow': 'Yes - allow', 'deny': 'No - deny', 'accept': 'Yes - accept',
                  'decline': 'No - decline', 'cancel': 'Cancel request'}
        return [(labels.get(c, c), c) for c in hub._approval_choices(self.request)]

    def key(self, hub, key, special=False):
        if not self.valid(hub):
            hub._review_panel = None
            hub.notice = 'Review closed: request or selected session changed. Nothing sent.'
            return
        if key == '\x1b':
            hub._review_panel = None
            return
        choices = self.choices(hub)
        if special:
            if key in ('H', 'P') and choices and not self.typing:
                self.index = (self.index + (-1 if key == 'H' else 1)) % len(choices)
            elif key in ('I', 'Q'):
                self.offset = max(0, self.offset + (-self.page_step if key == 'I' else self.page_step))
            return
        if self.typing:
            if key == '\b':
                self.answer = self.answer[:-1]
            elif key == '\x15':
                self.answer = ''
            elif key.isprintable() and len(self.answer) < 4000:
                self.answer += key
            elif key == '\r' and self.answer.strip():
                self.stage(self.answer)
            return
        if key != '\r' or not 0 <= self.index < len(choices):
            return
        value = choices[self.index][1]
        if self.questions():
            if self.question >= len(self.questions()):
                try:
                    hub.manager.respond_input(self.name, self.identifier, self.answers, expected_request=self.request)
                    hub.notice = 'Answers sent.'
                except Exception as error:
                    hub.notice = str(error)
                hub._review_panel = None
            elif value is None:
                self.typing = True
            else:
                self.stage(value)
        else:
            # Safe local handle, not provider-controlled text in a slash command.
            if self.request.get('method') == 'session/request_permission':
                command = f'/choose {self.handle} {self.index + 1}'
            else:
                command = f'/approve {self.handle} {value}'
            hub.submit(command)
            hub._review_panel = None

    def stage(self, value):
        self.answers[self.questions()[self.question]['id']] = value
        self.question += 1
        self.index = -1
        self.typing = False
        self.answer = ''
        self.offset = 0

    def render(self, hub, width, height):
        from .terminal import safe_text, _wrap_cells
        from .display_cells import prefix_cells, suffix_cells, cells
        params = self.request.get('_cofai_input_preview', self.request.get('_cofai_command_preview', self.request.get('params', {})))
        content = json.dumps(params, ensure_ascii=False, indent=2)
        if self.questions():
            content = (json.dumps(self.questions()[self.question], ensure_ascii=False, indent=2)
                       if self.question < len(self.questions()) else 'Review answers before sending:\n' + json.dumps(self.answers, ensure_ascii=False, indent=2))
        rows = [r for line in safe_text(content).split('\n') for r in _wrap_cells(line, width - 1)]
        options = self.choices(hub)
        # Window long choice lists around the explicit selection.
        count = min(5, len(options), max(1, height // 4))
        start = max(0, self.index - count + 1)
        visible = options[start:start + count]
        available = max(1, height - len(visible) - 6)
        # Overlap a row where possible; a fixed jump can skip entire details
        # when a short terminal displays fewer rows than the jump size.
        self.page_step = max(1, available - 1)
        self.offset = min(self.offset, max(0, len(rows) - available))
        output = [f'REVIEW {self.handle} | {safe_text(self.name)}',
                  f'Details {self.offset + 1}-{min(len(rows), self.offset + available)}/{len(rows)} | PgUp/PgDn']
        output += rows[self.offset:self.offset + available]
        output += [''] * (available - len(rows[self.offset:self.offset + available]))
        output += [('> ' if start + i == self.index else '  ') + str(start + i + 1) + '. ' + safe_text(label)
                   for i, (label, _) in enumerate(visible)]
        answer = safe_text(self.answer)
        answer_width = max(1, width - 1 - cells('Other > '))
        if cells(answer) > answer_width:
            answer = '~' + suffix_cells(answer, answer_width - 1)
        output += ['Up/Down select | Enter send | Esc back',
                   'Other > ' + answer if self.typing else 'No choice is sent until you select it and press Enter.',
                   'Permission choices are provider-owned; Other is available for questions.']
        return '\x1b[2J\x1b[H' + '\n'.join(prefix_cells(line, width - 1) for line in output)
