"""Temporary workflow authority must not outlive failed worker allocation."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from companion_cli.hub.agent_tools import AgentTools


class WorkflowAllocationTests(unittest.TestCase):
    def controller(self):
        hub = SimpleNamespace(active=lambda: 'owner', manager=SimpleNamespace(sessions={}), notice='')
        controller = AgentTools(hub)
        controller.tools['helper'] = {'limit': 2, 'session': SimpleNamespace(adapter=object())}
        controller.rpc = Mock(return_value={})
        return controller

    def test_allocation_failure_closes_grant_and_preserves_original_error(self):
        for command, arguments in [('tool', ('call', 'helper', 'task')),
                                   ('workflow', ('run', 'helper', '2', 'task'))]:
            for target in ['threading.Thread', 'threading.Thread.start']:
                for cleanup_fails in [False, True]:
                    with self.subTest(command=command, target=target, cleanup_fails=cleanup_fails):
                        controller = self.controller()
                        original = RuntimeError('worker unavailable')
                        def rpc(action, params):
                            if action == 'session_close' and cleanup_fails:
                                raise OSError('cleanup unavailable')
                            return {}
                        controller.rpc.side_effect = rpc
                        with patch('companion_cli.hub.agent_tools.' + target, side_effect=original):
                            with self.assertRaises(RuntimeError) as caught:
                                controller.command(command, arguments)
                        self.assertIs(caught.exception, original)
                        calls = controller.rpc.call_args_list
                        self.assertEqual([call.args[0] for call in calls], ['grant', 'session_close'])
                        self.assertEqual(calls[0].args[1]['parent'], calls[1].args[1]['session'])
                        self.assertIsNone(controller.workflow)
                        self.assertNotIn('started', controller.hub.notice)

    def test_run_end_failure_still_closes_synthetic_session(self):
        controller = self.controller()
        def rpc(action, params):
            if action == 'run_start':
                return {'run_id': 'run'}
            if action == 'run_end':
                raise OSError('run cleanup failed')
            return {}
        controller.rpc.side_effect = rpc
        controller.call = Mock(return_value='DONE')
        controller.command('workflow', ('run', 'helper', '2', 'task'))
        controller.workflow.join(2)
        self.assertFalse(controller.workflow.is_alive())
        self.assertEqual([call.args[0] for call in controller.rpc.call_args_list],
                         ['grant', 'run_start', 'run_end', 'session_close'])
        controller.call.assert_called_once()

    def test_unconfirmed_cleanup_is_reported_after_completed_result_without_retry(self):
        controller = self.controller()
        def rpc(action, params):
            if action == 'run_start':
                return {'run_id': 'run'}
            if action == 'session_close':
                raise OSError('private transport detail must not enter transcript')
            return {}
        controller.rpc.side_effect = rpc
        controller.call = Mock(return_value='DONE')
        controller.command('workflow', ('run', 'helper', '2', 'task'))
        controller.workflow.join(2)
        self.assertFalse(controller.workflow.is_alive())
        messages = []
        while not controller.results.empty():
            messages.append(controller.results.get_nowait())
        self.assertIn('agent declared done', messages[-2][2])
        self.assertIn('temporary grant cleanup could not be confirmed', messages[-1][2])
        self.assertEqual(messages[-1][:2], ('owner', None))
        self.assertNotIn('private transport', str(messages))
        controller.call.assert_called_once()
        self.assertEqual([call.args[0] for call in controller.rpc.call_args_list].count('session_close'), 1)
