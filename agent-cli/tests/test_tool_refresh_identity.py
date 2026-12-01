import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from companion_cli.hub.agent_tools import AgentTools
from companion_cli.hub.manager import Session


class ToolRefreshIdentityTests(unittest.TestCase):
    def setUp(self):
        self.hub = SimpleNamespace(manager=SimpleNamespace(sessions={}))
        self.tools = AgentTools(self.hub)
        self.tools.rpc = Mock(return_value={})

    def test_pending_refresh_cannot_configure_a_replacement_session(self):
        old = Session('parent', Mock(), 'api', status='ready')
        self.hub.manager.sessions['parent'] = old
        token = self.tools.identity('parent')
        self.tools.grants[token] = set()
        self.tools.refresh.add(token)
        replacement = Session('parent', Mock(), 'api', status='ready')
        self.hub.manager.sessions['parent'] = replacement
        self.tools.poll()
        replacement.adapter.configure_tools.assert_not_called()
        self.assertNotIn(token, self.tools.refresh)

    def test_closing_helper_removes_api_function_definition(self):
        parent = Session('parent', Mock(), 'api', status='ready')
        helper = Session('helper', SimpleNamespace(), 'kiro', status='ready')
        self.hub.manager.sessions.update(parent=parent, helper=helper)
        token = self.tools.identity('parent')
        helper_token = self.tools.identity('helper')
        self.tools.tools['review'] = dict(target='helper', session=helper, token=helper_token,
                                         instructions='Review the input', limit=2)
        self.tools.grants[token] = {'review'}
        self.tools.configure_parent('parent', {'review'})
        self.assertEqual(parent.adapter.configure_tools.call_args.args[0][0]['function']['name'], 'review')
        del self.hub.manager.sessions['helper']
        self.tools.poll()
        self.tools.poll()
        self.assertEqual(parent.adapter.configure_tools.call_args.args[0], [])

    def test_helper_removal_defers_definition_update_until_parent_is_ready(self):
        parent = Session('parent', Mock(), 'api', status='running', busy=True)
        helper = Session('helper', SimpleNamespace(), 'kiro', status='ready')
        self.hub.manager.sessions.update(parent=parent, helper=helper)
        token = self.tools.identity('parent')
        helper_token = self.tools.identity('helper')
        self.tools.tools['review'] = dict(target='helper', session=helper, token=helper_token,
                                         instructions='Review', limit=2)
        self.tools.grants[token] = {'review'}
        del self.hub.manager.sessions['helper']
        self.tools.poll()
        parent.adapter.configure_tools.assert_not_called()
        self.assertEqual(self.tools.grants[token], set())
        self.assertIn(token, self.tools.refresh)
        parent.status, parent.busy = 'ready', False
        self.tools.poll()
        self.assertEqual(parent.adapter.configure_tools.call_args.args[0], [])
        self.assertNotIn(token, self.tools.refresh)

