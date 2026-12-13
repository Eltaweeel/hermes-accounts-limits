"""Exercise the multi-account relay against disposable executables, not live accounts."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

RELAY = Path(os.environ['TEST_RELAY']).resolve()


class Watchdog(unittest.TestCase):
    def run_case(self, plan, args=(), expected=0, pinned_home=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for slot in ('A', 'B'):
                (root / slot).mkdir()
            for name, script in [('resolver', RESOLVER), ('codex', CODEX)]:
                path = root / name
                path.write_text('#!' + sys.executable + '\n' + script)
                path.chmod(0o700)
            env = dict(PATH=f"{tmp}:{os.environ['PATH']}", HOME=tmp, PLAN=plan,
                       HERMES_ACCOUNT_RESOLVER=str(root / 'resolver'),
                       HERMES_CODEX_CLI_B_HOME=str(root / 'B'))
            if pinned_home:
                env['CODEX_HOME'] = str(root / 'B')
            proc = subprocess.run(['node', str(RELAY), '--cd', tmp, '--skip-git-repo-check',
                                   '--first-response-timeout', '1s', '--out-dir', str(root / 'out'), *args],
                                  input='test', text=True, capture_output=True, env=env, timeout=9)
            self.assertEqual(proc.returncode, expected, proc.stderr)
            self.assertFalse((root / 'cooldown').exists())
            result = json.loads((root / 'out/result.json').read_text())
            self.assertEqual(result['exitCode'], expected)
            return (root / 'calls').read_text(), result

    def test_supervisor_does_not_restart_spent_stall_budget(self):
        import runpy
        from unittest.mock import patch
        module = runpy.run_path(str(RELAY.with_name('codex-stall-supervisor.py')))
        with tempfile.TemporaryDirectory() as tmp:
            def dispatch(args, **kw):
                out = Path(args[args.index('--out-dir') + 1])
                out.mkdir()
                (out / 'result.json').write_text(json.dumps({
                    'status': 'failed', 'unsafeReplay': True, 'firstResponseStalls': [{'attempt': 1}],
                }))
                return type('Done', (), {'poll': lambda self: 124, 'returncode': 124})()
            args = ['supervisor', '--name', 'sample', '--account', 'B', '--brief', 'unused',
                    '--cd', tmp, '--continue-brief', 'unused', '--out-root', tmp, '--max-restarts', '1']
            with patch.object(sys, 'argv', args), patch.object(subprocess, 'Popen', side_effect=dispatch) as launch:
                rc = module['main']()
                self.assertEqual(launch.call_count, 1)
                self.assertEqual(rc, 124)

    def test_supervisor_auto_omits_account_and_pins_owning_slot_on_resume(self):
        import runpy
        from unittest.mock import patch
        module = runpy.run_path(str(RELAY.with_name('codex-stall-supervisor.py')))
        with tempfile.TemporaryDirectory() as tmp:
            seen_cmds = []
            def dispatch(cmd, **kw):
                seen_cmds.append(list(cmd))
                out = Path(cmd[cmd.index('--out-dir') + 1])
                out.mkdir()
                if len(seen_cmds) == 1:
                    (out / 'result.json').write_text(json.dumps({
                        'status': 'timeout', 'threadId': 'tid-auto-1', 'accountSlot': 'A',
                    }))
                    return type('Done', (), {'poll': lambda self: 143, 'returncode': 143})()
                (out / 'result.json').write_text(json.dumps({
                    'status': 'completed', 'threadId': 'tid-auto-1', 'accountSlot': 'A',
                }))
                return type('Done', (), {'poll': lambda self: 0, 'returncode': 0})()
            args = ['supervisor', '--name', 'sample', '--brief', 'unused',
                    '--cd', tmp, '--continue-brief', 'unused', '--out-root', tmp, '--max-restarts', '1']
            with patch.object(sys, 'argv', args), patch.object(subprocess, 'Popen', side_effect=dispatch):
                rc = module['main']()
            self.assertEqual(rc, 0)
            self.assertEqual(len(seen_cmds), 2)
            self.assertNotIn('--account', seen_cmds[0])
            self.assertIn('--account', seen_cmds[1])
            self.assertEqual(seen_cmds[1][seen_cmds[1].index('--account') + 1], 'A')
            self.assertIn('--session', seen_cmds[1])
            self.assertEqual(seen_cmds[1][seen_cmds[1].index('--session') + 1], 'tid-auto-1')

    def test_silent_then_recover(self):
        calls, result = self.run_case('s')
        self.assertEqual(calls, 'BB')
        self.assertEqual(len(result['firstResponseStalls']), 1)

    def test_two_stalls_fail_over(self):
        calls, result = self.run_case('ss')
        self.assertEqual(calls, 'BBA')
        self.assertEqual(result['accountSlot'], 'A')
        self.assertEqual(result['failoverReason'], 'first_response_stall')
        self.assertEqual([x['slot'] for x in result['firstResponseStalls']], ['B', 'B'])

    def test_reconnecting_is_not_a_response(self):
        self.assertEqual(self.run_case('r')[0], 'BB')

    def test_delay_before_turn_start_is_not_a_stall(self):
        self.assertEqual(self.run_case('p')[0], 'B')

    def test_late_work_suppresses_retry(self):
        self.assertEqual(self.run_case('l', expected=124)[0], 'B')

    def test_no_failover(self):
        self.assertEqual(self.run_case('ss', ['--no-failover'], 124)[0], 'BB')

    def test_explicit_pin(self):
        self.assertEqual(self.run_case('ss', ['--account', 'B'], 124)[0], 'BB')

    def test_exclusion(self):
        self.assertEqual(self.run_case('ss', ['--exclude-account', 'A'], 124)[0], 'BB')

    def test_home_pin(self):
        self.assertEqual(self.run_case('ss', expected=124, pinned_home=True)[0], 'BB')

    def test_resume_last_does_not_reselect_a_different_thread(self):
        self.assertEqual(self.run_case('s', ['--resume-last'], 124)[0], 'B')

    def test_resume(self):
        self.assertEqual(self.run_case('ss', ['--session', 'original'], 124)[0], 'BB')

    def test_never_replay_tool_work(self):
        self.assertEqual(self.run_case('w')[0], 'B')

    def test_overall_timeout_wins(self):
        calls, result = self.run_case('s', ['--timeout', '1s'], 143)
        self.assertEqual((calls, result['status']), ('B', 'timeout'))

    def test_disabled(self):
        self.assertEqual(self.run_case('d', ['--first-response-timeout', 'off'])[0], 'B')


RESOLVER = """
from pathlib import Path
import json, os, sys
root = Path(os.environ['HOME'])
if '--mark-cooldown' in sys.argv:
    (root/'cooldown').touch()
