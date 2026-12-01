"""UI for reviewed, source-checkout verification in a user-launched host."""
import json
import os
import subprocess
import sys

from companion_cli.runtime_paths import checkout_root, native_binary, resource_path


def powershell_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def command(hub, args):
    if not args or args == ('help',):
        hub._show_list('Verification handoff', [
            '/verify start — open a separate reviewed host console on Windows',
            '/verify host — show the command to launch a reviewed host in normal PowerShell',
            '/verify request kiro-startup | /verify request codex-startup',
            '/verify list — list local request IDs and states without executing anything',
            '/verify status ID — inspect a request; never executes or retries it',
            'The host runs only fixed startup checks after your explicit RUN ID decision.',
            'No model prompt is sent. Startup can create a provider-owned session.',
            'Requires the Rust verification host and shipped startup probes.',
            'Requests/results are shared local files, not authenticated remote evidence.'])
        return
    if not (args in (('start',), ('host',), ('list',)) or (len(args) == 2 and args[0] in ('request', 'status'))):
        raise ValueError('Use /verify start, /verify host, /verify list, /verify request CHECK or /verify status ID')
    if args[0] == 'request' and args[1] not in ('kiro-startup', 'codex-startup'):
        raise ValueError('Supported checks: kiro-startup, codex-startup')
    root = checkout_root() or hub.workspace.resolve()
    probe_root = resource_path('scripts').parent
    executable = native_binary('cofai-verification-host')
    if not executable.is_file():
        raise ValueError('Build cofai-verification-host with Cargo before using /verify handoff')
    if args == ('start',):
        if os.name != 'nt':
            raise ValueError('Automatic review-console launch is Windows-only; use /verify host')
        hosts = getattr(hub, '_verification_host_processes', {})
        root_key = os.path.normcase(str(root.resolve()))
        previous = hosts.get(root_key)
        if previous is not None and previous.poll() is None:
            hub._show_list('Verification host', [
                f'This CLI already started a host process (PID {previous.pid}). Review requests in its console.',
                'A running process does not establish that a probe passed. Use /verify list for recorded outcomes.'])
            return
        try:
            process = subprocess.Popen(
                [str(executable), 'host', str(root), sys.executable, '--probes', str(probe_root)],
                cwd=str(root), creationflags=subprocess.CREATE_NEW_CONSOLE, close_fds=True)
        except OSError as error:
            raise ValueError('Could not open the review console; use /verify host for manual launch') from error
        hub._verification_host_process = process
        hosts[root_key] = process
        hub._verification_host_processes = hosts
        hub._show_list('Verification host launched', [
            f'Host process started (PID {process.pid}); readiness and startup results are not yet verified.',
            'Review requests in the new console. Type RUN ID or DENY ID there.',
            'No request was created, approved or retried by this command.',
            'The host inherits this CLI process permissions; it does not elevate or escape a sandbox.',
            'The separate console stays open independently of the CLI. Close it when finished.',
            'Use /verify list and /verify status ID to inspect recorded results.'])
        return
    if args == ('host',):
        invocation = '& ' + ' '.join(powershell_quote(value) for value in
                                     (executable, 'host', root, sys.executable, '--probes', probe_root))
        hub._show_list('Start reviewed verification host', [
            'Run this once in your normal PowerShell, then leave that terminal open:',
            invocation,
            'This command is displayed only; Cof-Ai has not started a host.',
            'The host executes application-supplied probe code and your configured provider executable.',
            'Review each exact request in that terminal. Type RUN ID to execute or DENY ID to reject.',
            'Closing the host stops waiting for new requests. Claimed requests are never retried automatically.',
            'A user-launched host uses that terminal\'s permissions; it does not change this process\'s sandbox.'])
        return
    try:
        completed = subprocess.run([str(executable), args[0], str(root), *args[1:]],
                                   capture_output=True, timeout=10,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except subprocess.TimeoutExpired as error:
        raise ValueError('Verification request outcome unknown; inspect the queue before creating another request') from error
    if completed.returncode:
        detail = 'Verification handoff rejected'
        if len(completed.stdout) <= 32768:
            try:
                error = json.loads(completed.stdout).get('error')
                if isinstance(error, str):
                    detail = error[:2000]
            except (ValueError, AttributeError):
                pass
        raise ValueError(detail)
    if len(completed.stdout) > 32768:
        raise ValueError('Verification response exceeds display limit')
    result = json.loads(completed.stdout)
    if args == ('list',):
        lines = [f"{item['id']} | {item.get('check', 'unknown check')} | {item['state']}"
                 for item in result['requests']]
        if not lines:
            lines.append('No local verification requests.')
        if result['truncated']:
            lines.append('Partial listing: at most 50 requests from 1000 directory entries. Use /verify status ID for a known request.')
        lines += ['Use /verify status ID for details. Listing does not execute, approve or retry anything.',
                  'Local evidence is unauthenticated; started does not prove a process is still running.']
        hub._show_list('Verification requests', lines)
        return
    lines = [json.dumps(result, ensure_ascii=False, indent=2),
             'Local handoff evidence; origin is not authenticated. Startup is not model/tool verification.']
    if args[0] == 'request':
        lines += ['Queued only. A human must review this request in the verification host.',
                  '/verify status ' + result['id']]
    hub._show_list('Verification ' + args[0], lines)
