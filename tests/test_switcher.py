import base64
import json
import os
import select
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from codex_switcher.store import ROOT, Store, atomic_json, valid_auth
from codex_switcher.proxy import Proxy, is_quota


def auth(name):
    return {'tokens': {'access_token': 'fake-access', 'refresh_token': 'fake-refresh',
                       'account_id': name}}


def team_auth(account_id, user_id, email):
    payload = base64.urlsafe_b64encode(json.dumps({
        'email': email,
        'sub': f'auth0|{user_id}',
        'https://api.openai.com/auth': {'user_id': user_id},
    }).encode()).decode().rstrip('=')
    return {'tokens': {'access_token': 'fake-access', 'refresh_token': 'fake-refresh',
                       'account_id': account_id, 'id_token': f'hdr.{payload}.sig'}}


class StoreTests(unittest.TestCase):
    def test_team_users_with_same_account_id_can_both_register(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            atomic_json(store.account_home('user1') / 'auth.json',
                        team_auth('shared-team', 'u1', 'u1@example.com'))
            atomic_json(store.account_home('user2') / 'auth.json',
                        team_auth('shared-team', 'u2', 'u2@example.com'))
            atomic_json(store.account_home('dup1') / 'auth.json',
                        team_auth('shared-team', 'u1', 'u1@example.com'))
            store.register('user1')
            store.register('user2')
            self.assertEqual(store.load()['accounts'], ['user1', 'user2'])
            with self.assertRaises(ValueError):
                store.register('dup1')

    def test_ensure_active_auth_restores_missing_runtime_auth(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            atomic_json(store.account_home('alpha') / 'auth.json', auth('alpha'))
            store.register('alpha')
            (store.runtime / 'auth.json').unlink()
            self.assertFalse((store.runtime / 'auth.json').exists())
            self.assertTrue(store.ensure_active_auth())
            self.assertTrue(valid_auth(store.runtime / 'auth.json'))
            self.assertEqual(stat.S_IMODE((store.runtime / 'auth.json').stat().st_mode), 0o600)
            self.assertFalse(store.ensure_active_auth())

    def test_status_keeps_backend_metadata_but_never_another_accounts_quota(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            for name in ('alpha', 'beta'):
                atomic_json(store.account_home(name) / 'auth.json', auth(name))
                store.register(name)
            store.status(quota={'account': 'alpha'}, accountEpoch='one', pid=123)
            self.assertEqual(store.status(message='Auto on')['accountEpoch'], 'one')
            store.activate('beta')
            state = store.status(message='New account')
            self.assertNotIn('quota', state)
            self.assertNotIn('accountEpoch', state)

    def test_quota_snapshot_rejects_other_account_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            atomic_json(store.account_home('alpha') / 'auth.json', auth('alpha'))
            store.register('alpha')
            proxy = Proxy(store, [])
            with self.assertRaises(ValueError):
                proxy.accept_quota({'accountId': 'beta', 'rateLimits': {'primary': {'usedPercent': 10}}})
            self.assertIsNone(proxy.quota_snapshot)

    def test_isolated_credentials_and_private_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            for name in ('alpha', 'beta'):
                atomic_json(store.account_home(name) / 'auth.json', auth(name))
                store.register(name)
            store.activate('beta')
            self.assertEqual(store.load()['active'], 'beta')
            self.assertTrue(valid_auth(store.runtime / 'auth.json'))
            self.assertEqual(stat.S_IMODE((store.runtime / 'auth.json').stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(store.root.stat().st_mode), 0o700)
            with self.assertRaises(ValueError):
                store.account_home('../escape')

    def test_only_structured_usage_limit_can_trigger_switch(self):
        self.assertTrue(is_quota({'codexErrorInfo': 'usageLimitExceeded'}))
        for error in (None, {}, {'message': 'usageLimitExceeded'},
                      {'codexErrorInfo': 'rateLimitExceeded'},
                      {'codexErrorInfo': 'unauthorized'},
                      {'codexErrorInfo': {'httpConnectionFailed': {'httpStatusCode': 429}}}):
            self.assertFalse(is_quota(error))

    def test_remove_account_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            for name in ('alpha', 'beta'):
                atomic_json(store.account_home(name) / 'auth.json', auth(name))
                store.register(name)
            config = store.load()
            config['auto'] = True
            store.save(config)
            atomic_json(store.root / 'quota-all.json', {
                'active': 'alpha',
                'updatedAt': 1000,
                'accounts': [{'name': 'alpha'}, {'name': 'beta'}],
            })

            with self.assertRaises(ValueError):
                store.remove('alpha')

            proc = subprocess.run([str(ROOT / 'switcher'), 'remove', 'beta'],
                                  env=dict(os.environ, CODEX_SWITCHER_HOME=tmp),
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse((store.root / 'accounts' / 'beta').exists())
            updated = store.load()
            self.assertEqual(updated['accounts'], ['alpha'])
            self.assertEqual(updated['active'], 'alpha')
            self.assertFalse(updated['auto'])
            cached = json.loads((store.root / 'quota-all.json').read_text())
            self.assertEqual([a['name'] for a in cached['accounts']], ['alpha'])

            store.remove('alpha')
            final_cfg = store.load()
            self.assertEqual(final_cfg['accounts'], [])
            self.assertIsNone(final_cfg['active'])
            self.assertFalse((store.runtime / 'auth.json').exists())


class ProtocolTests(unittest.TestCase):
    def start_proxy(self, tmp, mode='quota'):
        store = Store(tmp)
        for name in ('alpha', 'beta'):
            atomic_json(store.account_home(name) / 'auth.json', auth(name))
            store.register(name)
        config = store.load()
        config['auto'] = True
        store.save(config)
        trace = Path(tmp) / 'trace.jsonl'
        env = dict(os.environ, CODEX_SWITCHER_HOME=tmp,
                   CODEX_SWITCHER_REAL_CLI=str(ROOT / 'tests/fake_cli.py'),
                   FAKE_TRACE=str(trace), FAKE_MODE=mode)
        proc = subprocess.Popen([str(ROOT / 'switcher'), 'app-server'], env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, bufsize=0)
        self.addCleanup(self.stop, proc)
        self.buffer = b''
        self.send(proc, {'id': 1, 'method': 'initialize',
                         'params': {'clientInfo': {'name': 'test', 'version': '1'}}})
        self.until(proc, lambda m: m.get('id') == 1)
        self.send(proc, {'method': 'initialized', 'params': {}})
        self.send(proc, {'id': 2, 'method': 'thread/start',
                         'params': {'cwd': '/tmp/project', 'approvalPolicy': 'on-request'}})
        self.until(proc, lambda m: m.get('id') == 2)
        self.send(proc, {'id': 3, 'method': 'turn/start', 'params': {
            'threadId': 'thread-1', 'input': [{'type': 'text', 'text': 'Do the task'}],
            'effort': 'high', 'approvalPolicy': 'on-request'}})
        return store, proc, trace

    def stop(self, proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        for file in (proc.stdin, proc.stdout, proc.stderr):
            file.close()

    def send(self, proc, value):
        proc.stdin.write((json.dumps(value) + '\n').encode())
        proc.stdin.flush()

    def until(self, proc, predicate, timeout=10):
        deadline = time.monotonic() + timeout
        messages = []
        while time.monotonic() < deadline:
            if b'\n' not in self.buffer:
                ready, _, _ = select.select([proc.stdout], [], [], max(0, deadline - time.monotonic()))
                if not ready:
                    break
                part = os.read(proc.stdout.fileno(), 65536)
                if not part:
                    self.fail('Proxy exited before expected response.')
                self.buffer += part
                continue
            line, self.buffer = self.buffer.split(b'\n', 1)
            msg = json.loads(line)
            messages.append(msg)
            if predicate(msg):
                return messages
        self.fail('Timed out waiting for protocol response.')

    def test_quota_switch_resumes_same_thread_without_replaying_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, proc, trace = self.start_proxy(tmp)
            msgs = self.until(proc, lambda m: m.get('method') == 'turn/completed'
                              and m['params']['turn']['status'] == 'completed')
            self.assertTrue(any(m.get('method') == 'error' for m in msgs))
            self.assertEqual(store.load()['active'], 'beta')
            updates = [m['params']['rateLimits'] for m in msgs
                       if m.get('method') == 'account/rateLimits/updated']
            self.assertTrue(updates)
            self.assertEqual(updates[-1]['primary']['usedPercent'], 5)
            state = json.loads((store.root / 'status.json').read_text())
            self.assertEqual(state['quota']['account'], 'beta')
            self.assertEqual(state['quota']['rateLimits']['primary']['usedPercent'], 5)
            rows = [json.loads(x) for x in trace.read_text().splitlines()]
            starts = [r for r in rows if r['method'] == 'turn/start']
            self.assertEqual(len(starts), 2)
            self.assertEqual([r['account'] for r in starts], ['alpha', 'beta'])
            second = starts[1]['params']
            self.assertEqual(second['threadId'], 'thread-1')
            self.assertNotEqual(second['input'], starts[0]['params']['input'])
            self.assertEqual(second['effort'], 'high')
            self.assertEqual(second['approvalPolicy'], 'on-request')
            self.assertEqual(second['approvalsReviewer'], 'user')
            self.assertFalse(second['sandboxPolicy']['networkAccess'])
            self.assertEqual(second['sandboxPolicy']['writableRoots'], ['/tmp/project'])
            self.assertTrue(any(r['method'] == 'thread/resume' and r['account'] == 'beta' for r in rows))
            self.stop(proc)

    def test_auth_error_does_not_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, proc, trace = self.start_proxy(tmp, 'auth-error')
            self.until(proc, lambda m: m.get('method') == 'turn/completed')
            time.sleep(1.3)
            self.assertEqual(store.load()['active'], 'alpha')
            self.assertEqual(sum(json.loads(x)['method'] == 'turn/start'
                                 for x in trace.read_text().splitlines()), 1)
            self.stop(proc)

    def test_unavailable_quota_does_not_undo_login_or_reuse_previous_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, proc, trace = self.start_proxy(tmp, 'quota-read-error')
            msgs = self.until(proc, lambda m: m.get('method') == 'turn/completed'
                              and m['params']['turn']['status'] == 'completed')
            self.assertEqual(store.load()['active'], 'beta')
            state = json.loads((store.root / 'status.json').read_text())
            self.assertIsNone(state['quota'])
            self.assertFalse(any(m.get('method') == 'account/rateLimits/updated' for m in msgs))
            self.stop(proc)

    def test_wrong_account_quota_is_not_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, proc, trace = self.start_proxy(tmp, 'wrong-quota-account')
            msgs = self.until(proc, lambda m: m.get('method') == 'turn/completed'
                              and m['params']['turn']['status'] == 'completed')
            state = json.loads((store.root / 'status.json').read_text())
            self.assertIsNone(state['quota'])
            self.assertFalse(any(m.get('method') == 'account/rateLimits/updated' for m in msgs))
            self.stop(proc)

    def test_all_accounts_exhausted_stops_after_one_try_each(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, proc, trace = self.start_proxy(tmp, 'all-quota')
            self.until(proc, lambda m: m.get('method') == 'turn/completed'
                       and m['params']['turn']['id'] == 'turn-beta')
            time.sleep(1.4)
            state = json.loads((store.root / 'status.json').read_text())
            self.assertIn('Không còn', state['message'])
            self.assertEqual(sum(json.loads(x)['method'] == 'turn/start'
                                 for x in trace.read_text().splitlines()), 2)
            self.stop(proc)

    def test_user_stop_cancels_automatic_continuation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store, proc, trace = self.start_proxy(tmp)
            self.until(proc, lambda m: m.get('method') == 'turn/completed')
            self.send(proc, {'id': 4, 'method': 'turn/interrupt',
                             'params': {'threadId': 'thread-1', 'turnId': 'turn-alpha'}})
            self.until(proc, lambda m: m.get('id') == 4)
            time.sleep(1.3)
            self.assertEqual(store.load()['active'], 'alpha')
            self.stop(proc)

    def test_multiple_windows_share_home_and_switch_together(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            for name in ('alpha', 'beta'):
                atomic_json(store.account_home(name) / 'auth.json', auth(name))
                store.register(name)
            env = dict(os.environ, CODEX_SWITCHER_HOME=tmp,
                       CODEX_SWITCHER_REAL_CLI=str(ROOT / 'tests/fake_cli.py'),
                       FAKE_TRACE=str(Path(tmp) / 'trace.jsonl'), FAKE_MODE='ok')

            def spawn():
                proc = subprocess.Popen([str(ROOT / 'switcher'), 'app-server'], env=env,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, bufsize=0)
                self.addCleanup(self.stop, proc)
                return proc

            p1 = spawn()
            p2 = spawn()
            self.buffer = b''
            for p in (p1, p2):
                self.send(p, {'id': 1, 'method': 'initialize',
                              'params': {'clientInfo': {'name': 'test', 'version': '1'}}})
                self.until(p, lambda m: m.get('id') == 1)
                self.buffer = b''
                self.send(p, {'method': 'initialized', 'params': {}})

            # Both windows must keep separate per-process sockets.
            self.assertEqual(len(list(store.controls.glob('*.sock'))), 2)

            result = subprocess.run([str(ROOT / 'switcher'), 'switch', 'beta'], env=env,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(store.load()['active'], 'beta')

            for p in (p1, p2):
                self.buffer = b''
                self.until(p, lambda m: m.get('method') == 'account/updated')

            # Closing one window leaves status.running=True while the other is alive.
            self.stop(p1)
            state = json.loads((store.root / 'status.json').read_text())
            self.assertTrue(state['running'])
            self.stop(p2)


if __name__ == '__main__':
    unittest.main()