slot = 'A' if '--exclude' in sys.argv and 'B' in sys.argv else 'B'
print(json.dumps(dict(slot=slot, codex_home=str(root/slot))))
"""

CODEX = """
from pathlib import Path
import os, sys, time
if '--version' in sys.argv:
    print('codex-cli fixture')
    sys.exit(0)
assert sys.stdin.read() == 'test'
calls = Path('calls')
with calls.open('a') as f:
    f.write(Path(os.environ['CODEX_HOME']).name)
mode = (os.environ['PLAN'] + '.....')[len(calls.read_text()) - 1]
print('{"type":"thread.started","thread_id":"fake"}')
if mode == 'p':
    time.sleep(1.45)
if mode == 'l':
    import signal
    def late(*args):
        print('{"type":"item.started","item":{"type":"command_execution"}}', flush=True)
        sys.exit(0)
    signal.signal(signal.SIGTERM, late)
print('{"type":"turn.started"}', flush=True)
if mode == 'r':
    print('{"type":"error","message":"Reconnecting... 1/5"}', flush=True)
if mode == 'w':
    print('{"type":"item.started","item":{"type":"command_execution"}}', flush=True)
if mode in 'srwdl':
    time.sleep(1.45)
Path(sys.argv[sys.argv.index('-o')+1]).write_text('ok')
print('{"type":"turn.completed"}')
"""

if __name__ == '__main__':
    unittest.main()
